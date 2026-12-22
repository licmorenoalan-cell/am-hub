import json

from am_hub_fiscal_document_readiness import document_readiness
from am_hub_fiscal_filing_acceptance import FORMS
from am_hub_tax_calendar import load_calendar


def test_regime_examples_do_not_claim_presentations_payment_or_delivery():
    result = document_readiness(scenario="A pagar")
    assert len(result["rutas"]) == 7
    assert result["modo"] == "SOLO_FIXTURES"
    assert not any(result[k] for k in ("presentaciones_reales", "veps_reales", "pagos_reales", "envios"))
    assert sorted(ex["extension"] for row in result["rutas"] for ex in row["ejemplos_generados_offline"]) == [
        "csv", "csv", "xml", "zip", "zip"]
    for row in result["rutas"]:
        filing = (row["impuesto"], row["jurisdiccion"]) in FORMS
        assert row["presentacion_real"] == ("No comprobada" if filing else "No aplica a esta cuota/anticipo")
        assert row["pago_real"] == "No comprobado"
        assert row["operacion_definitiva"] == "Bloqueada: sandbox"
        assert row["borrador_simulado"] == "Verificado en buzón ficticio"
        assert set(row["adjuntos_simulados"]) == ({"ddjj", "acuse", "vep"} if filing else {"constancia", "vep"})
        assert row["fuente_fecha"].startswith("https://")


def test_missing_or_ambiguous_legal_date_blocks_that_regime_only():
    catalog = load_calendar()
    iva = next(row for row in catalog if row["impuesto"] == "IVA" and row["periodo"] == "2026-11"
               and 9 in row["terminaciones"])
    for broken in ([row for row in catalog if row is not iva], [*catalog, dict(iva)]):
        result = document_readiness(calendar=broken, scenario="A pagar")
        selected = next(row for row in result["rutas"] if row["impuesto"] == "IVA")
        assert selected["vencimiento_oficial"] is None
        assert selected["bloqueo_fecha"].startswith("Calendario oficial")
        assert selected["borrador_simulado"] == "No creado"
        assert selected["evidencia_simulada"] == "No ejecutada"
        assert sum(row["borrador_simulado"] != "No creado" for row in result["rutas"]) == 6


def test_admin_entrypoint_labels_readiness_and_no_real_mutations(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("AMHUB_FISCAL_ROUTE_READINESS_PREVIEW", "1")

    app = AppTest.from_string("""
import streamlit as st
from am_hub_fiscal_pilot_ui import render
st.session_state.role = "admin_general"
render(st)
""").run()
    next(x for x in app.checkbox if x.label == "Comparar cobertura fiscal por obligación").check().run()
    assert not app.exception
    app.selectbox[0].select("Falta evidencia").run()
    assert json.loads(app.json[0].value)["borrador_simulado"] == "No creado"
    app.selectbox[0].select("A pagar").run()
    result = json.loads(app.json[0].value)
    assert result["borrador_simulado"] == "Verificado en buzón ficticio"
    assert result["presentacion_real"] == "No comprobada"
    assert result["pago_real"] == "No comprobado"
