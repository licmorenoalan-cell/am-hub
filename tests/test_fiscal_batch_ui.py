import ast
from pathlib import Path

from streamlit.testing.v1 import AppTest

from am_hub_fiscal_batch_ui import STATE


def test_liquidaciones_manual_off_and_admin_batch_review(monkeypatch):
    # Exercise the real Liquidaciones dispatcher without importing the
    # top-level app, login or production storage. Stub only I/O dependencies.
    source = Path(__file__).resolve().parents[1] / "app.py"
    node = next(n for n in ast.parse(source.read_text()).body
                if isinstance(n, ast.FunctionDef) and n.name == "render_liquidaciones_fiscales")
    entry = ast.unparse(node)
    import am_hub_payment_notice

    def manual_stub(cliente, perfil, tarjetas):
        import streamlit as st
        st.text("Manual: " + cliente)

    monkeypatch.setattr(am_hub_payment_notice, "render_payment_notice", manual_stub)
    script = """
import streamlit as st
import pandas as pd
st.session_state.setdefault("role", "admin_general")
header = lambda *a: None
FISCAL_CLIENTES_PATH = FISCAL_CLIENTE_COLUMNAS = None
_cargar_tabla_fiscal = lambda *a: pd.DataFrame()
cargar_tareas_internas = lambda *a: pd.DataFrame()
""" + entry + '\nrender_liquidaciones_fiscales(cliente_fijo="DEMO-CUENTA")'
    monkeypatch.setenv("AMHUB_FISCAL_STATUS_LEDGER", "0")
    monkeypatch.setenv("AMHUB_FISCAL_STATUS_PUBLISH", "0")
    monkeypatch.delenv("AMHUB_FISCAL_BATCH_PREVIEW", raising=False)
    app = AppTest.from_string(script).run()
    assert app.text[0].value == "Manual: DEMO-CUENTA"
    assert "Estado de automatización fiscal" not in app.radio[0].options
    app.radio[0].set_value("Piloto fiscal · simulación").run()
    assert not any("Revisar lote" in x.label for x in app.checkbox)

    monkeypatch.setenv("AMHUB_FISCAL_BATCH_PREVIEW", "1")
    app.run()
    next(x for x in app.checkbox if "Revisar lote" in x.label).check().run()
    assert not app.exception
    rows = app.dataframe[0].value
    assert set(rows["Tarjeta"]) == {"DEMO-TARJETA-1", "DEMO-TARJETA-2", "DEMO-TARJETA-3"}
    assert "Sin saldo" in rows["Resultado"].values
    assert any("fixture@example.com" in c.value for c in app.caption)
    assert any(m.value.count("https://calendar.google.com/calendar/render?") == 2 for m in app.markdown)
    app.button[0].click().run()
    initial = app.session_state[STATE]["revision"]
    app.selectbox[0].select("Acuse IVA corregido").run()
    assert any("perdió validez" in w.value for w in app.warning)
    assert app.button[0].label == "Congelar revisión de prueba"
    app.button[0].click().run()
    assert app.session_state[STATE]["revision"] != initial
    app.button[-1].click().run()
    assert any("no se creó otro" in i.value for i in app.info)
    app.selectbox[0].select("Falta el acuse CM03").run()
    assert not app.button and any("Lote bloqueado" in w.value for w in app.warning)
    assert "ACUSE" in app.dataframe[0].value["Faltantes"].values
    app.multiselect[0].unselect("DEMO-TARJETA-2").run()
    app.button[0].click().run()
    next(x for x in app.checkbox if "pérdida de respuesta" in x.label).check().run()
    app.button[-1].click().run()
    assert any("quedó bloqueado" in i.value for i in app.info)
    app.session_state["role"] = "contador"
    app.radio[0].set_value("Aviso DDJJ / VEP").run()
    assert app.text[0].value == "Manual: DEMO-CUENTA"
    assert "Piloto fiscal · simulación" not in app.radio[0].options
    assert not app.exception
