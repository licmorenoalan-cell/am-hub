"""Durable draft-only IVA handoff; no filing, payment or send operations."""
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import os
from tempfile import TemporaryDirectory
from pathlib import Path
import re
import sqlite3

from am_hub_payment_notice import amount, validate, MAX_BYTES
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_zoho_drafts import ZohoDraftError


@dataclass(frozen=True)
class Scope:
    profile_id: str
    cuit: str
    period: str
    account_id: str
    email: str
    tax: str = "IVA"
    jurisdiction: str = "NACIONAL"


ROUTE_LABELS = {
    ("IVA", "NACIONAL"): "IVA", ("IIBB", "BUENOS AIRES"): "Ingresos Brutos · ARBA Local",
    ("IIBB", "COMARB"): "Ingresos Brutos · Convenio Multilateral CM03",
    ("IIBB", "CABA"): "Ingresos Brutos · AGIP Local",
    ("MONOTRIBUTO", "NACIONAL"): "Monotributo", ("AUTONOMOS", "NACIONAL"): "Autónomos",
    ("GANANCIAS", "NACIONAL"): "Anticipo de Ganancias",
}


def source_documents(scope):
    return {"ddjj", "acuse"} if scope.tax in ("IVA", "IIBB") else {"constancia"}


def fixture_qr_allowed(scope):
    return _fixture_scope(scope) and scope.tax in ("AUTONOMOS", "MONOTRIBUTO") and scope.jurisdiction == "NACIONAL"


def document_bytes_allowed(scope, kind, data):
    return (isinstance(data, bytes) and (data.startswith(b"%PDF-") and len(data) <= MAX_BYTES
            if kind != "qr" else fixture_qr_allowed(scope) and 8 < len(data) <= 2_000_000
            and data.startswith(b"\x89PNG\r\n\x1a\n")))


def obligation_id(scope):
    # Preserve prior IVA claims. Distinct tax/jurisdiction needs a different key.
    parts = [scope.profile_id, scope.period, scope.tax]
    if (scope.tax, scope.jurisdiction) != ("IVA", "NACIONAL"):
        parts.append(scope.jurisdiction)
    return sha256(json.dumps(parts).encode()).hexdigest()


class FixtureMailbox:
    """In-memory side effect only; cannot use credentials, HTTP or external storage."""
    from types import SimpleNamespace
    config = SimpleNamespace(account_id="1")

    def __init__(self):
        self.drafts = {}

    def create_draft(self, fields, attachments):
        identifier = str(len(self.drafts) + 1)
        self.drafts[identifier] = (fields.copy(), tuple(attachments))
        return {"message_id": identifier}

    def verify_draft(self, message_id, fields, attachments):
        if self.drafts.get(message_id) != (fields, tuple(attachments)):
            raise ZohoDraftError("No coincide el borrador ficticio con su expediente.")


@dataclass(frozen=True)
class Evidence:
    scope: Scope
    transaction: str
    due: date
    balance: str
    # From an authorized reviewer or a future verified upstream adapter. These
    # bind the exact files; neither a filename nor a PDF header proves identity.
    reviewed_hashes: tuple
    accepted: bool
    vep_expires: date = None
    vep_amount: str = ""
    unpaid_verified_on: date = None
    credit: str = "0"
    vep_number: str = ""
    reviewed_at: datetime = None


def notice_from_evidence(scope, proof, fields, documents, day):
    # Build a single obligation from the reconciled evidence. Never forward
    # arbitrary fields (e.g. avisos) to the general multi-tax mail composer.
    balance = amount(proof.balance, allow_zero=True)
    credit = amount(proof.credit, allow_zero=True)
    if balance and credit:
        raise ValueError("Saldo final contradictorio: separar el saldo técnico del saldo a favor final.")
    result = "A pagar" if balance else "Saldo a favor" if credit else "Sin saldo"
    if fields.get("resultado") != result or amount(fields.get("monto", ""), allow_zero=True) != (balance or credit):
        raise ValueError("El aviso no coincide con el saldo final revisado.")
    if balance and (proof.unpaid_verified_on != day or proof.due < day or not proof.vep_expires
                    or proof.vep_expires <= day or amount(proof.vep_amount) != balance
                    or not re.fullmatch(r"[0-9]{1,20}", proof.vep_number)
                    or not proof.vep_number.strip("0") or proof.reviewed_at is None
                    or proof.reviewed_at.utcoffset() is None):
        raise ValueError("Falta vigencia, importe o comprobación del VEP y saldo al corte.")
    if not balance and (proof.vep_expires is not None or proof.vep_amount or proof.vep_number
                        or proof.unpaid_verified_on is not None):
        raise ValueError("El expediente sin importe a pagar no debe atribuirse un VEP.")
    kinds = source_documents(scope) | ({"vep"} if balance else set())
    if "qr" in documents and balance and fixture_qr_allowed(scope):
        kinds.add("qr")
    if set(documents) != kinds or any(not document_bytes_allowed(scope,k,v) for k,v in documents.items()):
        raise ValueError("Faltan PDFs requeridos o hay un archivo no admitido.")
    digests = tuple(sorted((k, sha256(v).hexdigest()) for k, v in documents.items()))
    if len({d for _, d in digests}) != len(kinds) or digests != proof.reviewed_hashes:
        raise ValueError("Los adjuntos no corresponden a la revisión vigente.")
    # The calendar must not suggest a date later than either the legal due
    # date or the independently verified expiry of the payment instrument.
    notice = validate(dict(cliente=fields.get("cliente", ""), email=scope.email, periodo=scope.period,
                           impuesto=ROUTE_LABELS[(scope.tax, scope.jurisdiction)], resultado=result, monto=fields["monto"],
                           formato_aviso="tabla_vep", numero_vep=proof.vep_number,
                           vencimiento=(min(proof.due, proof.vep_expires) if balance else proof.due).strftime("%d/%m/%Y")))
    if balance and proof.due != proof.vep_expires:
        notice.update(vencimiento_fiscal=proof.due.strftime("%d/%m/%Y"),
                      expiracion_vep=proof.vep_expires.strftime("%d/%m/%Y"))
    if balance:
        notice["marca_calendario"] = proof.reviewed_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return notice, digests


def _prepare(scope, proof, fields, documents, day):
    validate_cuit(scope.cuit)
    route = scope.tax, scope.jurisdiction
    if not scope.profile_id or scope != proof.scope or route not in ROUTE_LABELS:
        raise ValueError("La evidencia o el buzón no corresponden al alcance.")
    if (not proof.accepted or not re.fullmatch(r"\d{8,16}", proof.transaction)
            or fields.get("email") != scope.email or "," in scope.email or not re.fullmatch(
                r"\d{4}-(?:0[1-9]|1[0-2])", scope.period)):
        raise ValueError("Falta acuse conciliado o destinatario único aprobado.")
    fields, digests = notice_from_evidence(scope, proof, fields, documents, day)
    pdfs = [(f"{k.upper()} {ROUTE_LABELS[route]} {scope.period}." + ("png" if k == "qr" else "pdf"),
             documents[k]) for k in sorted(documents)]
    key = obligation_id(scope)
    version = sha256(json.dumps([scope.cuit,scope.account_id,fields,proof.transaction,digests,
                                 str(proof.vep_expires)],sort_keys=True).encode()).hexdigest()
    return key, version, fields, pdfs


def _fixture_scope(scope):
    return (scope.profile_id.startswith("DEMO-") and scope.cuit.startswith("00")
            and scope.email == "fixture@example.com")


def _journal_path(path, *, create):
    path = Path(path)
    if (not path.is_absolute() or path.name != "fiscal-draft-journal.sqlite3" or path.is_symlink()
            or path.parent.stat().st_mode & 0o077):
        raise ValueError("Usá un directorio privado para el diario fiscal.")
    if create:
        fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
        os.close(fd)
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("El diario no tiene permisos privados.")
    return path


@dataclass(frozen=True)
class FixtureDraftReadback:
    obligation: str
    version: str
    message_id: str
    outcome: str


def reconcile_fixture_readback(path, scope, proof, fields, documents, day, result):
    """Consume simulated reader evidence for an ID already recorded in the journal.

    A real reader handoff needs independent authentication of the result and
    its exact pinned inputs. This fixture accepts neither real scopes nor bare stdout.
    """
    if not _fixture_scope(scope):
        raise ValueError("Solo se admite reconciliación de prueba.")
    key, version, _, _ = _prepare(scope, proof, fields, documents, day)
    if (not isinstance(result, FixtureDraftReadback)
            or result.outcome != "readback_verified"
            or (result.obligation, result.version) != (key, version)
            or not re.fullmatch(r"[0-9]{1,24}", result.message_id)):
        return False
    path = _journal_path(path, create=False)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=15)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT version,message,state FROM iva_draft WHERE obligation=?", (key,)).fetchone()
        if (not row or row[:2] != (version, result.message_id)
                or row[2] not in {"claimed", "verified", "readback_verified"}):
            return False
        if row[2] != "readback_verified":
            db.execute("UPDATE iva_draft SET state='readback_verified' WHERE obligation=?", (key,))
        return True


def run(path, scope, proof, fields, documents, mailbox, day, *, existing_id=None,
        absence_reviewed=False, allow_submit=False):
    if (scope.tax, scope.jurisdiction) != ("IVA", "NACIONAL") and (
            type(mailbox) is not FixtureMailbox or not _fixture_scope(scope)):
        raise ValueError("Esta ruta de borrador solo está habilitada en simulación.")
    if mailbox.config.account_id != scope.account_id:
        raise ValueError("La evidencia o el buzón no corresponden al alcance.")
    key, version, fields, pdfs = _prepare(scope, proof, fields, documents, day)
    path = _journal_path(path, create=True)
    with closing(sqlite3.connect(path, timeout=15)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS iva_draft "
                   "(obligation TEXT PRIMARY KEY, version TEXT NOT NULL, message TEXT, state TEXT NOT NULL)")
        previous=db.execute("SELECT version,message,state FROM iva_draft WHERE obligation=?", (key,)).fetchone()
        if previous and (previous[0]!=version or (existing_id and previous[1] and str(existing_id)!=previous[1])):
            return "Revisión humana: el expediente o borrador cambió"
        if previous and previous[1] and previous[2] == "readback_verified" and _fixture_scope(scope):
            return "Borrador verificado · no enviado"
        message = (previous[1] if previous else None) or (str(existing_id) if existing_id else None)
        if not message and (previous or not allow_submit or not absence_reviewed):
            return "Revisión humana: buscar en Borradores y Enviados; no reintentar"
        if not previous:
            db.execute("INSERT INTO iva_draft VALUES (?,?,?,?)", (key,version,message,"claimed"))
        elif message:
            db.execute("UPDATE iva_draft SET message=? WHERE obligation=?", (message,key))
        db.commit()  # claim before I/O: crash or timeout never permits a second POST
        try:
            if not message:
                message = mailbox.create_draft(fields,pdfs)["message_id"]
                with db:
                    db.execute("UPDATE iva_draft SET message=? WHERE obligation=?", (message,key))
            mailbox.verify_draft(message,fields,pdfs)
        except ZohoDraftError:
            return "Revisión humana: resultado no confirmado; no reintentar creación"
        with db:
            db.execute("UPDATE iva_draft SET state='verified' WHERE obligation=? AND state!='readback_verified'", (key,))
        return "Borrador verificado · no enviado"


def sandbox_preview(result="Sin saldo"):
    """Exercise the same journal and validation stages without any HTTP calls."""
    from types import SimpleNamespace
    from datetime import datetime, timedelta
    from am_hub_fiscal_dispatch import ART, Queue
    from am_hub_fiscal_iva_runner import Grant, Snapshot, Package, tick
    from am_hub_fiscal_card_schedule import demo_config

    class LocalMailbox:
        config = SimpleNamespace(account_id="1")
        saved = None
        posts = 0

        def create_draft(self, fields, attachments):
            self.posts += 1
            self.saved = (fields.copy(), tuple(attachments))
            return {"message_id": "1"}

        def verify_draft(self, message_id, fields, attachments):
            if message_id != "1" or self.saved != (fields, tuple(attachments)):
                raise ZohoDraftError("No coincide la evidencia ficticia.")

    day=date(2026,12,23)
    scope=Scope("DEMO-FICHA","00000000019","2026-11","1","fixture@example.com")
    if result not in ("Sin saldo", "Saldo a favor", "A pagar"):
        raise ValueError("Resultado de prueba no admitido.")
    payable = result == "A pagar"
    balance = "23,04" if payable else "0"
    credit = "56,01" if result == "Saldo a favor" else "0"
    documents={"ddjj":b"%PDF-DDJJ-PRUEBA","acuse":b"%PDF-ACUSE-PRUEBA"}
    if payable:
        documents["vep"] = b"%PDF-VEP-PRUEBA"
    proof=Evidence(scope,"9999999990",day,balance,tuple(sorted(
        (k,sha256(v).hexdigest()) for k,v in documents.items())),True,
        vep_expires=day+timedelta(days=2) if payable else None,
        vep_amount=balance if payable else "", unpaid_verified_on=day if payable else None,
        credit=credit, vep_number="9999999001" if payable else "",
        reviewed_at=datetime(2026,12,23,8,tzinfo=ART) if payable else None)
    fields=dict(email=scope.email,cliente="Cuenta ficticia",resultado=result,
                monto=credit if result == "Saldo a favor" else balance)
    mailbox=LocalMailbox()
    config=demo_config()
    holder="DEMO-FICHA"
    clients=tuple(dict(r,id=holder) for r in config["clients"])
    snapshot=Snapshot(clients,tuple(config["profiles"]),tuple(config["cards"]))
    load=lambda grant:snapshot
    class LocalPortal:
        def read(self, scope, now):
            return Package(proof,fields,documents,delivery="reviewed_absent")
    with TemporaryDirectory(prefix="amhub-draft-demo-") as directory:
        directory=Path(directory).resolve()
        at=datetime(2026,12,23,9,tzinfo=ART)
        queue=Queue(directory)
        grant=Grant(scope,"DEMO-CUENTA",config["card_ids"][0],at+timedelta(hours=1),
                    queue._binding(scope,proof,fields),may_create_draft=True)
        reader=LocalPortal()
        early=tick(queue,grant,load,reader,mailbox,at-timedelta(minutes=1),at,fixture=True)
        first=tick(queue,grant,load,reader,mailbox,at,at,fixture=True)
        second=tick(Queue(directory),grant,load,reader,mailbox,at,at,fixture=True)
    return {"primera_corrida":first, "segunda_corrida":second,
            "antes_del_horario":early,
            "borradores_ficticios_creados":mailbox.posts, "adjuntos_ficticios":len(documents),
            "escrituras_externas":0,
            "aviso": mailbox.saved[0] if mailbox.saved else {}}
