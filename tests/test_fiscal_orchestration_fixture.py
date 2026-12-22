from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
import sqlite3

import pytest

from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import FixtureMailbox
from am_hub_fiscal_filing_acceptance import Receipt
from am_hub_fiscal_orchestration_fixture import FixtureDocuments, Record, run_fixture
from am_hub_fiscal_pilot import Candidate, Obligation, Proof
from am_hub_zoho_drafts import ZohoDraftError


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
