import json
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from streamlit.testing.v1 import AppTest
from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_iibb_chain_fixture import demo_cm03_group, prepare_cm03_group
from am_hub_fiscal_import_review import review


def pilot():
    return AppTest.from_string("""
import streamlit as st
from am_hub_fiscal_pilot_ui import render
st.session_state.role = "admin_general"
render(st)
""").run()


def test_iibb_chain_stays_hidden_by_default(monkeypatch):
    monkeypatch.delenv("AMHUB_FISCAL_IIBB_CHAIN_PREVIEW", raising=False)
    app = pilot()
    next(c for c in app.checkbox if c.label == "Comparar cobertura fiscal por obligación").check().run()
    assert not app.exception and all(c.label != "Ensayar circuito IIBB completo" for c in app.checkbox)


def test_iibb_chain_from_pilot_through_import_receipt_and_draft(monkeypatch):
    monkeypatch.setenv("AMHUB_FISCAL_IIBB_CHAIN_PREVIEW","1")
    app = pilot()
    next(c for c in app.checkbox if c.label == "Comparar cobertura fiscal por obligación").check().run()
    next(c for c in app.checkbox if c.label == "Ensayar circuito IIBB completo").check().run()
    for regime in ("Convenio Multilateral","ARBA local"):
        app.selectbox[0].select(regime).run()
        for scenario in ("Saldo a favor","A pagar","Sin acuse"):
            app.selectbox[1].select(scenario).run()
            assert not app.exception and not app.warning
            summary = app.json[0].value
            if isinstance(summary,str):
                summary = json.loads(summary)
            assert summary["tarjeta"].startswith("DEMO-") and summary["portal"] == "No consultado"
            assert summary["pago"] == "No verificado"
            if regime == "Convenio Multilateral":
                assert summary["coeficiente_total"] == "1.0000" and summary["base_total"] == "2800.00"
                assert set(summary["jurisdicciones"]) == {"901", "902"}
                assert sum(Decimal(item["impuesto"]) for item in summary["jurisdicciones"].values()) == Decimal("84.00")
                assert (summary["saldo"], summary["favor"]) == (
                    ("20.00", "0.00") if scenario == "A pagar" else ("0.00", "2.50"))
            if scenario == "Sin acuse":
                assert summary["presentacion"] == "No acreditada" and not summary["borradores_ficticios"]
                if regime == "ARBA local":
                    assert summary["lote"].startswith("Aceptación conciliada")
            else:
                assert summary["presentacion"].startswith("Acuse conciliado")
                assert summary["estado_aviso"] == summary["reapertura"] == "Borrador verificado · no enviado"
                assert summary["borradores_ficticios"] == 1
                assert len(summary["adjuntos"]) == (3 if scenario=="A pagar" else 2)
                assert any(("99001234" if scenario=="A pagar" else "Saldo a favor") in m.value
                           for m in app.markdown)
    app.selectbox[0].select("AGIP e-SICOL").run()
    for scenario, expected in (("Ticket sin secuencia", "matched_receipt_sequence_pending"),
                               ("Transacción distinta", "needs_review"), ("Sin ticket", "manual_layout_review")):
        app.selectbox[1].select(scenario).run()
        assert not app.exception and not app.warning
        data = app.json[0].value
        summary = json.loads(data) if isinstance(data, str) else data
        assert summary["control_ticket"] == expected
        assert summary["presentacion"] == "No acreditada" and not summary["borradores_ficticios"]


@pytest.fixture
def cm03_group():
    demo = demo_config()
    row = plan(demo["client_id"], demo["profile_id"], [demo["card_ids"][1]],
               demo["clients"], demo["profiles"], demo["cards"], _fixture=True)[0][0]
    cuit = demo["profiles"][0]["cuit"]
    entries, deductions, receipt = demo_cm03_group(cuit, row["key"].period, "A pagar")
    def check(entries=entries, deductions=deductions, receipt=receipt):
        return prepare_cm03_group(row, cuit, ("901", "902"), entries, deductions,
                                  row["due"] - timedelta(days=1), receipt=receipt)
    return check, entries, deductions, receipt


@pytest.mark.parametrize("change,match", [
    ("missing", "Jurisdicción"), ("duplicate", "Jurisdicción"), ("coef", "Coeficientes"),
    ("base", "Bases atribuidas"), ("sales", "facturación común"), ("rounding", "suma de bases"), ("scope", "acuse"),
    ("sum", "saldo agregado"), ("sequence", "secuencia"), ("manifest", "acuse"),
])
def test_cm03_rejects_inconsistent_group(cm03_group, change, match):
    check, (first, second), _, receipt = cm03_group
    kwargs = {}
    if change == "missing":
        kwargs["entries"] = (first,)
    elif change == "duplicate":
        kwargs["entries"] = (first, first)
    elif change == "rounding":
        def rounded(entry):
            inputs = dict(entry.inputs, coeficiente="0.5000", ingresos_gravados="2800.01",
                          actividades=[dict(entry.inputs["actividades"][0], base="1400.01")])
            expected = dict(entry.expected, coeficiente="0.5000", ingresos_gravados_control="2800.01")
            _, manifest, _ = review("cm03", inputs, expected)
            return replace(entry, inputs=inputs, expected=expected,
                           destination=dict(entry.destination, sha256=manifest["sha256"]))
        kwargs["entries"] = (rounded(first), rounded(second))
    elif change in ("coef", "base", "sales"):
        base = {"coef": "1680.00", "base": "1690.00", "sales": "1800.00"}[change]
        inputs = dict(second.inputs, actividades=[dict(second.inputs["actividades"][0], base=base)])
        expected = dict(second.expected)
        if change == "coef":
            inputs["coeficiente"] = expected["coeficiente"] = "0.6000"
        if change == "sales":
            inputs["ingresos_gravados"] = expected["ingresos_gravados_control"] = "2880.00"
        destination = second.destination
        if change != "base":
            _, manifest, _ = review("cm03", inputs, expected)
            destination = dict(destination, sha256=manifest["sha256"])
        kwargs["entries"] = (first, replace(second, inputs=inputs, expected=expected, destination=destination))
    elif change == "scope":
        kwargs["receipt"] = replace(receipt, period="2026-10")
    elif change == "sum":
        kwargs["receipt"] = replace(receipt, balance="21.00")
    elif change == "sequence":
        kwargs["receipt"] = replace(receipt, sequence=1)
    elif change == "manifest":
        kwargs["receipt"] = replace(receipt, settlements=receipt.settlements[::-1])
    with pytest.raises(ValueError, match=match):
        check(**kwargs)


@pytest.mark.parametrize("deduction,expected_balance,expected_credit", [("50.00", "22.50", "0.00"),
                                                                       ("53.50", "20.00", "1.00")])
def test_cm03_does_not_consolidate_payments_or_net_credit(cm03_group, deduction, expected_balance, expected_credit):
    check, _, deductions, receipt = cm03_group
    jur, digest, *_ = receipt.settlements[1]
    other_balance, other_credit = ("2.50", "0.00") if deduction == "50.00" else ("0.00", "1.00")
    receipt = replace(receipt, settlements=(receipt.settlements[0], (jur, digest, deduction, other_balance, other_credit)),
                      balance=expected_balance, credit=expected_credit)
    report, record = check(deductions=dict(deductions, **{"902": deduction}), receipt=receipt)
    assert record is None and "no se compensan" in report["bloqueo_aviso"]
    assert (report["saldo"], report["favor"]) == (expected_balance, expected_credit)
