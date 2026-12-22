"""Durable draft-only IVA handoff; no filing, payment or send operations."""
from contextlib import closing
from dataclasses import dataclass
from datetime import date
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


def run(path, scope, proof, fields, documents, mailbox, day, *, existing_id=None,
        absence_reviewed=False, allow_submit=False):
    validate_cuit(scope.cuit)
    if not scope.profile_id or scope != proof.scope or mailbox.config.account_id != scope.account_id:
        raise ValueError("La evidencia o el buzón no corresponden al alcance.")
    if (not proof.accepted or not re.fullmatch(r"\d{8,16}", proof.transaction)
            or fields.get("email") != scope.email or "," in scope.email or not re.fullmatch(
                r"\d{4}-(?:0[1-9]|1[0-2])", scope.period)):
        raise ValueError("Falta acuse conciliado o destinatario único aprobado.")
    fields = validate(dict(fields, periodo=scope.period, impuesto="IVA",
                           vencimiento=proof.due.strftime("%d/%m/%Y")))
    balance = amount(proof.balance, allow_zero=True)
    if amount(fields["monto"], allow_zero=True) != balance or (fields.get("resultado") == "Sin saldo") != (balance == 0):
        raise ValueError("El aviso no coincide con el saldo final revisado.")
    if balance and (proof.unpaid_verified_on != day or proof.due < day or not proof.vep_expires
                    or proof.vep_expires <= day or amount(proof.vep_amount) != balance):
        raise ValueError("Falta vigencia, importe o comprobación del VEP y saldo al corte.")
    kinds = {"ddjj", "acuse"} | ({"vep"} if balance else set())
    if set(documents) != kinds or any(not isinstance(v,bytes) or not v.startswith(b"%PDF-")
                                      or len(v)>MAX_BYTES for v in documents.values()):
        raise ValueError("Faltan PDFs requeridos o hay un archivo no admitido.")
    digests = tuple(sorted((k, sha256(v).hexdigest()) for k,v in documents.items()))
    if len({d for _,d in digests}) != len(kinds) or digests != proof.reviewed_hashes:
        raise ValueError("Los adjuntos no corresponden a la revisión vigente.")
    pdfs = [(f"{k.upper()} IVA {scope.period}.pdf", documents[k]) for k in sorted(documents)]
    key = sha256(json.dumps([scope.profile_id,scope.period,"IVA"]).encode()).hexdigest()
    version = sha256(json.dumps([scope.cuit,scope.account_id,fields,proof.transaction,digests,
                                 str(proof.vep_expires)],sort_keys=True).encode()).hexdigest()
    path = Path(path)
    if (not path.is_absolute() or path.name != "fiscal-draft-journal.sqlite3" or path.is_symlink()
            or path.parent.stat().st_mode & 0o077):
        raise ValueError("Usá un directorio privado para el diario fiscal.")
    fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    os.close(fd)
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("El diario no tiene permisos privados.")
    with closing(sqlite3.connect(path, timeout=15)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS iva_draft "
                   "(obligation TEXT PRIMARY KEY, version TEXT NOT NULL, message TEXT, state TEXT NOT NULL)")
        previous=db.execute("SELECT version,message,state FROM iva_draft WHERE obligation=?", (key,)).fetchone()
        if previous and (previous[0]!=version or (existing_id and previous[1] and str(existing_id)!=previous[1])):
            return "Revisión humana: el expediente o borrador cambió"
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
            db.execute("UPDATE iva_draft SET state='verified' WHERE obligation=?", (key,))
        return "Borrador verificado · no enviado"


def sandbox_preview():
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
    documents={"ddjj":b"%PDF-DDJJ-PRUEBA","acuse":b"%PDF-ACUSE-PRUEBA"}
    proof=Evidence(scope,"9999999990",day,"0",tuple(sorted(
        (k,sha256(v).hexdigest()) for k,v in documents.items())),True)
    fields=dict(email=scope.email,cliente="Cuenta ficticia",resultado="Sin saldo",monto="0")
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
            "escrituras_externas":0}
