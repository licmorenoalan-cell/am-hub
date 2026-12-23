import json

from streamlit.testing.v1 import AppTest


def test_iibb_chain_from_pilot_through_import_receipt_and_draft(monkeypatch):
    monkeypatch.setenv("AMHUB_FISCAL_IIBB_CHAIN_PREVIEW","1")
    app = AppTest.from_string("""
import streamlit as st
from am_hub_fiscal_pilot_ui import render
st.session_state.role = "admin_general"
render(st)
""").run()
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
