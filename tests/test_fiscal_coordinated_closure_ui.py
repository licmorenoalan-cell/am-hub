import ast
from pathlib import Path

from streamlit.testing.v1 import AppTest

from am_hub_fiscal_coordinated_closure import OPTIONS
from am_hub_fiscal_coordinated_closure_ui import STATE


def test_same_liquidaciones_pilot_keeps_ordinary_batch_and_coordinated_mode_off_by_default(monkeypatch):
    import am_hub_payment_notice

    node = next(n for n in ast.parse((Path(__file__).resolve().parents[1]/"app.py").read_text()).body
                if isinstance(n, ast.FunctionDef) and n.name=="render_liquidaciones_fiscales")
    entry=ast.unparse(node)
    def manual_stub(cliente,perfil,tarjetas):
        import streamlit as st
        st.text("Manual: "+cliente)
    monkeypatch.setattr(am_hub_payment_notice,"render_payment_notice",manual_stub)
    monkeypatch.setenv("AMHUB_FISCAL_STATUS_LEDGER","0")
    monkeypatch.setenv("AMHUB_FISCAL_STATUS_PUBLISH","0")
    monkeypatch.setenv("AMHUB_FISCAL_BATCH_PREVIEW","1")
    monkeypatch.delenv("AMHUB_FISCAL_COORDINATED_CLOSURE_PREVIEW",raising=False)
    script="""
import streamlit as st
import pandas as pd
st.session_state.setdefault("role","admin_general")
header=lambda *a:None
FISCAL_CLIENTES_PATH=FISCAL_CLIENTE_COLUMNAS=None
_cargar_tabla_fiscal=lambda *a:pd.DataFrame()
cargar_tareas_internas=lambda *a:pd.DataFrame()
"""+entry+'\nrender_liquidaciones_fiscales(cliente_fijo="DEMO-CUENTA")'
    app=AppTest.from_string(script).run()
    assert app.text[0].value=="Manual: DEMO-CUENTA"
    app.radio[0].set_value("Piloto fiscal · simulación").run()
    next(c for c in app.checkbox if "Revisar lote" in c.label).check().run()
    assert not any("cierre coordinado" in c.label for c in app.checkbox)
    assert len(app.dataframe[0].value)==3  # existing single-client fixture
    monkeypatch.setenv("AMHUB_FISCAL_COORDINATED_CLOSURE_PREVIEW","1")
    app.run()
    next(c for c in app.checkbox if "cierre coordinado" in c.label).check().run()
    assert not app.exception
    table=app.dataframe[0].value
    assert len(table)==6 and table["Cliente ficticio"].nunique()==4
    assert set(table["Impuesto"])=={"IVA","IIBB","MONOTRIBUTO","AUTONOMOS"}
    assert any("EXCLUSIVAMENTE FICTICIO" in w.value for w in app.warning)
    assert not app.button  # no implicit client selection or draft
    app.multiselect[0].set_value(["DEMO-ARBA","DEMO-CM"]).run()
    next(b for b in app.button if "Congelar revisión coordinada" in b.label).click().run()
    original=app.session_state[STATE]["revision"]
    next(b for b in app.button if "guardado y relectura" in b.label).click().run()
    assert any("2 borradores ficticios separados" in i.value for i in app.info)
    assert len(app.session_state[STATE]["result"])==2
    app.selectbox[0].select(OPTIONS[1]).run()
    assert "DEMO-CM" not in app.multiselect[0].options
    assert (STATE not in app.session_state or app.session_state[STATE]["revision"]!=original)
    assert "acuse" in " ".join(app.dataframe[0].value["Revisión"]).casefold()
    assert not any("guardado y relectura" in b.label for b in app.button)
    app.multiselect[0].set_value(["DEMO-MONO","DEMO-AUTO"]).run()
    next(b for b in app.button if "Congelar revisión coordinada" in b.label).click().run()
    next(c for c in app.checkbox if "respuesta incierta" in c.label).check().run()
    next(b for b in app.button if "guardado y relectura" in b.label).click().run()
    records=app.session_state[STATE]["result"]
    assert len(records)==2 and sum(r["Reapertura"].startswith("Revisión humana") for r in records)==1
    assert sum(r["Reapertura"].startswith("Borrador") for r in records)==1
    monkeypatch.setenv("AMHUB_FISCAL_COORDINATED_CLOSURE_PREVIEW","0")
    app.run()
    assert STATE not in app.session_state and not any("cierre coordinado" in c.label for c in app.checkbox)
    app.session_state["role"]="contador"
    app.radio[0].set_value("Aviso DDJJ / VEP").run()
    assert app.text[0].value=="Manual: DEMO-CUENTA"
    assert "Piloto fiscal · simulación" not in app.radio[0].options
    assert not app.exception
