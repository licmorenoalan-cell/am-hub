from dataclasses import replace
from datetime import date

import pytest

from am_hub_fiscal_case_view import Evidence, checked_notice, dossier
from am_hub_fiscal_supervised_intake import Case


def test_historical_dossier_reconciles_without_unlocking_writes():
    case = Case("card","00000000019","2026-10",("MONOTRIBUTO","NACIONAL"),
                date(2026,10,20),"123456789","cuota","a"*64)
    now = date(2026,12,22)
    ext = Evidence(case,"external_payment",{"state":"external_payment_receipt_matched"})
    portal = Evidence(case,"portal",{"payment":"operator_observed_imputation","vep":"issued"})
    notice = dict(period=case.period,reference=case.reference,agenda_revision=case.agenda_revision,
                  folder="Sent",sha256="b"*64)
    sent = Evidence(case,"notice",checked_notice(case,notice))
    for evidence in ([ext],[sent],[ext,portal,sent]):
        row = dossier(case,evidence,as_of=now)
        assert row["overdue"] and row["may_review_historical_evidence"]
        assert row["duplicate_block"]=="external_payment_or_sent_notice"
        assert not row["new_vep_allowed"] and not row["new_draft_allowed"]
    assert dossier(case,[ext],as_of=now)["fiscal_imputation"]=="not_verified"
    with pytest.raises(ValueError):
        checked_notice(case,dict(notice,folder="Drafts"))
    with pytest.raises(ValueError):
        dossier(case,[replace(ext,case=replace(case,period="2026-11"))],as_of=now)
    iva = replace(case,route=("IVA","NACIONAL"))
    assert dossier(iva,[Evidence(iva,"receipt",{"presentation":"document_match"})],as_of=now)["filing"]=="document_match"


@pytest.mark.parametrize("flag,visible", [(None,False),("1",True)])
def test_dossier_view_off_by_default(monkeypatch,flag,visible):
    from streamlit.testing.v1 import AppTest
    monkeypatch.delenv("AMHUB_FISCAL_CASE_PREVIEW",raising=False)
    if flag:
        monkeypatch.setenv("AMHUB_FISCAL_CASE_PREVIEW",flag)
    app=AppTest.from_string("""import streamlit as st
from am_hub_fiscal_pilot_ui import render
st.session_state.role = "admin_general"
render(st)
""").run()
    assert not app.exception
    assert any(x.label=="Expediente fiscal por tarjeta · prueba" for x in app.expander)==visible
