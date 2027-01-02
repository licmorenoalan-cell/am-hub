from datetime import timedelta
from pathlib import Path
import pytest
from sqlalchemy import text
from am_hub_fiscal_operational_control import control,ACL,STATES
from test_fiscal_archive_observation import db,ARGS,S,C,OWNER,PERIOD,NOW,PLAN

SESSION=dict(role="admin_general",auth=True,logged_in=True,username="fixture-admin")
K=dict(session=SESSION,client=C,period=PERIOD,tax="IVA",plan_id=PLAN["id"],revision=PLAN["revision"],now=NOW)

@pytest.fixture
def enabled_db(db):
    with db.begin() as c:
        c.execute(text("CREATE TABLE usuarios(username text, role text, activo text)"))
        c.execute(text("INSERT INTO usuarios VALUES('fixture-admin','admin_general','Si')"))
        # Exact review-only migration, without transaction commands in fixture.
        ddl=Path("deploy/review_only/fiscal_admin_operational_control.sql").read_text()
        with c.connection.driver_connection.cursor() as cursor:
            cursor.execute(ddl.split("BEGIN;",1)[1].rsplit("COMMIT;",1)[0],prepare=False)
    yield db
    with db.begin() as c:
        c.execute(text("DROP SCHEMA amhub_admin_operational CASCADE"))
        c.execute(text("DROP TABLE usuarios"))

def test_pg_durable_idempotent_admin_control(enabled_db):
    result,binding=control(enabled_db,**K)
    assert result is None
    args=dict(**K,approved_state="fuentes_pendientes",confirmed=True,observed=NOW,expected_binding=binding)
    for _ in range(2):
        row,returned=control(enabled_db,**args)
        assert row["control"]==STATES["fuentes_pendientes"] and returned==binding
    with enabled_db.connect() as c:
        assert c.execute(text("SELECT count(*) FROM amhub_admin_operational.controls")).scalar_one()==1
        assert c.execute(text("SELECT count(*) FROM fiscal_archivos")).scalar_one()==0
        assert c.execute(text("SELECT estado FROM tareas")).scalar_one()==S["tasks"][0]["estado"]
    assert OWNER not in str(row) and SESSION["username"] not in str(row)

def test_pg_reject_wrong_scope_role_stale_positive(enabled_db):
    _,binding=control(enabled_db,**K)
    for patch in (
        {"session":dict(SESSION,role="cliente")},{"client":"No autorizado"},{"revision":"0"*64},
        {"approved_state":"presentada","confirmed":True,"observed":NOW,"expected_binding":binding},
        {"approved_state":"sesion_pausada","confirmed":True,"observed":NOW-timedelta(minutes=4),"expected_binding":binding},
        {"approved_state":"sesion_pausada","confirmed":True,"observed":NOW,"expected_binding":("a"*64,"b"*64)},
    ):
        with pytest.raises(PermissionError):control(enabled_db,**(K|patch))
    with enabled_db.begin() as c:
        c.execute(text("UPDATE usuarios SET activo='No'"))
    with pytest.raises(PermissionError):control(enabled_db,**K)

def test_pg_acl_drift_blocks_read_and_write(enabled_db):
    with enabled_db.begin() as c:
        c.execute(text("GRANT USAGE ON SCHEMA amhub_admin_operational TO PUBLIC"))
    with pytest.raises(PermissionError):control(enabled_db,**K)

def test_pg_identity_card_edit_invalidates_preview(enabled_db):
    _,binding=control(enabled_db,**K)
    with enabled_db.begin() as c:
        c.execute(text("UPDATE tareas SET estado='En revisión'"))
    with pytest.raises(PermissionError):
        control(enabled_db,**K,approved_state="sesion_pausada",confirmed=True,observed=NOW,expected_binding=binding)

def test_denied_before_db():
    for sess in ({},dict(SESSION,role="cliente"),dict(SESSION,logged_in=False),dict(SESSION,auth=False)):
        with pytest.raises(PermissionError):control(None,**(K|{"session":sess}))

def test_pg_nonsuper_owner_and_api_denial(enabled_db):
    from sqlalchemy import create_engine
    with enabled_db.begin() as c:
        c.execute(text("CREATE ROLE fixture_control_owner LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD 'fixture-only-control-owner'"))
        c.execute(text("CREATE ROLE fixture_control_api NOLOGIN NOSUPERUSER NOBYPASSRLS"))
        c.execute(text("ALTER SCHEMA amhub_admin_operational OWNER TO fixture_control_owner"))
        c.execute(text("ALTER TABLE amhub_admin_operational.controls OWNER TO fixture_control_owner"))
        c.execute(text("GRANT SELECT ON usuarios,clientes,fiscal_clientes,tareas TO fixture_control_owner"))
    e=create_engine(enabled_db.url.set(username="fixture_control_owner",password="fixture-only-control-owner"),hide_parameters=True)
    try:
        _,binding=control(e,**K)
        r,_=control(e,**K,confirmed=True,approved_state="documentos_en_revision",
                    observed=NOW,expected_binding=binding)
        assert r["control"]==STATES["documentos_en_revision"]
        with enabled_db.begin() as c:
            assert not c.execute(text("SELECT has_schema_privilege('fixture_control_api','amhub_admin_operational','USAGE')")).scalar_one()
            assert not c.execute(text("SELECT has_table_privilege('fixture_control_api','amhub_admin_operational.controls','SELECT')")).scalar_one()
            c.execute(text("GRANT USAGE ON SCHEMA amhub_admin_operational TO fixture_control_api"))
            c.execute(text("GRANT SELECT ON amhub_admin_operational.controls TO fixture_control_api"))
        with pytest.raises(PermissionError):control(e,**K)
    finally:
        e.dispose()
        with enabled_db.begin() as c:
            c.execute(text("ALTER TABLE amhub_admin_operational.controls OWNER TO fiscal_fixture"))
            c.execute(text("ALTER SCHEMA amhub_admin_operational OWNER TO fiscal_fixture"))
            c.execute(text("DROP OWNED BY fixture_control_owner,fixture_control_api"))
            c.execute(text("DROP ROLE fixture_control_owner,fixture_control_api"))

def test_ui_exact_private_and_confirm(monkeypatch):
    import am_hub_fiscal_operational_control_ui as ui
    from streamlit.testing.v1 import AppTest
    calls=[]
    def fake(engine,**kw):
        calls.append(kw)
        return None,("a"*64,"b"*64)
    monkeypatch.setattr(ui,"control",fake)
    def app():
        import streamlit as st
        from am_hub_fiscal_operational_control_ui import render
        from test_fiscal_operational_control import SESSION,K,PLAN
        for key,value in SESSION.items():
            if key not in st.session_state:st.session_state[key]=value
        render(st,None,client=K["client"],period=K["period"],tax=K["tax"],plan=PLAN)
    at=AppTest.from_function(app).run()
    assert not at.exception
    assert len(at.button)==1 and at.button[0].label=="Preparar registro del control"
    at.button[0].click().run()
    assert len(at.button)==2
    at.button[1].click().run()
    assert len([c for c in calls if c.get("confirmed")])==1
    assert all("a"*64 not in str(x.value) for x in at.markdown)
    at.session_state["role"]="cliente"
    before=len(calls)
    at.run()
    assert len(at.button)==0 and len(calls)==before

@pytest.mark.parametrize("drift",[False,True])
def test_install_as_existing_nonsuper_owner_atomic(db,drift):
    from sqlalchemy import create_engine
    with db.begin() as c:
        c.execute(text("CREATE ROLE fixture_install_owner LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD 'fixture-only-install-owner'"))
        c.execute(text("CREATE ROLE fixture_install_api NOLOGIN NOSUPERUSER NOBYPASSRLS"))
        assert db.url.database in {"archive_fixture","fiscal_fixture"}
        c.execute(text("GRANT CREATE ON DATABASE "+db.url.database+" TO fixture_install_owner"))
        c.execute(text("CREATE TABLE usuarios(username text,role text,activo text)"))
        c.execute(text("INSERT INTO usuarios VALUES('fixture-admin','admin_general','Si')"))
        c.execute(text("GRANT SELECT ON usuarios,clientes,fiscal_clientes,tareas TO fixture_install_owner"))
    e=create_engine(db.url.set(username="fixture_install_owner",password="fixture-only-install-owner"),hide_parameters=True)
    try:
        if drift:
            with e.begin() as c:
                c.execute(text("ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO fixture_install_api"))
        ddl=Path("deploy/review_only/fiscal_admin_operational_control.sql").read_text()
        def apply():
            with e.begin() as c:
                with c.connection.driver_connection.cursor() as cursor:
                    cursor.execute(ddl.split("BEGIN;",1)[1].rsplit("COMMIT;",1)[0],prepare=False)
        if drift:
            with pytest.raises(Exception,match="Private operational schema not verified"):
                apply()
            with db.connect() as c:
                assert not c.execute(text("SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='amhub_admin_operational')")).scalar_one()
            with e.begin() as c:
                c.execute(text("ALTER DEFAULT PRIVILEGES REVOKE SELECT ON TABLES FROM fixture_install_api"))
        else:
            apply()
            _,binding=control(e,**K)
            assert control(e,**K,confirmed=True,approved_state="fuentes_pendientes",observed=NOW,expected_binding=binding)[0]
    finally:
        e.dispose()
        with db.begin() as c:
            c.execute(text("DROP SCHEMA IF EXISTS amhub_admin_operational CASCADE"))
            c.execute(text("DROP OWNED BY fixture_install_owner,fixture_install_api"))
            c.execute(text("DROP ROLE fixture_install_owner,fixture_install_api"))
            c.execute(text("DROP TABLE usuarios"))

def test_preflight_existing_role_metadata_only(enabled_db):
    from am_hub_fiscal_operational_control import installation_preflight
    result=installation_preflight(enabled_db,session=SESSION)
    assert result=={"owner_matches":False,"schema_exists":True}
    with enabled_db.begin() as c:
        c.execute(text("DROP SCHEMA amhub_admin_operational CASCADE"))
    # Preflight does not create anything.
    try:
        result=installation_preflight(enabled_db,session=SESSION)
        assert result=={"owner_matches":False,"schema_exists":False}
    finally:
        # restore the fixture's empty exact schema for cleanup
        ddl=Path("deploy/review_only/fiscal_admin_operational_control.sql").read_text()
        with enabled_db.begin() as c:
            with c.connection.driver_connection.cursor() as cursor:
                cursor.execute(ddl.split("BEGIN;",1)[1].rsplit("COMMIT;",1)[0],prepare=False)

def test_concurrent_same_intent_is_single_event(enabled_db):
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy.exc import DBAPIError
    _,binding=control(enabled_db,**K)
    args=dict(**K,approved_state="fuentes_pendientes",confirmed=True,observed=NOW,expected_binding=binding)
    def write():
        try:
            return control(enabled_db,**args)[0]
        except DBAPIError as exc:
            # Serializable conflict is intentionally surfaced; no retry.
            assert getattr(exc.orig,"sqlstate",None)=="40001"
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        outputs=list(pool.map(lambda _:write(),range(2)))
    assert any(outputs)
    with enabled_db.connect() as c:
        assert c.execute(text("SELECT count(*) FROM amhub_admin_operational.controls")).scalar_one()==1
