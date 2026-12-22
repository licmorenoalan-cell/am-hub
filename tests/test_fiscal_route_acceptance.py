from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from am_hub_fiscal_filing_acceptance import FORMS, Receipt
from am_hub_fiscal_pilot import Candidate, Obligation, Proof
from am_hub_fiscal_route_acceptance import CONTRACTS, examine, preview
from am_hub_fiscal_source_contract import Channel, ReadGrant
from am_hub_fiscal_worker import SuspendedInput


@pytest.mark.parametrize("route", CONTRACTS)
def test_route_scope_evidence_and_no_side_effects(route):
    day = date(2026, 12, 23)
    key = Obligation("DEMO-TITULAR", *route, "2026-11")
    candidate = Candidate(key, day, Decimal("20"), network="Red Link")
    grant = ReadGrant(Channel.VERIFIED_IMPORT, key, "fixture:" + CONTRACTS[route].source, day)
    vep = Proof(key, "vep", "DEMO-VEP", Decimal("20"), day, day+timedelta(days=1),
                network="Red Link", status="active")
    with pytest.raises(SuspendedInput):
        examine(candidate, day, grants=(replace(grant, ends_on=day-timedelta(days=1)),), proofs=(vep,))
    with pytest.raises(SuspendedInput):
        examine(candidate, day, grants=(grant,), proofs=(replace(vep, key=replace(key, holder="DEMO-OTRO")),))
    with pytest.raises(SuspendedInput):
        examine(candidate, day, grants=(grant,), proofs=(replace(vep, kind="filed"),))
    empty = examine(candidate, day, grants=(grant,))
    assert empty["resultado"] == "Evidencia incompleta" and empty["borrador"] == "No generado"
    receipts = (Receipt(key, FORMS[route], 0, "DEMO-ACUSE-SCOPED", day, candidate.balance, candidate.credit),) if route in FORMS else ()
    if receipts:
        assert "acuse" in examine(candidate, day, grants=(grant,), proofs=(vep,))["motivo"]
        assert examine(candidate, day, grants=(grant,), receipts=receipts)["resultado"] == "Evidencia incompleta"
    existing = examine(candidate, day, grants=(grant,), receipts=receipts, proofs=(vep,))
    assert existing["resultado"] == "VEP oficial reutilizable"
    assert existing["operaciones_externas"] == 0 and existing["borrador"] == "No generado"
    paid = replace(vep, kind="payment", status="accredited")
    assert examine(candidate, day, grants=(grant,), receipts=receipts, proofs=(paid,))["resultado"] == "Pago acreditado"


def test_admin_smoke_has_all_routes(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("AMHUB_FISCAL_ROUTE_READINESS_PREVIEW", "1")
    app = AppTest.from_string("""
import streamlit as st
from am_hub_fiscal_pilot_ui import render
st.session_state.role = "admin_general"
render(st)
""").run()
    next(box for box in app.checkbox if box.label == "Comparar cobertura fiscal por obligación").check().run()
    assert not app.exception and len(app.dataframe[0].value) == len(CONTRACTS) == 7
    app.selectbox[0].select("A pagar").run()
    assert not app.exception
    rows = app.dataframe[0].value
    assert (rows["Borrador de prueba"] == "Verificado en buzón ficticio").sum() == 7
    assert (rows["Pago real"] == "No comprobado").all()
    assert {(row["impuesto"], row["jurisdiccion"]) for row in preview()} == set(CONTRACTS)
