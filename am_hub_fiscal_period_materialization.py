"""Offline recurrence reconciliation. Deliberately has no AM Hub write adapter."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3

from am_hub_fiscal_card_schedule import ROUTE, CLOSED
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_tax_calendar import encode_metadata, is_fiscal, load_calendar, metadata, resolve


FIELDS = ("impuesto", "obligacion", "jurisdiccion")
PERIOD = r"[0-9]{4}-(0[1-9]|1[0-2])"
EMPTY_EVIDENCE = {"borrador": "No generado", "envio": "No verificado", "pago": "No verificado"}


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
