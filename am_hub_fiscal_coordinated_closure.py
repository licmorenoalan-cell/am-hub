"""Coordinated closure rehearsal: synthetic scoped reads, one reviewable batch per client.

There is no production source, permission provider, scheduler, filing, payment,
mailbox or task adapter here. The existing fixture queue is the only writer.
"""
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
import re

from am_hub_fiscal_batch_fixture import Member, dispatch, preview, stage
from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import Evidence, FixtureMailbox, Scope, source_documents
from am_hub_fiscal_filing_acceptance import FORMS, Receipt
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_operator_scope import card_revision
from am_hub_fiscal_orchestration_fixture import FixtureDocuments, Record, review_inputs
from am_hub_fiscal_pilot import Candidate, Proof
from am_hub_fiscal_route_acceptance import CONTRACTS, examine
from am_hub_fiscal_source_contract import Channel, ReadGrant
from am_hub_fiscal_supervised_agenda import agenda_revision
from am_hub_fiscal_worker import SuspendedInput
from am_hub_tax_calendar import metadata

DAY = date(2026, 12, 7)
AT = datetime(2026, 12, 7, 10, tzinfo=ART)
WINDOW = (date(2026, 12, 7), date(2026, 12, 31))
OPTIONS = ("Expedientes completos de prueba", "Falta acuse CM03",
           "Permiso Monotributo vencido", "Pago Autónomos acreditado",
           "IVA ya avisado", "PDF ARBA cambiado", "Falta QR Monotributo")


@dataclass(frozen=True)
class Review:
    """An independently supplied fixture review; never a consent or credential."""
    card: str
    scope: Scope
    card_revision: str
    agenda_revision: str
    grant: ReadGrant
    transaction: str
    sequence: int
    reviewed_hashes: tuple
    notice_state: str
    notice_checked: date


def _seal(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), default=str).encode()).hexdigest()


def _demo(value):
    return isinstance(value, str) and bool(re.fullmatch(r"DEMO-[A-Z0-9-]{1,40}", value))


def _rows(configs, calendar=None):
    """Verify explicit fixture clients, not real inventory, with no implicit roster join."""
    if not 1 <= len(configs) <= 10:
        raise ValueError("Selección de cuentas ficticias no admitida.")
    clients, profiles, cards, holders, names = set(), set(), set(), set(), set()
    groups = {}
    for cfg in configs:
        if (cfg.get("mode") != "STAGING_CARD_VALIDATION" or cfg.get("enabled") is not False
                or len(cfg["clients"]) != 1 or len(cfg["profiles"]) != 1
                or not 1 <= len(cfg["cards"]) <= 10):
            raise ValueError("Solo proyección ficticia, explícita y apagada.")
        client, profile = cfg["clients"][0], cfg["profiles"][0]
        if set(client) != {"id", "cliente", "estado"} or set(profile) != {"id", "cliente", "cuit"}:
            raise ValueError("Proyección ficticia contiene datos no admitidos.")
        cid, pid, cuit = client["id"], profile["id"], validate_cuit(profile["cuit"])
        if (cid != cfg["client_id"] or pid != cfg["profile_id"] or not cuit.startswith("00")
                or not all(_demo(x) for x in (cid, pid, client["cliente"], profile["cliente"]))
                or cid in clients or pid in profiles or cuit in holders or client['cliente'] in names):
            raise ValueError("Cuenta, ficha o CUIT ficticio ambiguo.")
        expected = cfg["card_ids"]
        actual = [row["id"] for row in cfg["cards"]]
        if (len(set(expected)) != len(expected) or len(set(actual)) != len(actual)
                or set(expected) != set(actual) or set(actual) & cards):
            raise ValueError("Tarjetas repetidas u omitidas de la revisión.")
        for row in cfg["cards"]:
            if (set(row) != {"id", "cliente", "estado", "recurrente", "serie_id", "id_externo"}
                    or not all(_demo(row[key]) for key in ("id", "serie_id", "cliente"))):
                raise ValueError("Tarjeta fuera del ensayo ficticio.")
        clients.add(cid)
        profiles.add(pid)
        holders.add(cuit)
        names.add(client['cliente'])
        cards.update(actual)
        rows, blocked = plan(cid, pid, expected, cfg["clients"], cfg["profiles"], cfg["cards"],
                             calendar=calendar, _fixture=True)
        if set(r["card"] for r in rows) | set(blocked) != set(expected):
            raise ValueError("El calendario no devolvió todas las tarjetas seleccionadas.")
        projections = {row["id"]: row for row in cfg["cards"]}
        groups[cid] = (profile, projections, rows, blocked)
    return groups, cards


def _expected(row, profile, card):
    key = row["key"]
    scope = Scope(profile["id"], validate_cuit(profile["cuit"]), key.period,
                  "1", "fixture@example.com", key.tax, key.jurisdiction)
    agenda = agenda_revision(dict(card=row["card"], tax=key.tax, jurisdiction=key.jurisdiction,
                                  period=key.period, legal_due=row["due"].isoformat(), legal_source=row["source"]))
    return scope, card_revision(card), agenda


def _review_member(row, profile, card, checked, source, at):
    day, key = at.astimezone(ART).date(), row["key"]
    route = key.tax, key.jurisdiction
    info = dict(card=row["card"], tax=key.tax, jurisdiction=key.jurisdiction,
                period=key.period, legal_due=row["due"].isoformat(), source=CONTRACTS[route].source,
                read="No autorizada", filing="No verificada", balance="No verificado", vep="No verificado",
                payment="No verificado", notice="No verificado", blocker="", revision=None)
    def stop(reason):
        return dict(info, blocker=reason), None

    scope, version, agenda = _expected(row, profile, card)
    if (type(checked) is not Review
            or (checked.card, checked.scope, checked.card_revision, checked.agenda_revision)
            != (row["card"], scope, version, agenda)):
        return stop("Falta revisión de la tarjeta exacta; el alcance o fecha cambió.")
    if (not isinstance(checked.transaction,str) or not re.fullmatch(r"\d{8,16}", checked.transaction)
            or type(checked.sequence) is not int or not 0 <= checked.sequence <= 99):
        return stop("Referencia o secuencia de evidencia no verificable.")
    grant = checked.grant
    if (type(grant) is not ReadGrant or grant.channel != Channel.VERIFIED_IMPORT
            or grant.obligation != key or grant.source != "fixture:" + CONTRACTS[route].source
            or type(grant.ends_on) is not date or grant.ends_on < day):
        # Critically, the source has not yet been read.
        return stop("Falta permiso individual vigente de la fuente.")
    info["read"] = "Autorizada en fixture"
    try:
        record = source.read(key)
    except KeyError:
        return stop("La fuente de prueba no devolvió el expediente.")
    if (type(record) is not Record or record.candidate.key != key or record.candidate.due != row["due"]
            or not isinstance(record.candidate.balance, Decimal) or not isinstance(record.candidate.credit, Decimal)
            or not record.candidate.balance.is_finite() or not record.candidate.credit.is_finite()
            or min(record.candidate.balance, record.candidate.credit) < 0):
        return stop("Identidad, importe o vencimiento de la fuente no concilian.")
    candidate, docs = record.candidate, record.documents
    # Never round away an unexplained residual before building a notice.
    try:
        if any(value != value.quantize(Decimal("0.01")) for value in (candidate.balance,candidate.credit)):
            return stop("Saldo con fracciones de centavo no conciliadas.")
    except ArithmeticError:
        return stop("Importe fuera del formato de prueba.")
    # No live archive bytes, path, connector or receipt fabricated from a
    # completed card. Fixture PDF/QR bytes are the only permitted input.
    if not isinstance(docs, dict) or any(not isinstance(v, bytes) or not
            v.startswith(b"\x89PNG\r\n\x1a\nDEMO" if k == "qr" else b"%PDF-DEMO") for k,v in docs.items()):
        return stop("El expediente no contiene exclusivamente archivos ficticios.")
    try:
        review_inputs(record)
        status = examine(candidate, day, grants=(grant,),
                         receipts=(record.receipt,) if record.receipt else (),
                         proofs=tuple(p for p in (record.voucher, record.payment) if p is not None),
                         sequence=checked.sequence)
    except (SuspendedInput, ValueError, TypeError, ArithmeticError, AttributeError):
        return stop("Papel de trabajo, alcance, acuse o prueba de pago contradictorios.")
    info["filing"] = status["acuse"]
    info["balance"] = status["resultado"]
    info["vep"] = ("Vigente en fixture" if status["resultado"] == "VEP oficial reutilizable"
                   else "No aplica" if status["resultado"] in ("Sin saldo","Saldo a favor") else "No verificado")
    info["payment"] = ("Acreditado en fixture" if status["resultado"] == "Pago acreditado"
                       else "Débito pendiente en fixture" if status["resultado"] == "Débito en curso"
                       else "No verificado")
    if record.payment is not None or status["resultado"] not in ("VEP oficial reutilizable","Sin saldo","Saldo a favor"):
        return stop(status["motivo"] or "Requiere revisión fiscal independiente; no generar nuevo volante ni aviso.")
    if route in FORMS:
        if (record.receipt is None or not status["acuse"].startswith("DDJJ presentada")
                or record.receipt.ref != "DEMO-ACUSE-" + checked.transaction or "acuse" not in docs):
            info["filing"] = "Acuse no corroborado"
            return stop("No hay constancia independiente del acuse de esta transacción.")
    elif record.receipt is not None or checked.sequence != 0:
        return stop("Una cuota mensual no admite una DDJJ ni una rectificativa.")
    payable = candidate.balance > 0
    voucher = record.voucher
    expected = source_documents(scope)
    if payable:
        expected |= {"vep"}
        if (voucher is None or status["referencia_vep"] != voucher.ref
                or voucher.expires <= day or day > row["due"]):
            return stop("Falta VEP vigente del mismo período; no emitir otro.")
        if voucher.medium == "QR":
            expected |= {"qr"}
            if route not in {("MONOTRIBUTO","NACIONAL"),("AUTONOMOS","NACIONAL")} or (
                    "qr" not in docs or sha256(docs["qr"]).hexdigest() != record.reviewed_qr):
                return stop("Recuperar el QR del mismo VEP; no generar otro.")
        elif record.reviewed_qr:
            return stop("QR sin volante de esa modalidad; no reutilizar.")
    elif voucher is not None or record.reviewed_qr:
        return stop("No corresponde atribuir un volante a un saldo sin pago.")
    if set(docs) != expected:
        return stop("Faltan respaldos exactos o hay archivos ajenos a la obligación.")
    digests = tuple(sorted((k,sha256(v).hexdigest()) for k,v in docs.items()))
    if (digests != checked.reviewed_hashes or len({d for _,d in digests}) != len(digests)):
        return stop("Los respaldos difieren de la revisión; no reutilizarla.")
    info["notice"] = checked.notice_state
    if checked.notice_state != "Ausencia verificada en fixture" or checked.notice_checked != day:
        return stop("No se verificó hoy la ausencia de borrador y aviso enviado; no duplicar.")
    money = lambda n: f"{n:.2f}".replace(".",",")
    result = "A pagar" if payable else "Saldo a favor" if candidate.credit else "Sin saldo"
    proof = Evidence(scope, checked.transaction, row["due"], money(candidate.balance), digests, True,
                     credit=money(candidate.credit), vep_number=voucher.ref if payable else "",
                     vep_amount=money(voucher.amount) if payable else "",
                     vep_expires=voucher.expires if payable else None,
                     unpaid_verified_on=voucher.checked if payable else None,
                     reviewed_at=at if payable else None)
    fields = dict(cliente=card["cliente"], email=scope.email, resultado=result,
                  monto=money(candidate.balance or candidate.credit))
    info["revision"] = _seal([asdict(checked), asdict(candidate), record.inputs,
                             asdict(record.receipt) if record.receipt else None,
                             asdict(voucher) if voucher else None, digests])
    return info, Member(scope, proof, fields, dict(docs), card_id=row["card"])


def review(configs, source, checks, *, at=AT, window=WINDOW, calendar=None):
    """Read the whole selected synthetic roster once; no draft side effects."""
    if (type(source) is not FixtureDocuments or type(at) is not datetime or at.utcoffset() is None
            or not isinstance(window, tuple) or len(window) != 2
            or any(type(day) is not date for day in window) or window[0] > window[1]):
        raise ValueError("Solo fuente y corte de revisión ficticios.")
    groups, known = _rows(configs, calendar)
    if not isinstance(checks, dict) or set(checks)-known:
        raise ValueError("Revisión de tarjeta ajena al alcance seleccionado.")
    output, members_by_group = [], {}
    for client in sorted(groups):
        profile, cards, rows, blocked = groups[client]
        items, members = [], []
        for ident, reason in sorted(blocked.items()):
            meta = metadata(cards[ident])
            items.append(dict(card=ident, tax=meta.get("impuesto"), jurisdiction=meta.get("jurisdiccion"),
                              period=meta.get("periodo"), legal_due=None, source="No verificada",
                              read="No consultada", filing="No verificada", balance="No verificado",
                              vep="No verificado", payment="No verificado", notice="No verificado",
                              blocker=reason, revision=None))
        for row in rows:
            item, member = _review_member(row, profile, cards[row["card"]], checks.get(row["card"]), source, at)
            items.append(item)
            if member:
                members.append(member)
        members_by_group[client] = members
        output.append(dict(client=client, items=sorted(items,key=lambda item:item["card"])))

    # A voucher or archive appearing under two distinct cards is suspicious:
    # invalidate every affected group rather than letting one claim first.
    seen = {}
    for client, members in members_by_group.items():
        for m in members:
            keys = [("hash",digest) for _,digest in m.proof.reviewed_hashes]
            if m.proof.vep_number:
                keys.append(("vep",m.proof.vep_number))
            for item in keys:
                seen.setdefault(item, set()).add((client,m.card_id))
    repeated = set().union(*(cards for cards in seen.values() if len(cards)>1))
    day = at.astimezone(ART).date()
    for group in output:
        client = group["client"]
        for item in group["items"]:
            if (client,item["card"]) in repeated:
                item["blocker"] = "VEP o respaldo duplicado en otra tarjeta; revisar ambos alcances."
        members = members_by_group[client]
        group.update(ready=False, batch=None, members=(), blocker="")
        if any(item["blocker"] for item in group["items"]):
            group["blocker"] = "Una o más tarjetas requieren revisión. No se omiten automáticamente."
            continue
        try:
            result = preview(members, *window, day)
        except (ValueError, KeyError, TypeError):
            group["blocker"] = "Límite o coherencia del lote no verificado; revisar selección."
            continue
        if not result["batch"]:
            group["blocker"] = "Vencimiento, documentación o alcance fuera de la ventana de revisión."
            continue
        group.update(ready=True, batch=result["batch"], members=tuple(members))
    revision = _seal([at, window, [(g["client"], g["items"], g["blocker"],
                                    g["batch"]["revision"] if g["batch"] else None) for g in output]])
    return dict(mode="SOLO_FIXTURES", as_of=day, revision=revision, groups=output,
                external_writes=0, new_veps=0, payments=0, sends=0)


def approval(result, selected):
    selected = tuple(selected)
    ready = {g["client"] for g in result["groups"] if g["ready"]}
    if not selected or len(selected) != len(set(selected)) or not set(selected) <= ready:
        raise ValueError("Seleccioná explícitamente clientes completos y sin bloqueos.")
    return _seal([result["revision"], sorted(selected)])


def rehearse(queue, mailbox, configs, source, checks, selected, approved, *, at=AT, window=WINDOW,
              now=AT, calendar=None):
    """Re-read and compare the exact fixture review before existing batch dispatch."""
    if (type(queue) is not Queue or type(mailbox) is not FixtureMailbox
            or mailbox.config.account_id != "1"
            or type(now) is not datetime or now.utcoffset() is None):
        raise ValueError("Solo diario y buzón ficticios.")
    selected = tuple(selected)
    result = review(configs, source, checks, at=at, window=window, calendar=calendar)
    if approval(result, selected) != approved:
        raise ValueError("La revisión o selección cambió. No repetir el guardado.")
    output = {}
    for g in result["groups"]:
        if g["client"] not in selected:
            continue
        if now.astimezone(ART).date() != at.astimezone(ART).date():
            output[g["client"]] = "Revisión humana: el corte cambió; no iniciar otro aviso."
            continue
        try:
            pin = stage(queue,g["members"],*window,result["as_of"],at)
            output[g["client"]] = dispatch(queue,g["members"],*window,result["as_of"],at,now,mailbox,
                                           approved=pin,absence_reviewed=True)
        except ValueError:
            output[g["client"]] = "Revisión humana: lote ya revisado o cambió; no iniciar otro guardado."
    return output


def demo(scenario=OPTIONS[0]):
    """Four distinct fictional fiscal profiles; no impossible real-regime inference."""
    if scenario not in OPTIONS:
        raise ValueError("Escenario ficticio no admitido.")
    base = demo_config()
    configs, records, checks = [], {}, {}
    # IVA+CM, IVA+ARBA, Monotributo and Autónomos are separate test accounts.
    groups = (("CM","00000000019",(0,1)), ("ARBA","00000000027",(0,3)),
              ("MONO","00000000035",(5,)), ("AUTO","00000000043",(4,)))
    serial = 0
    for label,cuit,indices in groups:
        cid, pid = f"DEMO-{label}",f"DEMO-FICHA-{label}"
        selected = [dict(base["cards"][i],id=f"DEMO-{label}-TARJETA-{i+1}",cliente=cid,
                         serie_id=f"DEMO-{label}-SERIE-{i+1}") for i in indices]
        cfg = dict(mode="STAGING_CARD_VALIDATION",enabled=False,client_id=cid,profile_id=pid,
                   card_ids=[row["id"] for row in selected],
                   clients=[dict(id=cid,cliente=cid,estado="Activo")],
                   profiles=[dict(id=pid,cliente=cid,cuit=cuit)],cards=selected)
        configs.append(cfg)
        rows, blocked = plan(cid,pid,cfg["card_ids"],cfg["clients"],cfg["profiles"],selected,_fixture=True)
        if blocked:
            raise ValueError("El catálogo no resolvió una fecha de prueba.")
        for row in rows:
            serial += 1
            key, due = row["key"],row["due"]
            tax, route = key.tax,(key.tax,key.jurisdiction)
            balance = Decimal("20.42") if key.jurisdiction!="COMARB" and not (label=="ARBA" and tax=="IVA") else Decimal(0)
            credit = Decimal("12.30") if label=="ARBA" and tax=="IVA" else Decimal(0)
            medium, network = ("QR","ARCA") if label=="MONO" else ("","Red Link")
            candidate = Candidate(key,due,balance,credit=credit,network=network,medium=medium)
            if tax=="IVA":
                inputs=(("debito",balance),("credito",Decimal(0)),("deducciones",credit))
            elif tax=="IIBB":
                inputs=(("impuesto",balance),("deducciones",credit))
            elif tax=="MONOTRIBUTO":
                inputs=(("impositivo",Decimal("5.12")),("previsional",Decimal("10.20")),("obra_social",Decimal("5.10")))
            else:
                inputs=(("cargo",balance),)
            ref = f"99887766{serial:02d}"
            receipt = (Receipt(key,FORMS[route],0,"DEMO-ACUSE-"+ref,DAY,balance,credit) if route in FORMS else None)
            kinds = {"ddjj","acuse"} if receipt else {"constancia"}
            voucher = (Proof(key,"vep",f"990000{serial:02d}",balance,DAY,due+timedelta(days=2),
                             network=network,medium=medium,status="active") if balance else None)
            docs = {kind:f"%PDF-DEMO {cid}/{tax}/{key.jurisdiction}/{key.period}/{ref}/{kind}".encode()
                    for kind in kinds|({"vep"} if voucher else set())}
            if medium=="QR":
                docs["qr"]=f"\x89PNG\r\n\x1a\nDEMO {cid}/{voucher.ref}".encode("latin-1")
            qr = sha256(docs["qr"]).hexdigest() if "qr" in docs else ""
            record=Record(candidate,inputs,docs,receipt,voucher,reviewed_qr=qr)
            scope, version, agenda = _expected(row,cfg["profiles"][0],next(c for c in selected if c["id"]==row["card"]))
            grant = ReadGrant(Channel.VERIFIED_IMPORT,key,"fixture:"+CONTRACTS[route].source,DAY)
            check=Review(row["card"],scope,version,agenda,grant,ref,0,
                         tuple(sorted((k,sha256(v).hexdigest()) for k,v in docs.items())),
                         "Ausencia verificada en fixture",DAY)
            if scenario==OPTIONS[1] and key.jurisdiction=="COMARB":
                record=replace(record,receipt=None,documents={k:v for k,v in docs.items() if k!="acuse"})
            elif scenario==OPTIONS[2] and label=="MONO":
                check=replace(check,grant=replace(grant,ends_on=DAY-timedelta(days=1)))
            elif scenario==OPTIONS[3] and label=="AUTO":
                record=replace(record,payment=Proof(key,"payment","DEMO-MOVIMIENTO-AUTO",balance,DAY,status="accredited"))
            elif scenario==OPTIONS[4] and label=="CM" and tax=="IVA":
                check=replace(check,notice_state="Aviso enviado existente en fixture")
            elif scenario==OPTIONS[5] and key.jurisdiction=="BUENOS AIRES":
                record=replace(record,documents=dict(docs,ddjj=docs["ddjj"]+b" cambiado"))
            elif scenario==OPTIONS[6] and label=="MONO":
                record=replace(record,documents={k:v for k,v in docs.items() if k!="qr"})
            records[key]=record
            checks[row["card"]]=check
    return configs, FixtureDocuments(records), checks
