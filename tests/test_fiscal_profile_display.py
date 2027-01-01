import ast
from pathlib import Path

import pandas as pd
import pytest
from am_hub_fiscal_profile_display import iva_options, iva_label

APP = Path(__file__).resolve().parents[1] / "app.py"


@pytest.mark.parametrize("raw,label", [
    ("Responsable inscripto","Responsable inscripto"),
    ("  RESPONSÁBLE  INSCRIPTO ","Responsable inscripto"),
    ("responsable inscripto","Responsable inscripto"),
    ("Monotríbuto","Monotributo"),("   EXENTO  ","Exento"),
    ("NO RESPONSABLE","No responsable"),("", ""),("   ",""),
    (None,""),("Estado legado desconocido","Estado legado desconocido"),
])
def test_display_without_inference_or_overwrite(raw,label):
    choices,index = iva_options(raw)
    selected = choices[index]
    assert iva_label(selected)==label
    if isinstance(raw,str):
        assert selected==raw
    assert len(choices)==len(set(choices))
    if raw and isinstance(raw,str) and raw.strip():
        assert iva_label(selected)


def test_streamlit_combobox_renders_known_variant_and_preserves_raw():
    from streamlit.testing.v1 import AppTest
    at=AppTest.from_string("""import streamlit as st
from am_hub_fiscal_profile_display import iva_options,iva_label
choices,index=iva_options('  RESPONSÁBLE INSCRIPTO ')
value=st.selectbox('Condición IVA',choices,index=index,format_func=iva_label)
st.write(value)
""").run()
    assert not at.exception
    assert at.selectbox[0].value=="  RESPONSÁBLE INSCRIPTO "
    assert "Responsable inscripto" in at.selectbox[0].options


def _fn(name,namespace):
    tree=ast.parse(APP.read_text())
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
    node.decorator_list=[]
    module=ast.Module(body=[node],type_ignores=[])
    exec(compile(module,str(APP),"exec"),namespace)
    return namespace[name]


def test_current_master_read_bypasses_cached_blank_without_other_changes():
    cols=["cliente","condicion_iva","iibb_regimen","observaciones"]
    old={"cliente":"Fixture","condicion_iva":"","iibb_regimen":"","observaciones":"unchanged"}
    new=dict(old,condicion_iva="Responsable inscripto")
    calls=[]
    def current(table,columns,client):
        calls.append((table,columns,client))
        return pd.DataFrame([new])
    ns=dict(usar_postgres=lambda:True,asegurar_tablas_fiscales=lambda:None,
            FISCAL_CLIENTES_PATH="fixture",FISCAL_CLIENTE_COLUMNAS=cols,
            _cargar_tabla_fiscal=lambda *a:pd.DataFrame([old]),
            leer_postgres_cliente_actual=current)
    fn=_fn("cargar_perfil_fiscal",ns)
    assert fn("Fixture")==old
    assert fn("Fixture",fresh=True)==new
    assert calls==[("fiscal_clientes",tuple(cols),"Fixture")]
    def unavailable(*args):raise RuntimeError("fixture unavailable")
    ns["leer_postgres_cliente_actual"]=unavailable
    with pytest.raises(RuntimeError):fn("Fixture",fresh=True)


def test_cached_wrapper_retains_scoped_query_only():
    calls=[]
    ns=dict(pd=pd,leer_postgres_cliente_actual=lambda table,cols,name:calls.append((table,cols,name)) or pd.DataFrame())
    f=_fn("leer_postgres_cliente_cacheada",ns)
    f("fiscal_clientes",("condicion_iva",),"Fixture")
    assert calls==[("fiscal_clientes",("condicion_iva",),"Fixture")]


def test_master_hook_is_fresh_and_invalidation_is_only_after_save():
    tree=ast.parse(APP.read_text())
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="render_ficha_maestra_cliente")
    calls=[n for n in ast.walk(fn) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name)]
    reads=[n for n in calls if n.func.id=="cargar_perfil_fiscal"]
    assert len(reads)==1 and any(k.arg=="fresh" and isinstance(k.value,ast.Constant) and k.value.value is True for k in reads[0].keywords)
    hook=[n for n in calls if n.func.id=="render_profile_fact"]
    assert len(hook)==1 and any(k.arg=="on_saved" and isinstance(k.value,ast.Name) and k.value.id=="_limpiar_cache_postgres" for k in hook[0].keywords)
