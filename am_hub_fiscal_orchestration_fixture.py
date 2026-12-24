"""Local documentary orchestration; no live adapters or filesystem imports."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal
from hashlib import sha256
import json
import sqlite3
from typing import Protocol

from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import Evidence, FixtureMailbox, Scope, source_documents
from am_hub_fiscal_filing_acceptance import FORMS, Receipt
from am_hub_fiscal_pilot import Candidate, Obligation, Proof
from am_hub_fiscal_route_acceptance import CONTRACTS, examine
from am_hub_fiscal_route_delivery import _verify_mono_components
from am_hub_fiscal_source_contract import Channel, ReadGrant


@dataclass(frozen=True)
class Record:
    candidate: Candidate
    inputs: tuple
    documents: dict
    receipt: Receipt = None
    voucher: Proof = None
    payment: Proof = None
    reviewed_qr: str = ""


class Documents(Protocol):
    def read(self, key: Obligation) -> Record: ...


class FixtureDocuments:
    def __init__(self, records):
        self.records = records.copy()

    def read(self, key):
        return self.records[key]


def _checkpoint(queue, key, step, payload):
    identity = sha256(json.dumps([key.holder,key.period,key.tax,key.jurisdiction]).encode()).hexdigest()
    encoded = json.dumps(payload, sort_keys=True)
    with closing(sqlite3.connect(queue.path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS fixture_checkpoint(
                   obligation TEXT, step TEXT, evidence TEXT, PRIMARY KEY(obligation,step))""")
        db.execute("INSERT OR IGNORE INTO fixture_checkpoint VALUES (?,?,?)", (identity,step,encoded))
        if db.execute("SELECT evidence FROM fixture_checkpoint WHERE obligation=? AND step=?",
                      (identity,step)).fetchone() != (encoded,):
            raise ValueError("La evidencia cambió; necesita una revisión nueva.")


def review_inputs(record):
    """Shared pure calculation gate for a reviewed synthetic fiscal record."""
    candidate = record.candidate
    key = candidate.key
    route = key.tax, key.jurisdiction
    inputs = dict(record.inputs)
    if len(inputs) != len(record.inputs) or not all(isinstance(v,Decimal) and v.is_finite() and v>=0
                                                    for v in inputs.values()):
        raise ValueError("Insumos inválidos.")
    needs_filing = route in FORMS
    if needs_filing:
        expected = {"debito","credito","deducciones"} if key.tax == "IVA" else {"impuesto","deducciones"}
        if set(inputs) != expected:
            raise ValueError("Falta papel de trabajo de prueba.")
        net = (inputs["debito"]-inputs["credito"] if key.tax=="IVA" else inputs["impuesto"])-inputs["deducciones"]
        if (max(net,Decimal(0)),max(-net,Decimal(0))) != (candidate.balance,candidate.credit):
            raise ValueError("Saldo no conciliado con el papel de trabajo.")
    elif key.tax=="MONOTRIBUTO":
        _verify_mono_components(inputs, candidate.balance)
    elif inputs != {"cargo":candidate.balance}:
        raise ValueError("Cargo del período sin conciliar.")
    return inputs


def run_fixture(queue: Queue, source: Documents, key: Obligation, mailbox, scheduled: datetime,
                now: datetime, *, agenda_revision=1, existing_id=None):
    route = key.tax,key.jurisdiction
    if (type(source) is not FixtureDocuments or type(mailbox) is not FixtureMailbox
            or not key.holder.startswith("DEMO-")
            or route not in CONTRACTS
            or now.utcoffset() is None or scheduled.utcoffset() is None):
        raise ValueError("Solo prueba local y alcance ficticio explícito.")
    day = now.astimezone(ART).date()
    record = source.read(key)
    candidate, docs = record.candidate, record.documents
    if (candidate.key != key or candidate.balance is None or candidate.due is None
            or any(not isinstance(v,bytes) or not v.startswith(b"%PDF-DEMO") for k,v in docs.items() if k != "qr")):
        raise ValueError("Expediente de prueba incompatible.")
    inputs = review_inputs(record)
    needs_filing = route in FORMS
    _checkpoint(queue,key,"calculo", {k:str(v) for k,v in inputs.items()})
    scope = Scope(key.holder,"00000000019",key.period,"1","fixture@example.com",*route)
    required = source_documents(scope)
    if not required <= set(docs):
        return {"estado":"Falta documentación", "pago":"No verificado"}
    _checkpoint(queue,key,"artefacto", {kind:sha256(docs[kind]).hexdigest() for kind in sorted(required)})
    grant = ReadGrant(Channel.VERIFIED_IMPORT, key, "fixture:"+CONTRACTS[route].source, day)
    status = examine(candidate, day, grants=(grant,),
                     receipts=(record.receipt,) if record.receipt else (),
                     proofs=tuple(p for p in (record.voucher,record.payment) if p is not None))
    filing = status["acuse"]
    if needs_filing and not filing.startswith("DDJJ presentada"):
        return {"estado":filing,"pago":"No verificado"}
    _checkpoint(queue,key,"acuse", {"estado":filing, "referencia":record.receipt.ref if record.receipt else None})
    if status["resultado"] == "Pago acreditado":
        _checkpoint(queue,key,"pago", {"estado":"Acreditado en fixture","referencia":record.payment.ref})
        return {"estado":"Omitido: pago acreditado en fixture","pago":"Acreditado en fixture"}
    if record.payment is not None:
        return {"estado":status["resultado"],"pago":"No verificado"}
    payable = candidate.balance > 0
    if payable and (status["resultado"]!="VEP oficial reutilizable" or "vep" not in docs):
        return {"estado":"VEP no verificado","pago":"No verificado"}
    if status["resultado"] not in ("VEP oficial reutilizable","Sin saldo","Saldo a favor"):
        return {"estado":status["resultado"],"pago":"No verificado"}
    voucher = record.voucher if payable else None
    if voucher and voucher.medium == "QR":
        if route not in {("MONOTRIBUTO","NACIONAL"),("AUTONOMOS","NACIONAL")}:
            raise ValueError("QR fuera del expediente ficticio revisado.")
        # Freeze the known voucher even if the QR has not been recovered yet.
        _checkpoint(queue,key,"vep_qr_pending", {"referencia":voucher.ref,
                    "expiracion":str(voucher.expires), "red":voucher.network,
                    "pdf":sha256(docs["vep"]).hexdigest()})
        qr = docs.get("qr")
        if qr is None:
            return {"estado":"Recuperar QR del mismo VEP","pago":"No verificado"}
        if (not isinstance(qr, bytes) or not qr.startswith(b"\x89PNG\r\n\x1a\nDEMO")
                or sha256(qr).hexdigest() != record.reviewed_qr):
            raise ValueError("QR fuera del expediente ficticio revisado.")
    elif "qr" in docs or record.reviewed_qr:
        raise ValueError("QR sin volante de esa modalidad.")
    _checkpoint(queue,key,"vep", {"referencia":voucher.ref,"expiracion":str(voucher.expires),
                                  "pdf":sha256(docs["vep"]).hexdigest(),
                                  **({"qr":record.reviewed_qr} if record.reviewed_qr else {})}
                if voucher else {"estado":"No aplica"})
    money = lambda n: f"{n:.2f}".replace(".",",")
    def result():
        return "A pagar" if payable else "Saldo a favor" if candidate.credit else "Sin saldo"
    reference = record.receipt.ref.removeprefix("DEMO-ACUSE-") if record.receipt else "9900000001"
    proof = Evidence(scope, reference, candidate.due, money(candidate.balance),
                     tuple(sorted((k,sha256(v).hexdigest()) for k,v in docs.items())), True,
                     credit=money(candidate.credit), vep_number=voucher.ref if voucher else "",
                     vep_amount=money(voucher.amount) if voucher else "",
                     vep_expires=voucher.expires if voucher else None,
                     unpaid_verified_on=voucher.checked if voucher else None,
                     reviewed_at=datetime.combine(voucher.checked,time.min,ART) if voucher else None)
    fields = dict(cliente="Titular ficticio",email=scope.email,resultado=result(),
                  monto=money(candidate.balance or candidate.credit))
    queue.stage(scope,proof,fields,docs,scheduled)
    delivery = queue.tick(scope,proof,fields,mailbox,now,approved=queue._binding(scope,proof,fields),
                          agenda_revision=agenda_revision,existing_id=existing_id,absence_reviewed=True)
    if delivery.startswith("Borrador verificado"):
        _checkpoint(queue,key,"borrador", {"estado":delivery})
    return {"estado":delivery,"pago":"No verificado"}
