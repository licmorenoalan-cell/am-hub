from dataclasses import replace
from datetime import date
from decimal import Decimal
import os

import pytest
from sqlalchemy import create_engine,text
from am_hub_fee_planner import Terms,InvoiceCheck,preview_batch,Hold
from am_hub_fee_ipc import OfficialIPC,fetch_report,_parse_report,IPCUnavailable

TODAY=date(2027,1,2)
C="Cliente ficticio"
CLIENT=dict(cliente=C,estado="Activo",fecha_inicio="2026-09-01")
TERM=Terms(C,"2026-09","2026-09","100000.00","ARS","IPC_TRIMESTRAL_COMPUESTO","2026-12",1,"CENTAVO",True,True,"Acuerdo ficticio revisado",True,"")
CHECK=InvoiceCheck(C,"2026-12","NO_EMITIDA",TODAY,"Consulta ficticia actual","")
# Synthetic official-release shape only, exact public percentages as educational examples.
IPC=tuple(OfficialIPC(p,Decimal(v),d,"https://www.indec.gob.ar/uploads/informesdeprensa/ipc_"+suffix+".pdf","a"*64)
          for p,v,d,suffix in [("2026-09","1.9",date(2026,10,13),"10_26AAAAAAAAAA"),
                              ("2026-10","2.2",date(2026,11,12),"11_26BBBBBBBBBB"),
                              ("2026-11","1.5",date(2026,12,15),"12_26CCCCCCCCCC")])

def run(**kw):
    return preview_batch(**dict(dict(role="admin_general",allowed={C},clients=[CLIENT],ledger=[],terms=[TERM],checks=[CHECK],
                                     ipc=IPC,period="2026-12",today=TODAY,inventory_complete=True),**kw))

def test_exact_service_period_quarter_compound_and_idempotence():
    a=run();b=run()
    assert a==b and len(a["keys"])==1 and a["execution"] is False
    row=a["rows"][0]
    assert row["Mes servicio"]=="2026-12" and row["Fecha emisión propuesta"]=="2027-01-02"
    assert row["Honorario previsto"]=="105703.93" and row["Estado"]=="Lista para revisión"
    assert row["IPC períodos"]=="2026-09, 2026-10, 2026-11"

@pytest.mark.parametrize("opts",[
    {"ipc":IPC[:2]},{"ipc":IPC+(IPC[0],)},{"ipc":(replace(IPC[0],source="https://example.invalid/x"),)+IPC[1:]},
    {"ipc":(replace(IPC[0],published=date(2027,2,1)),)+IPC[1:]},{"checks":[]},
    {"checks":[replace(CHECK,observed=date(2027,1,1))]},{"checks":[CHECK,CHECK]},
    {"terms":[]},{"terms":[TERM,TERM]},{"terms":[replace(TERM,verified=False)]},{"terms":[replace(TERM,active=False)]},{"terms":[replace(TERM,billing_to="2026-11")]},
    {"terms":[replace(TERM,first_adjustment="2027-01")]},{"terms":[replace(TERM,rounding="")]},
    {"terms":[replace(TERM,base_amount="100,00")]},{"terms":[replace(TERM,currency="USD")]},
    {"clients":[CLIENT,CLIENT]},{"clients":[CLIENT,dict(CLIENT,cliente=C.upper())]},
    {"clients":[dict(CLIENT,fecha_inicio="")]},{"clients":[dict(CLIENT,fecha_inicio="2026-12-15")],"terms":[replace(TERM,billing_from="2026-12",base_month="2026-12",adjustment="FIJO",first_adjustment="",lag_months=0,full_first_month=False)]},
    {"ledger":[dict(cliente=C,mes="2026-12",estado="Facturado",fecha_factura="2027-01-02")]},
    {"ledger":[dict(cliente=C,mes="2026-12",estado="Pendiente de facturar")]},
    {"ledger":[dict(cliente=C.upper(),mes="2026-11",estado="Pagado")]},
    {"ledger":[dict(cliente=C,mes="desconocido",estado="Pagado")]},
    {"period":"2027-01"},
])
def test_fail_closed(opts):
    p=run(**opts)
    assert not p["keys"] and p["rows"][0]["Estado"]=="HOLD" and p["execution"] is False

def test_emitted_and_credit_note_are_not_reissued():
    issued=run(checks=[replace(CHECK,status="EMITIDA",proof="Original ficticio 001")])
    assert issued["rows"][0]["Estado"].startswith("Ya emitida") and not issued["keys"]
    credit=run(checks=[replace(CHECK,status="NC",proof="NC ficticia 002")])
    assert credit["rows"][0]["Comprobante"].startswith("Nota de crédito") and not credit["keys"]
    missing=run(checks=[replace(CHECK,status="EMITIDA",proof="")])
    assert missing["rows"][0]["Estado"]=="HOLD"

def test_new_client_exact_approved_fixed_terms():
    c=dict(CLIENT,fecha_inicio="2026-12-15")
    t=replace(TERM,billing_from="2026-12",base_month="2026-12",adjustment="FIJO",first_adjustment="",lag_months=0,full_first_month=True)
    assert run(clients=[c],terms=[t],ipc=[])["rows"][0]["Honorario previsto"]=="100000.00"
    assert run(clients=[dict(c,fecha_inicio="2027-01-01")],terms=[t])["rows"][0]["Estado"]=="No corresponde"
    assert run(clients=[dict(c,estado="Baja")],terms=[t])["rows"][0]["Estado"]=="No corresponde"

def test_role_and_incomplete_inventory_denial():
    for opts in ({"role":"cliente"},{"role":"equipo"},{"inventory_complete":False}):
        with pytest.raises(PermissionError):run(**opts)

def test_exact_rounding_and_lag_no_projection():
    t=replace(TERM,rounding="PESO")
    assert run(terms=[t])["rows"][0]["Honorario previsto"]=="105704"
    assert run(terms=[replace(TERM,lag_months=2)])["rows"][0]["Estado"]=="HOLD"

def test_public_source_rejects_other_origins_before_network(monkeypatch):
    import am_hub_fee_ipc as m
    monkeypatch.setattr(m.urllib.request,"build_opener",lambda *a:pytest.fail("unexpected network"))
    for v in ("http://www.indec.gob.ar/uploads/informesdeprensa/ipc_12_26CCCCCCCCCC.pdf",
              "https://www.indec.gob.ar@evil.invalid/x","https://www.indec.gob.ar/uploads/informesdeprensa/ipc_12_26CCCCCCCCCC.pdf?x=1"):
        with pytest.raises(IPCUnavailable):fetch_report(v,TODAY)

def test_actual_public_report_fixtures():
    # Optional review-only local public documents, never customer material.
    from pathlib import Path
    d=os.getenv("AMHUB_TEST_PUBLIC_IPC_DIR","")
    if not d:pytest.skip("optional actual public original fixture")
    for filename,month,rate in (("ipc_11_269335F5BA6B.pdf","2026-10","2.2"),("ipc_12_26B18011914A.pdf","2026-11","1.5")):
        raw=(Path(d)/filename).read_bytes();url="https://www.indec.gob.ar/uploads/informesdeprensa/"+filename
        r=_parse_report(raw,url,TODAY)
        assert r.period==month and r.percent==Decimal(rate)
        with pytest.raises(IPCUnavailable):_parse_report(raw,url,date(2026,1,1))

def test_actual_streamlit_denies_role_and_keeps_preview_only():
    from streamlit.testing.v1 import AppTest
    code="""import streamlit as st
from am_hub_fee_preview_ui import render
st.session_state.update(role='cliente',auth=True,logged_in=True,username='fixture')
render(st,clients=[{'cliente':'Fixture','estado':'Activo','fecha_inicio':'2026-09-01'}],load_current=lambda: (_ for _ in ()).throw(Exception('must not read')),active_admin=lambda _:True)
"""
    a=AppTest.from_string(code).run()
    assert not a.exception and not a.button and not a.text_area

def test_actual_streamlit_admin_preview_with_no_contract_holds(monkeypatch):
    from streamlit.testing.v1 import AppTest
    import am_hub_fee_preview_ui as u
    class Clock:
        @staticmethod
        def now(_):
            from datetime import datetime
            return datetime(2027,1,2)
    monkeypatch.setattr(u,"datetime",Clock)
    code="""import streamlit as st
from am_hub_fee_preview_ui import render
st.session_state.update(role='admin_general',auth=True,logged_in=True,username='fixture')
rows=[{'cliente':'Fixture','estado':'Activo','fecha_inicio':'2026-09-01'}]
render(st,clients=rows,load_current=lambda:(rows,[]),active_admin=lambda _:True)
"""
    a=AppTest.from_string(code).run()
    assert not a.exception and len(a.button)==1
    a.button[0].click().run()
    assert not a.exception and any("No se emitió" in x.value for x in a.info)
    assert any("Estado" in x.value.columns and "HOLD" in x.value["Estado"].tolist() for x in a.dataframe)

def test_current_snapshot_no_partial_or_blob(db):
    from am_hub_fee_store import read_fee_inventory
    assert read_fee_inventory(db,role="admin_general")==([CLIENT],[{"cliente":C,"mes":"2026-12","estado":"Facturado"}])
    with pytest.raises(PermissionError):read_fee_inventory(db,role="cliente")
    with db.begin() as c:
        c.execute(text("DROP TABLE cuenta_corriente"))
    with pytest.raises(ValueError):read_fee_inventory(db,role="admin_general")

@pytest.fixture
def db():
    port=os.getenv("AMHUB_TEST_FEE_PG_PORT")
    if not port:pytest.skip("requires dedicated synthetic PG")
    assert port.isdecimal() and 1024<=int(port)<=65535
    e=create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fee_preview_fixture",hide_parameters=True)
    with e.begin() as c:
        assert c.execute(text("SELECT current_database()='fee_preview_fixture'")).scalar_one()
        c.execute(text("CREATE TABLE public.clientes(cliente text,estado text,fecha_inicio text,notes text)"))
        c.execute(text("CREATE TABLE public.cuenta_corriente(cliente text,mes text,estado text,comprobante_base64 text)"))
        c.execute(text("INSERT INTO clientes VALUES(:cliente,:estado,:fecha_inicio,'private fixture')"),CLIENT)
        c.execute(text("INSERT INTO cuenta_corriente VALUES(:c,'2026-12','Facturado','private fixture')"),{"c":C})
    yield e
    with e.begin() as c:c.execute(text("DROP TABLE IF EXISTS cuenta_corriente,clientes"))
    e.dispose()


def test_actual_admin_entrypoint_reuses_current_snapshot_and_no_writer():
    import ast
    from pathlib import Path
    tree=ast.parse((Path(__file__).parents[1]/"app.py").read_text())
    fn=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=="render_cuenta_corriente_admin")
    calls=[x for x in ast.walk(fn) if isinstance(x,ast.Call) and isinstance(x.func,ast.Name)]
    hook=[x for x in calls if x.func.id=="render_fee_preview"]
    assert len(hook)==1 and any(k.arg=="load_current" and isinstance(k.value,ast.Lambda) for k in hook[0].keywords)
    assert any(k.arg=="active_admin" and k.value.id=="_fiscal_operator_active_admin" for k in hook[0].keywords)


def test_actual_streamlit_admin_ready_and_period_switch_resets(monkeypatch):
    from streamlit.testing.v1 import AppTest
    import am_hub_fee_preview_ui as u
    class Clock:
        @staticmethod
        def now(_):
            from datetime import datetime
            return datetime(2027,1,2)
    monkeypatch.setattr(u,"datetime",Clock)
    code="""import streamlit as st
from am_hub_fee_preview_ui import render
st.session_state.update(role='admin_general',auth=True,logged_in=True,username='fixture')
rows=[{'cliente':'Fixture','estado':'Activo','fecha_inicio':'2026-09-01'}]
render(st,clients=rows,load_current=lambda:(rows,[]),active_admin=lambda _:True)
"""
    a=AppTest.from_string(code).run()
    a.session_state["fee_preview_terms"]={"edited_rows":{0:{"importe":"100000.00","moneda":"ARS","inicio_facturable":"2026-09","mes_base":"2026-09","ajuste":"FIJO","rezago":"0","redondeo":"CENTAVO","acuerdo_revisado":True,"abono_activo":True,"referencia":"Acuerdo ficticio revisado"}},"added_rows":[],"deleted_rows":[]}
    a.session_state["fee_preview_checks"]={"edited_rows":{0:{"consulta_actual":True,"estado":"NO_EMITIDA","referencia":"Consulta ficticia actual"}},"added_rows":[],"deleted_rows":[]}
    a.button[0].click().run()
    assert not a.exception
    assert any("Estado" in x.value.columns and "Lista para revisión" in x.value["Estado"].tolist() for x in a.dataframe)
    a.date_input[0].set_value(date(2026,11,1)).run()
    a.button[0].click().run()
    assert not a.exception
    assert any("Estado" in x.value.columns and "HOLD" in x.value["Estado"].tolist() for x in a.dataframe)


def test_changed_terms_same_occurrence_new_review_revision():
    a=run();b=run(terms=[replace(TERM,base_amount="200000.00")])
    assert a["keys"]==b["keys"] and a["revisions"]!=b["revisions"]


def test_unidentifiable_inventory_is_not_complete():
    with pytest.raises(Hold):run(ledger=[{"cliente":"","mes":"2026-12"}])


def test_snapshot_rls_hidden_rows_hold(db):
    from am_hub_fee_store import read_fee_inventory
    with db.begin() as c:
        c.execute(text("CREATE ROLE fee_fixture_reader LOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS"))
        c.execute(text("GRANT SELECT ON clientes,cuenta_corriente TO fee_fixture_reader"))
        c.execute(text("ALTER TABLE cuenta_corriente ENABLE ROW LEVEL SECURITY"))
        c.execute(text("CREATE POLICY hidden ON cuenta_corriente FOR SELECT TO fee_fixture_reader USING (false)"))
    p=os.environ["AMHUB_TEST_FEE_PG_PORT"]
    reader=create_engine(f"postgresql+psycopg://fee_fixture_reader@127.0.0.1:{p}/fee_preview_fixture",hide_parameters=True)
    try:
        with pytest.raises(ValueError):read_fee_inventory(reader,role="admin_general")
    finally:
        reader.dispose()
        with db.begin() as c:
            c.execute(text("DROP POLICY hidden ON cuenta_corriente"))
            c.execute(text("ALTER TABLE cuenta_corriente DISABLE ROW LEVEL SECURITY"))
            c.execute(text("REVOKE SELECT ON clientes,cuenta_corriente FROM fee_fixture_reader"))
            c.execute(text("DROP ROLE fee_fixture_reader"))
