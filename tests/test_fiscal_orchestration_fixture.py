from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
import sqlite3

import pytest

from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import FixtureMailbox
from am_hub_fiscal_filing_acceptance import FORMS, Receipt
from am_hub_fiscal_orchestration_fixture import FixtureDocuments, Record, run_fixture
from am_hub_fiscal_pilot import Candidate, Obligation, Proof
from am_hub_zoho_drafts import ZohoDraftError
from am_hub_fiscal_route_acceptance import CONTRACTS
from am_hub_fiscal_worker import SuspendedInput
from am_hub_payment_notice import body_html


@pytest.fixture
def evidence(tmp_path):
    tmp_path.chmod(0o700)
    queue = Queue(tmp_path.resolve())
    clock = datetime(2026,12,21,18,tzinfo=ART)
    day = clock.date()
    iva = Obligation("DEMO-A","IVA","NACIONAL","2026-11")
    mono = Obligation("DEMO-B","MONOTRIBUTO","NACIONAL","2026-12")
    D = Decimal
    invoice = Candidate(iva,day,D("20"),network="Red Link")
    ccma = Candidate(mono,day,D("20"),network="Red Link")
    def vep(key, number):
        return Proof(key,"vep",number,D("20"),day,day+timedelta(days=1),network="Red Link",status="active")
    records = {
        iva: Record(invoice,(("debito",D("50")),("credito",D("25")),("deducciones",D("5"))),
                    {k:f"%PDF-DEMO IVA {k}".encode() for k in ("ddjj","acuse","vep")},
                    Receipt(iva,"F2051",0,"DEMO-ACUSE-9988776610",day,D("20"),D("0")),vep(iva,"90000001")),
        mono: Record(ccma,(("impositivo",D("4")),("previsional",D("10")),("obra_social",D("6"))),
                     {k:f"%PDF-DEMO CCMA {k}".encode() for k in ("constancia","vep")},
                     voucher=vep(mono,"90000002")),
    }
    return queue,clock,iva,mono,records


def test_two_routes_checkpoint_and_recovery_without_duplicate(evidence,monkeypatch):
    queue,clock,iva,mono,records = evidence
    source = FixtureDocuments(records)
    mailbox = FixtureMailbox()
    assert run_fixture(queue,source,iva,mailbox,clock,clock-timedelta(seconds=1))["estado"] == "Programado"
    assert not mailbox.drafts
    assert run_fixture(queue,source,iva,mailbox,clock,clock)["pago"] == "No verificado"
    save = mailbox.create_draft
    def lost_response(fields, documents):
        save(fields, documents)
        raise ZohoDraftError("Resultado incierto de fixture.")
    monkeypatch.setattr(mailbox,"create_draft",lost_response)
    assert run_fixture(queue,source,mono,mailbox,clock,clock)["estado"].startswith("Revisión humana")
    assert run_fixture(Queue(queue.root),source,mono,mailbox,clock,clock)["estado"].startswith("Revisión humana")
    assert len(mailbox.drafts) == 2
    with sqlite3.connect(queue.path) as conn:
        assert conn.execute("SELECT count(*) FROM fixture_checkpoint WHERE step='borrador'").fetchone() == (1,)
    for key, msg in ((iva,"1"),(mono,"2")):
        outcome=run_fixture(Queue(queue.root),source,key,mailbox,clock,clock,existing_id=msg)
        assert outcome=={"estado":"Borrador verificado · no enviado","pago":"No verificado"}
    assert len(mailbox.drafts)==2
    with sqlite3.connect(queue.path) as conn:
        assert dict(conn.execute("SELECT step,count(*) FROM fixture_checkpoint GROUP BY step"))=={
            "calculo":2,"artefacto":2,"acuse":2,"vep":2,"borrador":2}


def test_vep_without_receipt_and_missing_ccma_vep_do_not_create_draft(evidence):
    queue,clock,iva,mono,records=evidence
    source=FixtureDocuments({iva:replace(records[iva],receipt=None),mono:replace(records[mono],voucher=None)})
    mailbox=FixtureMailbox()
    assert run_fixture(queue,source,iva,mailbox,clock,clock)["estado"]=="Presentación no acreditada"
    assert run_fixture(queue,source,mono,mailbox,clock,clock)["estado"]=="VEP no verificado"
    assert not mailbox.drafts


@pytest.mark.parametrize("variant", [
    "solo_archivado", "en_transito", "expirado", "expira_hoy", "estado_viejo",
    "otro_titular", "otro_periodo", "otro_impuesto", "otro_importe", "otra_red",
    "sin_pdf", "pago_externo_sin_imputar",
])
def test_iva_payable_evidence_never_drafts_when_a_payment_gate_is_unverified(evidence, variant):
    queue, clock, iva, _, records = evidence
    record = records[iva]
    voucher, day = record.voucher, clock.date()
    changes = {
        "solo_archivado": dict(status="recorded"),
        "en_transito": dict(status="nuevo"),
        "expirado": dict(expires=day-timedelta(days=1)),
        "expira_hoy": dict(expires=day),
        "estado_viejo": dict(checked=day-timedelta(days=1)),
        "otro_titular": dict(key=replace(iva,holder="DEMO-OTRO")),
        "otro_periodo": dict(key=replace(iva,period="2026-10")),
        "otro_impuesto": dict(key=replace(iva,tax="GANANCIAS")),
        "otro_importe": dict(amount=Decimal("21")),
        "otra_red": dict(network="Banelco"),
    }
    if variant in changes:
        record = replace(record,voucher=replace(voucher,**changes[variant]))
    elif variant == "sin_pdf":
        record = replace(record,documents={k:v for k,v in record.documents.items() if k != "vep"})
    else:
        record = replace(record,payment=Proof(iva,"payment","DEMO-EXTERNO",Decimal("20"),day,status="recorded"))
    source = FixtureDocuments({iva:record})
    box = FixtureMailbox()
    restarted = Queue(queue.root)
    if variant in ("otro_titular", "otro_periodo", "otro_impuesto"):
        for current in (queue, restarted):
            with pytest.raises(SuspendedInput, match="evidencia inequívoca"):
                run_fixture(current,source,iva,box,clock,clock)
    else:
        result = run_fixture(queue,source,iva,box,clock,clock)
        assert result["pago"] == "No verificado"
        assert run_fixture(restarted,source,iva,box,clock,clock) == result
    assert not box.drafts
    with sqlite3.connect(queue.path) as db:
        assert db.execute("SELECT count(*) FROM fixture_checkpoint WHERE step='borrador'").fetchone() == (0,)


def test_iva_payable_valid_voucher_drafts_once_with_exact_attachments_after_restart(evidence):
    from hashlib import sha256
    queue, clock, iva, _, records = evidence
    record = records[iva]
    source = FixtureDocuments({iva:record})
    box = FixtureMailbox()
    expected = {"estado":"Borrador verificado · no enviado","pago":"No verificado"}
    assert run_fixture(queue,source,iva,box,clock,clock) == expected
    assert run_fixture(Queue(queue.root),source,iva,box,clock,clock) == expected
    assert len(box.drafts) == 1
    fields, attachments = next(iter(box.drafts.values()))
    assert fields["email"] == "fixture@example.com"
    assert "90000001" in body_html(fields)
    assert {sha256(data).hexdigest() for _,data in attachments} == {
        sha256(data).hexdigest() for data in record.documents.values()}


def test_ccma_qr_recovery_stays_with_exact_voucher_and_drafts_once(evidence):
    from hashlib import sha256
    queue, clock, _, mono, records = evidence
    record = records[mono]
    record = replace(record,candidate=replace(record.candidate,medium="QR",network="ARCA"),
                     voucher=replace(record.voucher,medium="QR",network="ARCA"))
    box = FixtureMailbox()
    run = lambda q,r: run_fixture(q,FixtureDocuments({mono:r}),mono,box,clock,clock)
    assert run(queue,record)["estado"] == "Recuperar QR del mismo VEP"
    assert not box.drafts
    qr = b"\x89PNG\r\n\x1a\nDEMO QR de prueba"
    good = replace(record,documents=dict(record.documents,qr=qr),reviewed_qr=sha256(qr).hexdigest())
    with pytest.raises(ValueError,match="evidencia cambió"):
        run(Queue(queue.root),replace(good,documents=dict(good.documents,vep=b"%PDF-DEMO VEP distinto")))
    with pytest.raises(ValueError,match="evidencia cambió"):
        run(Queue(queue.root),replace(good,voucher=replace(good.voucher,ref="90000003")))
    with pytest.raises(ValueError,match="QR fuera"):
        run(Queue(queue.root),replace(good,documents=dict(good.documents,qr=qr+b" ajeno")))
    assert not box.drafts
    assert run(Queue(queue.root),good)["estado"] == "Borrador verificado · no enviado"
    assert run(Queue(queue.root),good)["estado"] == "Borrador verificado · no enviado"
    assert len(box.drafts) == 1
    _, files = next(iter(box.drafts.values()))
    assert [(name,data) for name,data in files if name.endswith(".png")] == [
        ("QR Monotributo 2026-12.png",qr)]
    replacement = qr + b" otra revision"
    with pytest.raises(ValueError,match="evidencia cambió"):
        run(Queue(queue.root),replace(good,documents=dict(good.documents,qr=replacement),
                                     reviewed_qr=sha256(replacement).hexdigest()))
    assert len(box.drafts) == 1


def test_ccma_qr_timeout_after_save_reconciles_without_second_post(evidence, monkeypatch):
    from hashlib import sha256
    queue, clock, _, mono, records = evidence
    base = records[mono]
    qr = b"\x89PNG\r\n\x1a\nDEMO exact QR"
    record = replace(base, candidate=replace(base.candidate, medium="QR", network="ARCA"),
                     voucher=replace(base.voucher, medium="QR", network="ARCA"),
                     documents=dict(base.documents, qr=qr), reviewed_qr=sha256(qr).hexdigest())
    source = FixtureDocuments({mono:record})
    box = FixtureMailbox()
    save = box.create_draft
    attempts = []

    def lost_response(fields, attachments):
        attempts.append(True)
        save(fields, attachments)
        raise ZohoDraftError("Resultado incierto de fixture.")

    monkeypatch.setattr(box, "create_draft", lost_response)
    assert run_fixture(queue,source,mono,box,clock,clock)["estado"].startswith("Revisión humana")
    assert run_fixture(Queue(queue.root),source,mono,box,clock,clock)["estado"].startswith("Revisión humana")
    with pytest.raises(KeyError):
        run_fixture(Queue(queue.root),source,replace(mono,holder="DEMO-OTRO"),box,clock,clock)
    result = run_fixture(Queue(queue.root),source,mono,box,clock,clock,existing_id="1")
    assert result == {"estado":"Borrador verificado · no enviado","pago":"No verificado"}
    assert len(attempts) == len(box.drafts) == 1
    assert any(name.endswith(".png") and data == qr for name,data in box.drafts["1"][1])


@pytest.mark.parametrize("scenario", ["A pagar","Sin saldo","Saldo a favor","Pago","Falta evidencia"])
def test_seven_routes_in_one_queue_and_restart(tmp_path, scenario):
    tmp_path.chmod(0o700)
    clock = datetime(2026,12,21,18,tzinfo=ART)
    day = clock.date()
    queue, mailbox = Queue(tmp_path.resolve()), FixtureMailbox()
    expected = {}
    records = {}
    for index, route in enumerate(CONTRACTS, 1):
        tax, jurisdiction = route
        key = Obligation("DEMO-COMUN",tax,jurisdiction,"2026-11")
        balance = Decimal(20 if scenario in ("A pagar","Pago","Falta evidencia") else 0)
        credit = Decimal(8 if scenario == "Saldo a favor" and route in FORMS else 0)
        if tax == "IVA":
            inputs = (("debito",balance),("credito",Decimal(0)),("deducciones",credit))
        elif tax == "IIBB":
            inputs = (("impuesto",balance),("deducciones",credit))
        elif tax == "MONOTRIBUTO":
            inputs = (("impositivo",balance/5),("previsional",balance/2),("obra_social",balance*3/10))
        else:
            inputs = (("cargo",balance),)
        candidate = Candidate(key,day,balance,credit=credit,network="Red Link")
        docs = {"ddjj","acuse"} if route in FORMS else {"constancia"}
        receipt = Receipt(key,FORMS[route],0,f"DEMO-ACUSE-99887766{index:02d}",day,balance,credit) if route in FORMS and scenario!="Falta evidencia" else None
        voucher = None
        if scenario == "A pagar":
            docs.add("vep")
            voucher = Proof(key,"vep",f"9900000{index}",balance,day,day+timedelta(days=1),network="Red Link",status="active")
        payment = Proof(key,"payment",f"DEMO-PAGO-{index}",balance,day,status="accredited") if scenario=="Pago" else None
        records[key] = Record(candidate,inputs,{k:f"%PDF-DEMO {tax}/{jurisdiction}/{k}".encode()
                                                for k in docs},receipt,voucher,payment)
        expected[key] = docs
    source=FixtureDocuments(records)
    for key in records:
        first=run_fixture(queue,source,key,mailbox,clock,clock)
        assert run_fixture(Queue(queue.root),source,key,mailbox,clock,clock)==first
        if scenario=="Pago":
            assert first["estado"]=="Omitido: pago acreditado en fixture"
        elif scenario=="Falta evidencia":
            assert first["estado"] in ("Presentación no acreditada","VEP no verificado")
        else:
            assert first=={"estado":"Borrador verificado · no enviado","pago":"No verificado"}
            fields, attachments=list(mailbox.drafts.values())[-1]
            html=body_html(fields)
            assert all(label in html for label in ("Impuesto","Importe","N.º de VEP","Vencimiento","Calendario"))
            assert {name.split()[0].lower() for name,_ in attachments} == expected[key]
            assert ("Agendar vencimiento" in html) == (scenario=="A pagar")
            if scenario == "Saldo a favor":
                assert ("Saldo a favor" in html) == ((key.tax,key.jurisdiction) in FORMS)
    assert len(mailbox.drafts)==(0 if scenario in ("Pago","Falta evidencia") else 7)
