"""Offline recurrence reconciliation. Deliberately has no AM Hub write adapter."""
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3

from am_hub_fiscal_card_schedule import ROUTE, CLOSED
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_pilot import Candidate, Obligation, Proof, decision
from am_hub_tax_calendar import encode_metadata, is_fiscal, load_calendar, metadata, resolve


FIELDS = ("impuesto", "obligacion", "jurisdiccion")
PERIOD = r"[0-9]{4}-(0[1-9]|1[0-2])"
EMPTY_EVIDENCE = {"borrador": "No generado", "envio": "No verificado", "pago": "No verificado"}


@dataclass(frozen=True)
class VoucherCopy:
    key: Obligation
    reference: str
    kind: str


@dataclass(frozen=True)
class ExistingNotice:
    key: Obligation
    voucher_reference: str
    pdf_sha256: str
    folder: str


def reconcile_notice_fixture(candidate, day, voucher_pdf, notices=()):
    """Compare an existing draft/sent row to exact fixture bytes; never create."""
    if not candidate.key.holder.startswith("DEMO-") or not voucher_pdf.startswith(b"%PDF-DEMO"):
        raise ValueError("Solo se admite conciliación ficticia.")
    result = decision(candidate, day)
    ref = result["referencia_vep"]
    targets = [n for n in notices if n.key == candidate.key and n.voucher_reference == ref and ref]
    state = "Aviso no localizado"
    if targets:
        if len(targets) != 1 or targets[0].pdf_sha256 != sha256(voucher_pdf).hexdigest():
            state = "Revisión humana: el aviso o el PDF no coinciden"
        elif targets[0].folder in {"draft","sent"}:
            state = "Borrador existente verificado en prueba" if targets[0].folder == "draft" else "Aviso enviado verificado en prueba"
        else:
            state = "Revisión humana: carpeta no verificada"
    return dict(vep=result["estado"], aviso=state,
                pago="Acreditado en prueba" if result["estado"] == "Pago acreditado" else "No verificado",
                crear_borrador=False, emitir_vep=False, enviar=False)


def voucher_preview(candidate, day, copies=()):
    """Read-only handoff. A missing QR is never evidence of an absent VEP."""
    if not candidate.key.holder.startswith("DEMO-"):
        raise ValueError("La vista de volantes admite solo datos ficticios.")
    status = decision(candidate, day)
    ref, expiry = status["referencia_vep"], status["expiracion_volante"]
    due = status["vencimiento_legal"]
    relevant = {copy.kind for copy in copies if copy.key == candidate.key and copy.reference == ref and ref}
    has_pdf, has_qr = "pdf" in relevant, "qr_oficial" in relevant
    deadline = min(due, expiry) if due and expiry else None
    ready = False
    if status["estado"] != "VEP oficial reutilizable":
        next_step = "Conciliar saldo, vigencia y estado del volante."
    elif not deadline or day > due or day >= expiry:
        next_step = "Revisar vencimiento legal o expiración antes de preparar un aviso."
    elif candidate.medium == "QR" and not has_qr:
        next_step = "Recuperar el QR oficial del mismo VEP en su detalle; no generar otro."
    elif not has_pdf:
        next_step = "Recuperar el comprobante del mismo VEP; no generar otro."
    else:
        next_step = "Documentación disponible para revisar un borrador ficticio; no se creó."
        ready = True
    return dict(estado_vep=status["estado"], red=candidate.network, modalidad=candidate.medium,
                vencimiento_legal=due, expiracion_vep=expiry, fecha_limite_para_aviso=deadline,
                pdf="Disponible" if has_pdf else "No verificado",
                qr=("Disponible" if has_qr else "Pendiente de recuperar") if candidate.medium == "QR" else "No aplica",
                proximo_paso=next_step, reemitir_vep=False,
                borrador="Listo para revisión ficticia" if ready else "No preparado",
                envio="No realizado", pago_simulado=status["estado"] if status["estado"] == "Pago acreditado" else "No verificado",
                pago_real="No verificado")


def reconcile_period(*, account, profile, series, route, target, inventory, calendar=None):
    """Plan exactly one scoped period, regardless of previous closure/evidence."""
    if (not isinstance(route, tuple) or route not in ROUTE or not re.fullmatch(PERIOD, target)
            or not all(re.fullmatch(r"DEMO-[A-Z0-9-]{1,40}", v)
                       for v in (account["id"], account["cliente"], profile["id"], series))
            or account["cliente"] != profile["cliente"] or account.get("estado") != "Activo"):
        raise ValueError("Se requiere alcance ficticio, cuenta activa y período exacto.")
    cuit = validate_cuit(profile["cuit"])
    if not cuit.startswith("00"):
        raise ValueError("Solo se permite CUIT ficticio.")
    own = [(card, metadata(card)) for card in inventory if card.get("cliente") == account["cliente"]]
    same_route = [(card, meta) for card, meta in own if tuple(meta.get(k) for k in FIELDS) == route]
    # A non-structured fiscal card could be the same obligation; don't guess.
    if any(not meta and is_fiscal(card) for card, meta in own):
        return {"estado": "inventario_fiscal_ambiguo"}
    if any(not re.fullmatch(PERIOD, str(meta.get("periodo", ""))) or meta.get("modo_fecha")
           or (meta.get("terminacion") is not None and str(meta["terminacion"]) != cuit[-1])
           for _, meta in same_route):
        return {"estado": "identidad_o_periodo_sin_verificar"}
    found = [card for card, meta in same_route if meta["periodo"] == target]
    if found:
        # Includes closed, cancelled and ad-hoc cards: route/period identity is
        # enough to skip, not proof of filing, VEP, payment or valid closure.
        return {"estado": "periodo_existente" if len(found) == 1 else "periodo_duplicado"}
    anchors = [(card, meta) for card, meta in same_route
               if card.get("serie_id") == series and meta["periodo"] < target]
    if (not anchors or any(str(card.get("recurrente", "")).casefold() not in {"sí","si","true","1"}
                           for card, _ in anchors)):
        return {"estado": "serie_no_verificada"}
    if any(card.get("serie_id") not in (series, None, "") for card, _ in same_route):
        return {"estado": "serie_ambigua"}
    recent = max(meta["periodo"] for _, meta in anchors)
    latest = [card for card, meta in anchors if meta["periodo"] == recent]
    if len(latest) != 1:
        return {"estado": "serie_ambigua"}
    state = str(latest[0].get("estado", "")).strip().casefold()
    if not state or state in CLOSED - {"finalizado","finalizada","completado","completada"}:
        return {"estado": "serie_no_verificada"}
    fields = dict(zip(FIELDS, route), periodo=target, terminacion=int(cuit[-1]))
    resolved = resolve({"id_externo": encode_metadata(fields)},
                       calendar=load_calendar() if calendar is None else calendar)
    if resolved["contexto"]["estado"] != "verificado":
        return {"estado": "fecha_oficial_no_verificada", "motivo": resolved["motivo"]}
    # Independent of the ancestor's checklist, acuse, QR, draft, due or series id.
    key = sha256(json.dumps([account["id"], *route, target], separators=(",",":")).encode()).hexdigest()
    return {"estado": "planificado", "clave": key, "tarjeta": dict(
        cliente=account["cliente"], serie_id=series, recurrente="Sí", estado="Pendiente",
        checklist=[], id_externo=encode_metadata(resolved["contexto"]), fecha_limite=resolved["fecha"],
        evidencias=EMPTY_EVIDENCE.copy())}


def materialize_fixture(directory, result):
    """Insert into a private staging ledger, never into the task table."""
    if result["estado"] != "planificado":
        return result["estado"]
    root = Path(directory)
    if (not root.is_absolute() or root.resolve() != root or not root.is_dir()
            or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077):
        raise ValueError("Directorio privado de prueba requerido.")
    card = result["tarjeta"]
    if (set(card) != {"cliente","serie_id","recurrente","estado","checklist","id_externo","fecha_limite","evidencias"}
            or not re.fullmatch(r"DEMO-[A-Z0-9-]{1,40}", card["cliente"])
            or not re.fullmatch(r"DEMO-[A-Z0-9-]{1,40}", card["serie_id"])
            or not re.fullmatch(r"[a-f0-9]{64}", result["clave"])
            or card["estado"] != "Pendiente" or card["recurrente"] != "Sí"
            or card["checklist"] != [] or card["evidencias"] != EMPTY_EVIDENCE):
        raise ValueError("Solo materialización ficticia.")
    db = root / "fiscal-period-fixtures.sqlite3"
    fd = os.open(db, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    os.close(fd)
    if not db.is_file() or db.stat().st_uid != os.getuid() or db.stat().st_mode & 0o077:
        raise ValueError("Diario no privado.")
    serialized = json.dumps(card, sort_keys=True, ensure_ascii=False)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS period_fixture (key TEXT PRIMARY KEY, card TEXT NOT NULL)")
        previous = conn.execute("SELECT card FROM period_fixture WHERE key=?", (result["clave"],)).fetchone()
        if previous:
            return "ya_materializado" if previous == (serialized,) else "revision_requerida"
        conn.execute("INSERT INTO period_fixture VALUES (?,?)", (result["clave"],serialized))
        return "materializado_en_prueba"


def preview_monthly_fixtures(directory, *, catalog=None, day=date(2026,12,21), recovered_fixture=False):
    """Exercise real card shape, not real cards, without a storage connector."""
    route, period, series = ("MONOTRIBUTO","MENSUAL","NACIONAL"), "2026-12", "DEMO-MENSUAL"
    calendar = load_calendar() if catalog is None else catalog
    for_meta = dict(zip(FIELDS, route))
    output = []
    for number, seed in enumerate(("DEMO-A","DEMO-B","DEMO-C"), 1):
        account = {"id":seed,"cliente":seed,"estado":"Activo"}
        profile = {"id":seed+"-FICHA","cliente":seed,"cuit":"00000000019"}
        previous = {"borrador":"Listo" if number == 1 else "No verificado",
                    "envio":"Enviado" if number == 2 else "No verificado","pago":"No verificado"}
        def card(month):
            return dict(cliente=seed,serie_id=series,recurrente="Sí",estado="Pendiente",
                        id_externo=encode_metadata(dict(for_meta,periodo=month)))
        inventory = [dict(card("2026-11"),evidencias=previous),
                     card("2026-H2") | {"id_externo":encode_metadata(dict(
                         for_meta,obligacion="RECATEGORIZACION",periodo="2026-H2"))}]
        if number == 3:
            inventory.append(card(period))
        result = reconcile_period(account=account,profile=profile,series=series,route=route,
                                   target=period,inventory=inventory,calendar=calendar)
        first = materialize_fixture(directory,result)
        replay = materialize_fixture(directory,result)
        due = resolve({"id_externo":encode_metadata(dict(for_meta,periodo=period,terminacion=9))},calendar=calendar)
        legal = date.fromisoformat(due["fecha"]) if due["contexto"]["estado"] == "verificado" else None
        key = Obligation(seed,route[0],route[2],period)
        network, medium = ("Banelco","") if number == 1 else ("ARCA","QR")
        expiry = date(2026,12,23 + number)
        voucher = Proof(key,"vep",f"DEMO-VEP-{number}",Decimal("42"),day,expiry,
                        network=network,medium=medium,status="active")
        copies = [VoucherCopy(key,voucher.ref,"pdf")]
        if number == 3 or (number == 2 and recovered_fixture):
            copies.append(VoucherCopy(key,voucher.ref,"qr_oficial"))
        candidate = Candidate(key,legal,Decimal("42"),(voucher,),network=network,medium=medium)
        output.append(dict(caso=seed,periodo=period,anterior=previous,plan=result["estado"],
                           primera_corrida=first,segunda_corrida=replay,
                           tarjeta_nueva=result.get("tarjeta"), seguimiento=voucher_preview(candidate,day,copies)))
    return dict(modo="SOLO_FIXTURES", casos=output, escrituras_am_hub=0, veps_emitidos=0, borradores_zoho=0, envios=0)
