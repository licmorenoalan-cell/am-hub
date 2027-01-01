from copy import deepcopy
from datetime import date, datetime, timedelta
import os

import pytest
from sqlalchemy import create_engine, text
from am_hub_fiscal_stage_key import ART
from am_hub_fiscal_profile_fact import Evidence, FactHold, VALUE, preview, apply
from test_fiscal_acquisition_queue import snapshot, iva

NOW=datetime(2027,1,1,12,tzinfo=ART)
STATE={"role":"admin_general","auth":True,"logged_in":True,"username":"fixture-operator"}
C="Cliente ficticio A"
OWNER=snapshot(iva())["profiles"][0]["cuit"]

def evidence(**kw):
    return Evidence(**dict(dict(owner=OWNER,valid_from=NOW.date(),valid_to=NOW.date()+timedelta(days=30),
                               observed=NOW.date(),reference="Consulta oficial de prueba",attested=True),**kw))

def args(**kw):
    return dict(dict(state=dict(STATE),active_admin=lambda _:True,allowed={C},client=C,evidence=evidence(),now=NOW),**kw)

@pytest.fixture
def db():
    port=os.getenv("AMHUB_TEST_PROFILE_FACT_PG_PORT")
    if not port: pytest.skip("requires dedicated local synthetic PG")
    assert port.isdecimal() and 1024<=int(port)<=65535
    e=create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/profile_fact_fixture",hide_parameters=True)
    with e.begin() as c:
        assert c.execute(text("select current_database()='profile_fact_fixture'")).scalar_one()
        c.execute(text("CREATE TABLE public.clientes(cliente text,estado text)"))
        c.execute(text("CREATE TABLE public.fiscal_clientes(id text,cliente text,cuit text,condicion_iva text,iibb_regimen text,observaciones text,fecha_actualizacion text,actualizado_por text)"))
        c.execute(text("CREATE TABLE public.tareas(id text,cliente text,tarea text,estado text)"))
        c.execute(text("INSERT INTO clientes VALUES(:c,'Activo')"),{"c":C})
        c.execute(text("INSERT INTO fiscal_clientes VALUES('fixture-profile',:c,:owner,NULL,NULL,'guardar',NULL,NULL)"),{"c":C,"owner":OWNER})
        c.execute(text("INSERT INTO tareas VALUES('a',:c,'IVA antigua','Pendiente'),('b',:c,'IVA antigua','Pendiente')"),{"c":C})
    yield e
    with e.begin() as c:
        c.execute(text("DROP TABLE public.tareas,public.fiscal_clientes,public.clientes"))
    e.dispose()

def data(db):
    with db.connect() as c:
        return list(c.execute(text("select * from fiscal_clientes order by id")).mappings()),list(c.execute(text("select * from tareas order by id")).mappings())

def test_one_field_exact(db):
    old,tasks=data(db); reviewed=preview(db,**args())
    assert apply(db,**args(),reviewed=reviewed,confirmed=True)
    new,after=data(db)
    assert [dict(x) for x in new]==[dict(old[0],condicion_iva=VALUE)]
    assert after==tasks
    with pytest.raises(FactHold): apply(db,**args(),reviewed=reviewed,confirmed=True)

@pytest.mark.parametrize("sql",[
    "update fiscal_clientes set observaciones='concurrent'",
    "insert into clientes values('cliente ficticio a','Activo')",
    "insert into fiscal_clientes select 'other','Other',cuit,NULL,NULL,NULL,NULL,NULL from fiscal_clientes",
    "insert into fiscal_clientes select id,cliente,cuit,NULL,NULL,NULL,NULL,NULL from fiscal_clientes",
    "update clientes set estado='Inactivo'",
])
def test_concurrent_and_ambiguous_hold(db,sql):
    reviewed=preview(db,**args())
    with db.begin() as c:c.execute(text(sql))
    before=data(db)
    with pytest.raises(FactHold):apply(db,**args(),reviewed=reviewed,confirmed=True)
    assert data(db)==before

@pytest.mark.parametrize("kw",[
    {"state":dict(STATE,role="equipo")},{"state":dict(STATE,auth=1)},{"state":dict(STATE,logged_in=False)},
    {"active_admin":lambda _:False},{"allowed":set()},
    {"evidence":evidence(reference="")},{"evidence":evidence(attested=False)},
    {"evidence":evidence(valid_to=NOW.date()-timedelta(days=1))},
    {"evidence":evidence(observed=NOW.date()-timedelta(days=1))},
])
def test_invalid_preflight_never_uses_database(kw):
    with pytest.raises(FactHold):preview(object(),**args(**kw))

def test_evidence_change_or_denied_confirmation(db):
    reviewed=preview(db,**args())
    for kw in ({"evidence":evidence(reference="Otra referencia vigente")},{"active_admin":lambda _:False}):
        with pytest.raises(FactHold):apply(db,**args(**kw),reviewed=reviewed,confirmed=True)
    with pytest.raises(FactHold):apply(db,**args(),reviewed=reviewed,confirmed=False)
    assert data(db)[0][0]["condicion_iva"] is None

def test_existing_duplicate_cards_still_hold():
    from am_hub_fiscal_acquisition_queue import build_acquisition_plan
    s=snapshot(iva());s["profiles"][0]["condicion_iva"]=VALUE
    s["tasks"].append(dict(s["tasks"][0],id="duplicate"))
    result=build_acquisition_plan(s,role="admin_general",allowed={s["clients"][0]["cliente"]},now=NOW)
    assert not any(p["display"]["Estado plan"]=="Requiere adquisición supervisada" for p in result["plans"])

def test_streamlit_nonadmin_ui_no_source_inputs():
    from streamlit.testing.v1 import AppTest
    at=AppTest.from_string("""import streamlit as st
from am_hub_fiscal_profile_fact_ui import render
st.session_state.update(role='equipo',auth=True,logged_in=True,username='fixture')
render(st,object(),client='fake',allowed={'fake'},active_admin=lambda _:True)
""").run()
    assert not at.exception and not at.text_input and not at.button

def test_streamlit_admin_preview_invalid_evidence_no_db():
    from streamlit.testing.v1 import AppTest
    at=AppTest.from_string("""import streamlit as st
from am_hub_fiscal_profile_fact_ui import render
st.session_state.update(role='admin_general',auth=True,logged_in=True,username='fixture')
render(st,object(),client='fake',allowed={'fake'},active_admin=lambda _:True)
""").run()
    assert not at.exception and len(at.button)==1
    at.button[0].click().run()
    assert not at.exception and any("No se pudo preparar" in w.value for w in at.warning)


def test_two_concurrent_attempts_only_one_write(db):
    from concurrent.futures import ThreadPoolExecutor
    reviewed=preview(db,**args())
    def go():
        try:return apply(db,**args(),reviewed=reviewed,confirmed=True)
        except FactHold:return False
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _:go(),range(2)))==[False,True]
    assert data(db)[0][0]["condicion_iva"]==VALUE


def test_exact_owner_mismatch(db):
    with pytest.raises(FactHold):preview(db,**args(evidence=evidence(owner="20-00000000-0")))
    assert data(db)[0][0]["condicion_iva"] is None


def test_actual_streamlit_operator_review_and_apply(db,monkeypatch):
    from streamlit.testing.v1 import AppTest
    import am_hub_fiscal_profile_fact_ui as ui
    class Clock:
        @staticmethod
        def now(_):return NOW
    monkeypatch.setattr(ui,"datetime",Clock)
    port=os.environ["AMHUB_TEST_PROFILE_FACT_PG_PORT"]
    at=AppTest.from_string(f"""import streamlit as st
from sqlalchemy import create_engine
from am_hub_fiscal_profile_fact_ui import render
st.session_state.update(role='admin_general',auth=True,logged_in=True,username='fixture-operator')
render(st,create_engine('postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/profile_fact_fixture',hide_parameters=True),client={C!r},allowed={{{C!r}}},active_admin=lambda _:True)
""").run()
    assert not at.exception
    at.text_input[0].set_value(OWNER);at.text_input[1].set_value("Consulta oficial de prueba")
    at.checkbox[0].set_value(True);at.button[0].click().run()
    assert not at.exception and len(at.button)==2 and at.button[1].disabled
    at.checkbox[1].set_value(True);at.button[1].click().run()
    assert not at.exception and any("Condición IVA completada" in x.value for x in at.success)
    assert data(db)[0][0]["condicion_iva"]==VALUE


def test_other_field_trigger_rolls_back_everything(db):
    reviewed=preview(db,**args())
    with db.begin() as c:
        c.execute(text("CREATE FUNCTION fixture_implicit_edit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN NEW.observaciones='changed'; RETURN NEW; END $$"))
        c.execute(text("CREATE TRIGGER fixture_implicit_edit BEFORE UPDATE ON fiscal_clientes FOR EACH ROW EXECUTE FUNCTION fixture_implicit_edit()"))
    before=data(db)
    try:
        with pytest.raises(FactHold):apply(db,**args(),reviewed=reviewed,confirmed=True)
        assert data(db)==before
    finally:
        with db.begin() as c:
            c.execute(text("DROP TRIGGER fixture_implicit_edit ON fiscal_clientes"))
            c.execute(text("DROP FUNCTION fixture_implicit_edit()"))


def test_rls_filtered_scope_never_counts_as_complete(db):
    # Fresh synthetic role with exact ordinary table grants, no bypass.
    with db.begin() as c:
        c.execute(text("CREATE ROLE profile_fact_fixture_reader LOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS"))
        c.execute(text("GRANT SELECT ON clientes,fiscal_clientes TO profile_fact_fixture_reader"))
        c.execute(text("ALTER TABLE fiscal_clientes ENABLE ROW LEVEL SECURITY"))
        c.execute(text("CREATE POLICY profile_fact_empty ON fiscal_clientes FOR SELECT TO profile_fact_fixture_reader USING (false)"))
    port=os.environ["AMHUB_TEST_PROFILE_FACT_PG_PORT"]
    reader=create_engine(f"postgresql+psycopg://profile_fact_fixture_reader@127.0.0.1:{port}/profile_fact_fixture",hide_parameters=True)
    try:
        with pytest.raises(FactHold):preview(reader,**args())
        assert data(db)[0][0]["condicion_iva"] is None
    finally:
        reader.dispose()
        with db.begin() as c:
            c.execute(text("DROP POLICY profile_fact_empty ON fiscal_clientes"))
            c.execute(text("ALTER TABLE fiscal_clientes DISABLE ROW LEVEL SECURITY"))
            c.execute(text("REVOKE SELECT ON clientes,fiscal_clientes FROM profile_fact_fixture_reader"))
            c.execute(text("DROP ROLE profile_fact_fixture_reader"))


def _mock_ui(monkeypatch, *, fail=False):
    from streamlit.testing.v1 import AppTest
    import am_hub_fiscal_profile_fact_ui as ui
    from am_hub_fiscal_profile_fact import Preview, _evidence
    class Clock:
        @staticmethod
        def now(_):return NOW
    monkeypatch.setattr(ui,"datetime",Clock)
    def reviewed(engine,**kw):
        return Preview("fixture-fingerprint",kw["state"]["username"],kw["client"],_evidence(kw["evidence"],kw["now"])[1])
    def applied(engine,**kw):
        if fail:raise FactHold("fixture stale")
        return True
    monkeypatch.setattr(ui,"preview",reviewed);monkeypatch.setattr(ui,"apply",applied)
    return AppTest.from_string("""import streamlit as st
from am_hub_fiscal_profile_fact_ui import render
st.session_state.setdefault('role','admin_general')
st.session_state.setdefault('auth',True)
st.session_state.setdefault('logged_in',True)
st.session_state.setdefault('username','fixture-operator')
st.session_state.setdefault('selected','One')
def invalidation():
    st.session_state['cache_refreshes']=st.session_state.get('cache_refreshes',0)+1
render(st,object(),client=st.session_state['selected'],allowed={'One','Two'},active_admin=lambda _:True,on_saved=invalidation)
""").run()


def _fill_review(at):
    at.text_input[0].set_value(OWNER);at.text_input[1].set_value("Consulta oficial de prueba")
    at.checkbox[0].set_value(True);at.button[0].click().run()
    assert not at.exception and len(at.button)==2
    at.checkbox[1].set_value(True).run()
    assert not at.button[1].disabled


@pytest.mark.parametrize("key,value",[("selected","Two"),("username","another-fixture"),("role","equipo")])
def test_switch_context_clears_previous_attestation(monkeypatch,key,value):
    at=_mock_ui(monkeypatch);_fill_review(at)
    at.session_state[key]=value;at.run()
    assert not at.exception
    if key=="role":
        assert not at.button and not at.text_input
    else:
        assert [v.value for v in at.text_input]==["",""]
        assert [v.value for v in at.checkbox]==[False]
        assert len(at.button)==1
    assert "_fiscal_profile_fact_review" not in at.session_state


@pytest.mark.parametrize("fail",[False,True])
def test_apply_clears_sensitive_inputs_and_confirmation(monkeypatch,fail):
    at=_mock_ui(monkeypatch,fail=fail);_fill_review(at)
    at.button[1].click().run()
    assert not at.exception
    assert [v.value for v in at.text_input]==["",""]
    assert [v.value for v in at.checkbox]==[False]
    assert len(at.button)==1 and "_fiscal_profile_fact_review" not in at.session_state
    assert bool(at.warning) if fail else bool(at.success)
    assert (at.session_state["cache_refreshes"] if "cache_refreshes" in at.session_state else 0)==(0 if fail else 1)


def test_new_preview_resets_confirmation_and_edited_evidence_invalidates(monkeypatch):
    at=_mock_ui(monkeypatch);_fill_review(at)
    at.button[0].click().run()
    assert not at.exception and at.button[1].disabled and not at.checkbox[1].value
    at.checkbox[1].set_value(True).run()
    at.text_input[1].set_value("Consulta modificada después de revisar").run()
    assert not at.exception and len(at.button)==1 and "_fiscal_profile_fact_review" not in at.session_state


def test_process_cache_reproduces_stale_profile_and_direct_read_is_current(db):
    import streamlit as st
    from test_fiscal_profile_display import _fn
    import pandas as pd
    cols=("cliente","condicion_iva","iibb_regimen","observaciones")
    ns=dict(pd=pd,get_postgres_engine=lambda:db,sql_text=text,
            normalizar_df_para_columnas=lambda frame,columns:frame[list(columns)].fillna(""))
    actual=_fn("leer_postgres_cliente_actual",ns)
    # Real Streamlit process-level cache, same exact scoped SQL reader.
    cached=st.cache_data(ttl=600,show_spinner=False)(actual)
    try:
        assert cached("fiscal_clientes",cols,C).iloc[0]["condicion_iva"]==""
        reviewed=preview(db,**args())
        assert apply(db,**args(),reviewed=reviewed,confirmed=True)
        assert cached("fiscal_clientes",cols,C).iloc[0]["condicion_iva"]==""
        assert actual("fiscal_clientes",cols,C).iloc[0]["condicion_iva"]==VALUE
        cached.clear()
        assert cached("fiscal_clientes",cols,C).iloc[0]["condicion_iva"]==VALUE
    finally:
        cached.clear()
