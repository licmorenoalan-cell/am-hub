"""Synthetic-only exact provider ACL fixture; no real role or key."""
from datetime import timedelta
from pathlib import Path
import pytest
from sqlalchemy import create_engine,text
from sqlalchemy.exc import DBAPIError
from psycopg.errors import RaiseException
from am_hub_fiscal_operational_cipher import (control,parse_key,configured_key,_keys,_tag,
    _payload,_encode,_decode,VERSION,STATES,CIPHER_BYTES,ACL,KEY_NAME)
from test_fiscal_archive_observation import db,ARGS,S,C,OWNER,PERIOD,NOW,PLAN
from test_fiscal_operational_control import SESSION

# Public deterministic synthetic test values; never production or generated credentials.
KEY=bytes(range(32));BAD=bytes(reversed(range(32)))
K=dict(session=SESSION,root=KEY,client=C,period=PERIOD,tax="IVA",plan_id=PLAN["id"],revision=PLAN["revision"],now=NOW)
ROLES=("supabase_etl_admin","supabase_read_only_user")
DDL=Path("deploy/review_only/fiscal_admin_operational_cipher.sql")

@pytest.fixture
def managed(db):
    with db.begin() as c:
        c.execute(text("CREATE TABLE usuarios(username text,role text,activo text)"))
        c.execute(text("INSERT INTO usuarios VALUES('fixture-admin','admin_general','Si')"))
        c.execute(text("CREATE ROLE fixture_cipher_owner LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD 'fixture-cipher-owner'"))
        assert db.url.database in {"archive_fixture","fiscal_fixture"}
        c.execute(text("GRANT CREATE ON DATABASE "+db.url.database+" TO fixture_cipher_owner"))
        c.execute(text("GRANT SELECT ON usuarios,clientes,fiscal_clientes,tareas TO fixture_cipher_owner"))
        for role in ROLES:
            c.execute(text(f"CREATE ROLE {role} LOGIN INHERIT NOSUPERUSER BYPASSRLS PASSWORD 'fixture-provider-only'"))
            c.execute(text(f"GRANT pg_read_all_data TO {role}"))
        c.execute(text("CREATE ROLE fixture_cipher_outsider NOLOGIN NOSUPERUSER NOBYPASSRLS"))
    e=create_engine(db.url.set(username="fixture_cipher_owner",password="fixture-cipher-owner"),hide_parameters=True)
    try:
        yield db,e
    finally:
        e.dispose()
        with db.begin() as c:
            c.execute(text("DROP SCHEMA IF EXISTS amhub_admin_operational_cipher CASCADE"))
            c.execute(text("DROP OWNED BY fixture_cipher_owner,fixture_cipher_outsider,supabase_etl_admin,supabase_read_only_user"))
            c.execute(text("DROP ROLE fixture_cipher_owner,fixture_cipher_outsider,supabase_etl_admin,supabase_read_only_user"))
            c.execute(text("DROP TABLE usuarios"))

def install(e):
    ddl=DDL.read_text()
    assert ACL.strip().removeprefix("SELECT ") in ddl
    with e.begin() as c:
        with c.connection.driver_connection.cursor() as cursor:
            cursor.execute(ddl.split("BEGIN;",1)[1].rsplit("COMMIT;",1)[0],prepare=False)

def record(e,**kw):
    args=K|kw
    _,binding=control(e,**args)
    return control(e,**args,confirmed=True,approved_state="fuentes_pendientes",observed=NOW,expected_binding=binding)

def test_actual_provider_reads_ciphertext_only_and_no_write(managed):
    db,e=managed;install(e)
    row,binding=record(e)
    assert row["control"]==STATES["fuentes_pendientes"]
    assert record(e)[0]==row
    with e.connect() as c:
        assert c.execute(text("SELECT count(*) FROM amhub_admin_operational_cipher.controls")).scalar_one()==1
        raw=c.execute(text("SELECT event_id,key_tag,lookup,nonce,ciphertext FROM amhub_admin_operational_cipher.controls")).one()
        assert tuple(map(len,raw))==(32,32,32,12,CIPHER_BYTES)
        b=b"".join(map(bytes,raw))
        assert OWNER.encode() not in b and SESSION["username"].encode() not in b and b"fuentes_pendientes" not in b and b"2027" not in b
        assert c.execute(text("SELECT estado FROM tareas")).scalar_one()==S["tasks"][0]["estado"]
        assert not c.execute(text("SELECT has_schema_privilege('fixture_cipher_outsider','amhub_admin_operational_cipher','USAGE')")).scalar_one()
    with db.connect() as c:
        assert c.execute(text("SELECT count(*) FROM fiscal_archivos")).scalar_one()==0
    for role in ROLES:
        r=create_engine(db.url.set(username=role,password="fixture-provider-only"),hide_parameters=True)
        try:
            with r.connect() as c:
                assert tuple(c.execute(text("SELECT event_id,key_tag,lookup,nonce,ciphertext FROM amhub_admin_operational_cipher.controls")).one())==tuple(raw)
                assert not c.execute(text("SELECT has_table_privilege(current_user,'amhub_admin_operational_cipher.controls','INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')")).scalar_one()
            with pytest.raises(DBAPIError):
                with r.begin() as c:c.execute(text("UPDATE amhub_admin_operational_cipher.controls SET ciphertext=ciphertext"))
        finally:r.dispose()

@pytest.mark.parametrize("drift",[
    "GRANT pg_read_all_data TO fixture_cipher_outsider",
    "GRANT pg_write_all_data TO supabase_etl_admin",
    "ALTER ROLE supabase_read_only_user NOBYPASSRLS",
    "ALTER ROLE supabase_etl_admin NOINHERIT",
])
def test_migration_rejects_any_unexpected_effective_access(managed,drift):
    db,e=managed
    with db.begin() as c:c.execute(text(drift))
    with pytest.raises(RaiseException,match="Ciphertext storage not verified"):
        install(e)
    with db.connect() as c:
        assert not c.execute(text("SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='amhub_admin_operational_cipher')")).scalar_one()

def test_runtime_rejects_acl_drift_key_mismatch_tamper_and_stale(managed):
    db,e=managed;install(e);record(e)
    with pytest.raises(PermissionError):control(e,**(K|{"root":BAD}))
    with pytest.raises(PermissionError):control(e,**(K|{"session":dict(SESSION,role="cliente")}))
    with pytest.raises(PermissionError):control(e,**(K|{"approved_state":"pago_verificado","confirmed":True,"observed":NOW}))
    with pytest.raises(PermissionError):control(e,**(K|{"revision":"a"*64}))
    with db.begin() as c:c.execute(text("GRANT SELECT ON amhub_admin_operational_cipher.controls TO supabase_etl_admin"))
    with pytest.raises(PermissionError):control(e,**K)
    with db.begin() as c:
        c.execute(text("REVOKE SELECT ON amhub_admin_operational_cipher.controls FROM supabase_etl_admin"))
        c.execute(text("UPDATE amhub_admin_operational_cipher.controls SET ciphertext=set_byte(ciphertext,0,get_byte(ciphertext,0)#1)"))
    with pytest.raises(PermissionError):control(e,**K)

def test_key_configuration_is_explicit_no_fallback(monkeypatch):
    class Fake:secrets={}
    monkeypatch.delenv(KEY_NAME,raising=False)
    with pytest.raises(PermissionError):configured_key(Fake())
    with pytest.raises(PermissionError):parse_key("0"*64)
    monkeypatch.setenv(KEY_NAME,KEY.hex())
    assert configured_key(Fake())==KEY
    Fake.secrets={KEY_NAME:BAD.hex()}
    with pytest.raises(PermissionError):configured_key(Fake())

def test_aead_bound_to_exact_lookup_event_revision_and_future():
    enc,mac=_keys(KEY)
    l=_tag(mac,b"lookup",b"scope",b"revision")
    payload=_payload(mac,l,"fixture-admin","fuentes_pendientes",NOW)
    event,nonce,cipher=_encode(enc,mac,l,payload)
    row=dict(event_id=event,nonce=nonce,ciphertext=cipher)
    assert _decode(enc,mac,l,row,NOW)[1]==STATES["fuentes_pendientes"]
    for l2,row2,now2 in ((b"x"*32,row,NOW),(l,row|{"event_id":b"x"*32},NOW),(l,row,NOW-timedelta(seconds=1))):
        with pytest.raises(PermissionError):_decode(enc,mac,l2,row2,now2)

def test_ui_key_missing_and_exact_confirmation(monkeypatch):
    import am_hub_fiscal_operational_cipher_ui as ui
    from streamlit.testing.v1 import AppTest
    calls=[]
    def fake(engine,**kw):
        calls.append(kw)
        return None,("a"*64,"b"*64,"c"*64)
    monkeypatch.setattr(ui,"control",fake)
    monkeypatch.setattr(ui,"configured_key",lambda st: (_ for _ in ()).throw(PermissionError()))
    def app():
        import streamlit as st
        from am_hub_fiscal_operational_cipher_ui import render
        from test_fiscal_operational_cipher import SESSION,K,PLAN
        for key,value in SESSION.items():
            if key not in st.session_state:st.session_state[key]=value
        render(st,None,client=K["client"],period=K["period"],tax=K["tax"],plan=PLAN)
    at=AppTest.from_function(app).run()
    assert not at.exception and len(at.button)==0 and not calls
    monkeypatch.setattr(ui,"configured_key",lambda st:KEY)
    at.run()
    assert len(at.button)==1 and at.button[0].label=="Preparar registro cifrado"
    at.button[0].click().run()
    assert len(at.button)==2
    at.button[1].click().run()
    assert len([c for c in calls if c.get("confirmed")])==1
    assert all(KEY.hex() not in str(x.value) and "c"*64 not in str(x.value) for x in at.markdown)
    at.session_state["role"]="cliente";before=len(calls);at.run()
    assert len(at.button)==0 and len(calls)==before

def test_full_epoch_race_between_two_keys_is_fail_closed(managed):
    from concurrent.futures import ThreadPoolExecutor
    db,e=managed;install(e)
    a=control(e,**K)[1]
    other=K|{"root":BAD};b=control(e,**other)[1]
    def write(args,binding):
        try:
            return control(e,**args,confirmed=True,approved_state="fuentes_pendientes",
                           observed=NOW,expected_binding=binding)[0]
        except (PermissionError,DBAPIError):
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1=pool.submit(write,K,a);f2=pool.submit(write,other,b)
        results=(f1.result(),f2.result())
    assert sum(x is not None for x in results)==1,results
    with e.connect() as c:
        assert c.execute(text("SELECT count(*) FROM amhub_admin_operational_cipher.controls")).scalar_one()==1
        assert c.execute(text("SELECT count(DISTINCT key_tag) FROM amhub_admin_operational_cipher.controls")).scalar_one()==1

def test_expired_or_stale_case_does_not_claim_current(managed):
    db,e=managed;install(e);record(e)
    # Future observation cannot be replayed into earlier current server time.
    with pytest.raises(PermissionError):control(e,**(K|{"now":NOW-timedelta(seconds=1)}))
    # Changing the exact administrative card invalidates the scope revision.
    with db.begin() as c:c.execute(text("UPDATE tareas SET estado='En revisión'"))
    with pytest.raises(PermissionError):control(e,**K)
