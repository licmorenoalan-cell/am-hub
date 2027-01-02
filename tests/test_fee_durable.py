"""Review-only actual PG17 fixtures; no production DSN, data or role changes."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime,date
from hashlib import sha256
import json,os
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine,text
from sqlalchemy.exc import DBAPIError
from am_hub_fee_durable import (resolve_parties,agreement_intent,reservation_intent,
    approval_intent,revalidation_intent,hold_intent,read_intent,require_commissioned_connector,deployment_enabled,DurableHold)
from am_hub_fee_planner import Terms,InvoiceCheck,preview_batch

ROLES=("amhub_fee_owner","amhub_fee_authorizer","amhub_fee_agreement_runtime","amhub_fee_batch_runtime","amhub_fee_status_reader")
API=("anon","authenticated","service_role","dashboard_user")
ISSUER="Issuer ficticio"; RECEIVER="Cliente ficticio"
STATE={"role":"admin_general","auth":True,"logged_in":True,"username":"fixture"}
ARGS=dict(state=STATE,active_admin=lambda _:True,allowed={ISSUER,RECEIVER})
ROOT=Path(__file__).resolve().parents[1]

def cuit(prefix):
    v=11-sum(int(n)*w for n,w in zip(prefix,(5,4,3,2,7,6,5,4,3,2)))%11
    return prefix+str(0 if v==11 else 9 if v==10 else v)

def month(now):
    return f"{now.year-(now.month==1):04d}-{(now.month-2)%12+1:02d}"

@pytest.fixture
def db():
    port=os.getenv("AMHUB_TEST_FEE_LEDGER_PG17_PORT")
    if not port:pytest.skip("requires dedicated isolated PG17")
    assert port.isdecimal() and 1024<=int(port)<=65535
    e=create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fee_ledger_fixture",hide_parameters=True,pool_size=16,max_overflow=16)
    with e.begin() as c:
        assert c.execute(text("SELECT current_database()='fee_ledger_fixture' AND current_setting('server_version_num')::int BETWEEN 170000 AND 179999")).scalar_one()
        assert c.execute(text("SELECT to_regnamespace('fee_private') IS NULL")).scalar_one()
        for r in ROLES+API:c.exec_driver_sql(f"CREATE ROLE {r} NOLOGIN NOINHERIT NOBYPASSRLS")
        c.exec_driver_sql("CREATE SCHEMA fee_private AUTHORIZATION amhub_fee_owner")
        c.exec_driver_sql("CREATE TABLE public.clientes(cliente text,estado text)")
        c.exec_driver_sql("CREATE TABLE public.fiscal_clientes(id text,cliente text,cuit text)")
        c.exec_driver_sql("CREATE TABLE public.cuenta_corriente(cliente text,mes text,estado text)")
        c.execute(text("INSERT INTO clientes VALUES(:i,'Activo'),(:r,'Activo')"),{"i":ISSUER,"r":RECEIVER})
        c.execute(text("INSERT INTO fiscal_clientes VALUES('issuer-profile',:i,:ic),('receiver-profile',:r,:rc)"),{"i":ISSUER,"r":RECEIVER,"ic":cuit("2012345678"),"rc":cuit("3012345678")})
        body=(ROOT/"deploy/own_fee_ledger_candidate.sql").read_text().split("BEGIN;\n",1)[1].rsplit("COMMIT;",1)[0]
        c.exec_driver_sql("SET LOCAL ROLE amhub_fee_owner")
        c.connection.driver_connection.execute(body,prepare=False)
    yield e
    with e.begin() as c:
        c.exec_driver_sql("DROP SCHEMA fee_private CASCADE")
        c.exec_driver_sql("DROP TABLE public.clientes,public.fiscal_clientes,public.cuenta_corriente")
        for r in ROLES+API:c.exec_driver_sql(f"DROP ROLE {r}")
    e.dispose()

def scope(db,**overrides):
    return resolve_parties(db,issuer=ISSUER,receiver=RECEIVER,issuer_profile="issuer-profile",receiver_profile="receiver-profile",**dict(ARGS,**overrides))

def invoke(db,role,sql,args=None):
    assert role in ROLES+API
    with db.begin() as c:
        c.exec_driver_sql("SET LOCAL ROLE "+role)
        return c.execute(text(sql),args or {}).scalar_one()

def authorize(db,i):
    assert invoke(db,ROLES[1],"SELECT fee_private.issue_intent(:t,:a,:p,CAST(:v AS jsonb))",
        {"t":i.token,"a":i.actor,"p":i.purpose,"v":json.dumps(i.payload)}) is True

def execute(db,i,fn,role):
    authorize(db,i)
    return invoke(db,role,f"SELECT fee_private.{fn}(:t)",{"t":i.token})

def snapshot(scope):
    today=datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date();period=month(today)
    term=Terms(RECEIVER,period,period,"100000.00","ARS","FIJO","",0,"CENTAVO",True,True,"Contrato sintético",True,"")
    check=InvoiceCheck(RECEIVER,period,"NO_EMITIDA",today,"Consulta sintética","")
    plan=preview_batch(role="admin_general",allowed={RECEIVER},clients=[dict(cliente=RECEIVER,estado="Activo",fecha_inicio=period+"-01")],ledger=[],terms=[term],checks=[check],ipc=[],period=period,today=today,inventory_complete=True)
    return today,period,term,check,plan

def agree(db,s,term,revision=0):
    intent=agreement_intent(s,term,expected_revision=revision,evidence_hash="a"*64,**ARGS,confirmed=True)
    assert execute(db,intent,"revise_agreement",ROLES[2])==revision+1

def reserve(s,plan,check,period,today,rev=1):
    return reservation_intent(s,plan,check,[],period=period,agreement_revision=rev,today=today,account_clear=True,**ARGS,confirmed=True)

def read_agreement(db,s):
    return execute(db,read_intent(s,**ARGS,confirmed=True),"read_agreement",ROLES[4])

def read_period(db,s,period):
    return execute(db,read_intent(s,period=period,**ARGS,confirmed=True),"read_period",ROLES[4])

def test_default_off_and_no_implicit_connector(monkeypatch):
    monkeypatch.delenv("AMHUB_OWN_FEE_LEDGER",raising=False)
    assert not deployment_enabled()
    monkeypatch.setenv("AMHUB_OWN_FEE_LEDGER","1")
    with pytest.raises(DurableHold):require_commissioned_connector()

def test_actual_reserve_approve_hold_distinct_domains(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    a=read_agreement(db,s);assert a["revision"]==1 and "issuer_cuit" not in a and "receiver_profile" not in a
    i=reserve(s,plan,c,p,today)
    key=execute(db,i,"reserve_period",ROLES[3]);assert len(key)==64
    r=read_period(db,s,p)
    assert r["plan_state"]=="planned" and r["review_current"] is False
    assert r["issue_state"]==r["send_state"]==r["payment_state"]=="unverified"
    assert execute(db,approval_intent(s,plan,c,period=p,agreement_revision=1,expected_version=1,today=today,account_clear=True,**ARGS,confirmed=True),"approve_period",ROLES[3])==2
    r=read_period(db,s,p);assert r["plan_state"]=="review_approved" and r["review_current"] is True
    assert execute(db,hold_intent(s,period=p,expected_version=2,check_state="declared_nc",check_hash="b"*64,today=today,**ARGS,confirmed=True),"hold_period",ROLES[3])==3
    r=read_period(db,s,p);assert r["plan_state"]=="hold" and r["review_current"] is False and r["approved_at"] is not None
    assert r["issue_state"]==r["send_state"]==r["payment_state"]=="unverified"
    with db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM public.cuenta_corriente")).scalar_one()==0
        assert conn.execute(text("SELECT count(*) FROM fee_private.events")).scalar_one()==3

def test_concurrent_reservation_unique_and_exact_replay(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    intents=[reserve(s,plan,c,p,today) for _ in range(12)]
    for i in intents:authorize(db,i)
    with ThreadPoolExecutor(12) as pool:
        keys=list(pool.map(lambda i:invoke(db,ROLES[3],"SELECT fee_private.reserve_period(:t)",{"t":i.token}),intents))
    assert len(set(keys))==1
    with db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM fee_private.periods")).scalar_one()==1
        assert conn.execute(text("SELECT count(*) FROM fee_private.events")).scalar_one()==1
    with pytest.raises(DBAPIError):invoke(db,ROLES[3],"SELECT fee_private.reserve_period(:t)",{"t":intents[0].token})

def test_concurrent_approval_exact_version_only(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    intents=[approval_intent(s,plan,c,period=p,agreement_revision=1,expected_version=1,today=today,account_clear=True,**ARGS,confirmed=True) for _ in range(2)]
    for i in intents:authorize(db,i)
    def call(i):
        try:return invoke(db,ROLES[3],"SELECT fee_private.approve_period(:t)",{"t":i.token})
        except DBAPIError:return 0
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(call,intents))==[0,2]
    assert read_period(db,s,p)["version"]==2

def test_stale_agreement_revision_invalidates_review_and_diff_reserve(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    agree(db,s,replace(t,base_amount="200000.00"),1)
    assert read_period(db,s,p)["current_agreement_revision"]==2 and not read_period(db,s,p)["review_current"]
    with pytest.raises(DBAPIError):execute(db,approval_intent(s,plan,c,period=p,agreement_revision=1,expected_version=1,today=today,account_clear=True,**ARGS,confirmed=True),"approve_period",ROLES[3])
    new=preview_batch(role="admin_general",allowed={RECEIVER},clients=[dict(cliente=RECEIVER,estado="Activo",fecha_inicio=p+"-01")],ledger=[],terms=[replace(t,base_amount="200000.00")],checks=[c],ipc=[],period=p,today=today,inventory_complete=True)
    with pytest.raises(DBAPIError):execute(db,reserve(s,new,c,p,today,2),"reserve_period",ROLES[3])
    assert read_agreement(db,s)["revision"]==2
    with db.connect() as conn:assert conn.execute(text("SELECT count(*) FROM fee_private.agreement_revisions")).scalar_one()==2

@pytest.mark.parametrize("field,value",[("check_state","declared_original"),("check_state","declared_nc"),("account_clear",False),("check_date","2000-01-01"),("period","2099-01"),("amount","999999.00")])
def test_duplicate_nc_wrong_amount_or_period_held(db,field,value):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    i=reserve(s,plan,c,p,today);i=replace(i,payload=dict(i.payload,**{field:value}))
    authorize(db,i)
    with pytest.raises(DBAPIError):invoke(db,ROLES[3],"SELECT fee_private.reserve_period(:t)",{"t":i.token})
    with db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM fee_private.periods")).scalar_one()==0
        assert conn.execute(text("SELECT consumed_at IS NULL FROM fee_private.intents WHERE token=:t"),{"t":i.token}).scalar_one()

def test_failed_agreement_rolls_back_master_revision_and_intent(db):
    s=scope(db);today,p,t,c,plan=snapshot(s)
    i=agreement_intent(s,replace(t,adjustment="IPC_TRIMESTRAL_COMPUESTO",lag_months=1),expected_revision=0,evidence_hash="a"*64,**ARGS,confirmed=True)
    authorize(db,i)
    with pytest.raises(DBAPIError):invoke(db,ROLES[2],"SELECT fee_private.revise_agreement(:t)",{"t":i.token})
    with db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM fee_private.agreements")).scalar_one()==0
        assert conn.execute(text("SELECT consumed_at IS NULL FROM fee_private.intents WHERE token=:t"),{"t":i.token}).scalar_one()

def test_scope_wrong_role_alias_duplicate_and_master_identity(db):
    for kw in ({"state":dict(STATE,role="cliente")},{"allowed":{RECEIVER}},{"active_admin":lambda _:False}):
        with pytest.raises(DurableHold):scope(db,**kw)
    with db.begin() as conn:conn.execute(text("INSERT INTO clientes VALUES(:n,'Activo')"),{"n":RECEIVER.upper()})
    with pytest.raises(DurableHold):scope(db)

def test_acl_role_separation_and_positive_writer_absent(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    i=reserve(s,plan,c,p,today);authorize(db,i)
    for r in ROLES[1:]+API:
        with pytest.raises(DBAPIError):invoke(db,r,"SELECT count(*) FROM fee_private.periods")
        with pytest.raises(DBAPIError):invoke(db,r,"UPDATE fee_private.periods SET issue_state='issued' RETURNING version")
    for r in (ROLES[1],ROLES[2],ROLES[4])+API:
        with pytest.raises(DBAPIError):invoke(db,r,"SELECT fee_private.reserve_period(:t)",{"t":i.token})
    with pytest.raises(DBAPIError):invoke(db,ROLES[3],"SELECT * FROM fee_private.consume(:t,'reserve')",{"t":i.token})
    assert invoke(db,ROLES[3],"SELECT fee_private.reserve_period(:t)",{"t":i.token})
    with db.connect() as c:
        assert c.execute(text("SELECT count(*)=6 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='fee_private' AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity")).scalar_one()
        assert c.execute(text("SELECT count(*)=5 FROM pg_roles WHERE rolname LIKE 'amhub_fee_%' AND NOT rolcanlogin AND NOT rolbypassrls AND NOT rolinherit")).scalar_one()

def test_read_intent_exact_nonreplay_and_wrong_purpose(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    i=read_intent(s,period=p,**ARGS,confirmed=True);authorize(db,i)
    with pytest.raises(DBAPIError):invoke(db,ROLES[4],"SELECT fee_private.read_agreement(:t)",{"t":i.token})
    assert invoke(db,ROLES[4],"SELECT fee_private.read_period(:t)",{"t":i.token})=={}
    with pytest.raises(DBAPIError):invoke(db,ROLES[4],"SELECT fee_private.read_period(:t)",{"t":i.token})


def test_intent_redacted_after_success_and_expiry(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    i=reserve(s,plan,c,p,today);execute(db,i,"reserve_period",ROLES[3])
    pending=read_intent(s,period=p,**ARGS,confirmed=True);authorize(db,pending)
    with db.begin() as conn:
        assert conn.execute(text("SELECT payload='{}'::jsonb AND consumed_at IS NOT NULL AND length(payload_hash)=64 FROM fee_private.intents WHERE token=:t"),{"t":i.token}).scalar_one()
        conn.execute(text("UPDATE fee_private.intents SET created_at=statement_timestamp()-interval '4 minutes',expires_at=statement_timestamp()-interval '1 minute' WHERE token=:t"),{"t":pending.token})
    with pytest.raises(DBAPIError):invoke(db,ROLES[4],"SELECT fee_private.read_period(:t)",{"t":pending.token})
    with pytest.raises(DBAPIError):invoke(db,ROLES[4],"SELECT fee_private.redact_expired()")
    assert invoke(db,ROLES[1],"SELECT fee_private.redact_expired()")==1
    with db.connect() as conn:
        assert conn.execute(text("SELECT payload='{}'::jsonb AND consumed_at IS NULL FROM fee_private.intents WHERE token=:t"),{"t":pending.token}).scalar_one()


def test_postflight_catalog_only_and_grant_drift_denied(db):
    post=(ROOT/"deploy/own_fee_ledger_postflight.sql").read_text()
    with db.begin() as conn:
        conn.connection.driver_connection.execute(post,prepare=False)
    with db.begin() as conn:
        conn.exec_driver_sql("GRANT SELECT ON fee_private.periods TO amhub_fee_status_reader")
    from psycopg import Error as PgError
    with pytest.raises(PgError):
        with db.begin() as conn:conn.connection.driver_connection.execute(post,prepare=False)


def test_cross_agreement_identity_collision_is_rejected(db):
    from am_hub_fee_durable import _key
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    i=agreement_intent(s,t,expected_revision=0,evidence_hash="a"*64,**ARGS,confirmed=True)
    # Simulate misbound trusted host payload despite the real resolver guard.
    # Same issuer profile with a different valid CUIT and a different receiver
    # must never create a separate durable identity.
    ic=cuit("2012345679");rc=cuit("3012345679")
    payload=dict(i.payload,issuer_cuit=ic,receiver_cuit=rc,receiver_profile="other-receiver",
                scope_key=_key(s.issuer_profile,"other-receiver",ic,rc))
    bad=replace(i,payload=payload)
    authorize(db,bad)
    with pytest.raises(DBAPIError):invoke(db,ROLES[2],"SELECT fee_private.revise_agreement(:t)",{"t":bad.token})
    with db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM fee_private.identities")).scalar_one()==2
        assert conn.execute(text("SELECT count(*) FROM fee_private.agreements")).scalar_one()==1


def test_managed_creator_atomic_install_and_exact_postflight():
    port=os.getenv("AMHUB_TEST_FEE_MANAGED_PG17_PORT")
    if not port:pytest.skip("requires separate synthetic managed PG17")
    assert port.isdecimal() and 1024<=int(port)<=65535
    e=create_engine(f"postgresql+psycopg://postgres:fiscal_fixture@127.0.0.1:{port}/fee_ledger_managed",hide_parameters=True)
    migration=(ROOT/"deploy/own_fee_ledger_candidate.sql").read_text().split("BEGIN;\n",1)[1].rsplit("COMMIT;",1)[0]
    post=(ROOT/"deploy/own_fee_ledger_postflight.sql").read_text()
    def install(c,bad=False):
        for r in ROLES:c.exec_driver_sql(f"CREATE ROLE {r} NOLOGIN NOINHERIT NOBYPASSRLS")
        c.exec_driver_sql("GRANT amhub_fee_owner TO postgres WITH SET TRUE, INHERIT FALSE")
        if bad:c.exec_driver_sql("GRANT amhub_fee_batch_runtime TO dashboard_user WITH SET TRUE, INHERIT FALSE")
        c.exec_driver_sql("CREATE SCHEMA fee_private AUTHORIZATION amhub_fee_owner")
        c.exec_driver_sql("SET LOCAL ROLE amhub_fee_owner")
        c.connection.driver_connection.execute(migration,prepare=False)
        c.exec_driver_sql("RESET ROLE")
        c.exec_driver_sql("REVOKE amhub_fee_owner FROM postgres GRANTED BY postgres")
        c.connection.driver_connection.execute(post,prepare=False)
    from psycopg import Error as PgError
    try:
        with e.connect() as c:
            assert c.execute(text("SELECT current_database()='fee_ledger_managed' AND current_user='postgres' AND NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user)")).scalar_one()
        with pytest.raises(PgError):
            with e.begin() as c:install(c,True)
        with e.connect() as c:
            assert c.execute(text("SELECT to_regnamespace('fee_private') IS NULL AND NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname LIKE 'amhub_fee_%')")).scalar_one()
        with e.begin() as c:install(c)
        with e.begin() as c:
            c.connection.driver_connection.execute(post,prepare=False)
            assert c.execute(text("SELECT count(*)=5 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid JOIN pg_roles g ON g.oid=m.grantor JOIN pg_roles u ON u.oid=m.member WHERE r.rolname LIKE 'amhub_fee_%' AND g.oid=10 AND g.rolname='supabase_admin' AND u.rolname='postgres' AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option")).scalar_one()
            assert c.execute(text("SELECT NOT has_schema_privilege('postgres','fee_private','USAGE')")).scalar_one()
    finally:
        e.dispose()
    # Dedicated cluster owned by test runner is destroyed, no cleanup on shared DB.


def test_near_expiry_row_lock_does_not_consume(db):
    import time
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    i=read_intent(s,period=p,**ARGS,confirmed=True);authorize(db,i)
    with db.begin() as conn:
        conn.execute(text("UPDATE fee_private.intents SET expires_at=statement_timestamp()+interval '0.3 seconds' WHERE token=:t"),{"t":i.token})
    def call():
        try:invoke(db,ROLES[4],"SELECT fee_private.read_period(:t)",{"t":i.token});return False
        except DBAPIError:return True
    with ThreadPoolExecutor(1) as pool:
        with db.begin() as conn:
            conn.execute(text("SELECT token FROM fee_private.intents WHERE token=:t FOR UPDATE"),{"t":i.token})
            future=pool.submit(call);time.sleep(.5)
        assert future.result()
    with db.connect() as conn:assert conn.execute(text("SELECT consumed_at IS NULL FROM fee_private.intents WHERE token=:t"),{"t":i.token}).scalar_one()


def test_near_expiry_scope_lock_rolls_back_consumption_and_reservation(db):
    import time
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    i=reserve(s,plan,c,p,today);authorize(db,i)
    with db.begin() as conn:
        conn.execute(text("UPDATE fee_private.intents SET expires_at=statement_timestamp()+interval '0.3 seconds' WHERE token=:t"),{"t":i.token})
    def call():
        try:invoke(db,ROLES[3],"SELECT fee_private.reserve_period(:t)",{"t":i.token});return False
        except DBAPIError:return True
    with ThreadPoolExecutor(1) as pool:
        with db.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s,0))"),{"s":s.key})
            future=pool.submit(call);time.sleep(.5)
        assert future.result()
    with db.connect() as conn:
        assert conn.execute(text("SELECT consumed_at IS NULL FROM fee_private.intents WHERE token=:t"),{"t":i.token}).scalar_one()
        assert conn.execute(text("SELECT count(*) FROM fee_private.periods")).scalar_one()==0


def test_invalid_payload_never_retained(db):
    s=scope(db);today,p,t,c,plan=snapshot(s)
    i=agreement_intent(s,t,expected_revision=0,evidence_hash="a"*64,**ARGS,confirmed=True)
    bad=replace(i,payload=dict(i.payload,evidence_hash="not a permitted digest"))
    with pytest.raises(DBAPIError):authorize(db,bad)
    with db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM fee_private.intents")).scalar_one()==0

def fresh_plan(s,p,t,c,today):
    return preview_batch(role="admin_general",allowed={RECEIVER},clients=[dict(cliente=RECEIVER,estado="Activo",fecha_inicio=p+"-01")],ledger=[],terms=[t],checks=[c],ipc=[],period=p,today=today,inventory_complete=True)

def refresh(s,plan,check,p,today,version=1,revision=1):
    return revalidation_intent(s,plan,check,[],period=p,agreement_revision=revision,expected_version=version,
        today=today,account_clear=True,**ARGS,confirmed=True)

def approve(s,plan,check,p,today,version=1,revision=1):
    return approval_intent(s,plan,check,period=p,agreement_revision=revision,expected_version=version,
        today=today,account_clear=True,**ARGS,confirmed=True)

def test_stale_day_requires_fresh_same_key_revalidation_then_new_approval(db):
    from datetime import timedelta
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    initial=reserve(s,plan,c,p,today);key=execute(db,initial,"reserve_period",ROLES[3])
    # Fixture only: represent a reservation from a previous ART day. No clock manipulation.
    yesterday=today-timedelta(days=1)
    with db.begin() as conn:
        conn.execute(text("UPDATE fee_private.periods SET check_date=:d WHERE period_key=:k"),{"d":yesterday,"k":key})
    with pytest.raises(DBAPIError):execute(db,approve(s,plan,c,p,today),"approve_period",ROLES[3])
    new_check=replace(c,reference="Consulta fresca exacta")
    new_plan=fresh_plan(s,p,t,new_check,today)
    assert execute(db,refresh(s,new_plan,new_check,p,today),"revalidate_period",ROLES[3])==2
    row=read_period(db,s,p);assert row["version"]==2 and row["plan_state"]=="planned" and not row["review_current"]
    with pytest.raises(DBAPIError):execute(db,approve(s,plan,c,p,today,version=2),"approve_period",ROLES[3])
    assert execute(db,approve(s,new_plan,new_check,p,today,version=2),"approve_period",ROLES[3])==3
    row=read_period(db,s,p);assert row["review_current"] and row["issue_state"]==row["send_state"]==row["payment_state"]=="unverified"
    with db.connect() as conn:
        assert conn.execute(text("SELECT count(*)=1 AND min(period_key)=:k FROM fee_private.periods"),{"k":key}).scalar_one()
        assert conn.execute(text("SELECT array_agg(kind ORDER BY version) FROM fee_private.events")).scalar_one()==["planned","revalidated","review_approved"]

def test_refresh_of_approved_plan_preserves_history_and_requires_reapproval(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    key=execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    execute(db,approve(s,plan,c,p,today),"approve_period",ROLES[3])
    earlier=read_period(db,s,p)
    new=replace(c,reference="Nueva consulta precisa");new_plan=fresh_plan(s,p,t,new,today)
    assert execute(db,refresh(s,new_plan,new,p,today,version=2),"revalidate_period",ROLES[3])==3
    row=read_period(db,s,p)
    assert row["plan_state"]=="planned" and not row["review_current"] and row["approved_at"]==earlier["approved_at"]
    with pytest.raises(DBAPIError):execute(db,approve(s,new_plan,new,p,today,version=2),"approve_period",ROLES[3])
    assert execute(db,approve(s,new_plan,new,p,today,version=3),"approve_period",ROLES[3])==4
    with db.connect() as conn:
        assert conn.execute(text("SELECT array_agg(kind ORDER BY version) FROM fee_private.events WHERE period_key=:k"),{"k":key}).scalar_one()==["planned","review_approved","revalidated","review_approved"]

def test_hold_and_changed_contract_cannot_refresh(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    new=replace(c,reference="Consulta fresca sin cambio contractual");new_plan=fresh_plan(s,p,t,new,today)
    execute(db,hold_intent(s,period=p,expected_version=1,check_state="declared_nc",check_hash="b"*64,today=today,**ARGS,confirmed=True),"hold_period",ROLES[3])
    with pytest.raises(DBAPIError):execute(db,refresh(s,new_plan,new,p,today,version=2),"revalidate_period",ROLES[3])
    assert read_period(db,s,p)["plan_state"]=="hold"
    agree(db,s,replace(t,base_amount="200000.00"),1)
    changed=fresh_plan(s,p,replace(t,base_amount="200000.00"),new,today)
    with pytest.raises(DBAPIError):execute(db,refresh(s,changed,new,p,today,version=2,revision=2),"revalidate_period",ROLES[3])
    assert read_period(db,s,p)["version"]==2

def test_refresh_changed_agreement_on_planned_stays_blocked(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    updated=replace(t,base_amount="200000.00");agree(db,s,updated,1)
    new=replace(c,reference="Consulta fresca");new_plan=fresh_plan(s,p,updated,new,today)
    with pytest.raises(DBAPIError):execute(db,refresh(s,new_plan,new,p,today,revision=2),"revalidate_period",ROLES[3])
    assert read_period(db,s,p)["version"]==1 and not read_period(db,s,p)["review_current"]

def test_refresh_same_key_concurrent_cas_and_wrong_roles(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    new=replace(c,reference="Consulta fresca concurrente");new_plan=fresh_plan(s,p,t,new,today)
    intents=[refresh(s,new_plan,new,p,today) for _ in range(2)]
    for i in intents:authorize(db,i)
    for role in (ROLES[1],ROLES[2],ROLES[4])+API:
        with pytest.raises(DBAPIError):invoke(db,role,"SELECT fee_private.revalidate_period(:t)",{"t":intents[0].token})
    def call(i):
        try:return invoke(db,ROLES[3],"SELECT fee_private.revalidate_period(:t)",{"t":i.token})
        except DBAPIError:return 0
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(call,intents))==[0,2]
    for i in intents:
        with pytest.raises(DBAPIError):invoke(db,ROLES[3],"SELECT fee_private.revalidate_period(:t)",{"t":i.token})
    assert read_period(db,s,p)["version"]==2

@pytest.mark.parametrize("field,value",[("check_state","uncertain"),("account_clear",False),("check_date","2000-01-01"),("amount","200000.00"),("scope_key","f"*64),("period","2000-01")])
def test_refresh_rejects_uncertainty_stale_and_wrong_scope(db,field,value):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    new=replace(c,reference="Consulta fresca");new_plan=fresh_plan(s,p,t,new,today)
    i=refresh(s,new_plan,new,p,today);i=replace(i,payload=dict(i.payload,**{field:value}))
    authorize(db,i)
    with pytest.raises(DBAPIError):invoke(db,ROLES[3],"SELECT fee_private.revalidate_period(:t)",{"t":i.token})
    assert read_period(db,s,p)["version"]==1
    with db.connect() as conn:assert conn.execute(text("SELECT consumed_at IS NULL FROM fee_private.intents WHERE token=:t"),{"t":i.token}).scalar_one()

def test_fresh_approval_check_and_expired_refresh_permit(db):
    from datetime import timedelta
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    with pytest.raises(DurableHold):approve(s,plan,replace(c,observed=today-timedelta(days=1)),p,today)
    with pytest.raises(DurableHold):approve(s,plan,replace(c,status="EMITIDA",proof="Original"),p,today)
    bad=approve(s,plan,c,p,today);bad=replace(bad,payload=dict(bad.payload,account_clear=False));authorize(db,bad)
    with pytest.raises(DBAPIError):invoke(db,ROLES[3],"SELECT fee_private.approve_period(:t)",{"t":bad.token})
    new=replace(c,reference="Consulta fresca permiso expirado");new_plan=fresh_plan(s,p,t,new,today)
    i=refresh(s,new_plan,new,p,today);authorize(db,i)
    with db.begin() as conn:
        conn.execute(text("UPDATE fee_private.intents SET created_at=statement_timestamp()-interval '4 minutes',expires_at=statement_timestamp()-interval '1 minute' WHERE token=:t"),{"t":i.token})
    with pytest.raises(DBAPIError):invoke(db,ROLES[3],"SELECT fee_private.revalidate_period(:t)",{"t":i.token})
    assert read_period(db,s,p)["version"]==1

def test_refresh_near_expiry_scope_lock_rolls_back_and_preserves_approval(db):
    import time
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    key=execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    execute(db,approve(s,plan,c,p,today),"approve_period",ROLES[3])
    new=replace(c,reference="Consulta nueva antes del bloqueo");new_plan=fresh_plan(s,p,t,new,today)
    i=refresh(s,new_plan,new,p,today,version=2);authorize(db,i)
    with db.begin() as conn:
        conn.execute(text("UPDATE fee_private.intents SET expires_at=statement_timestamp()+interval '0.3 seconds' WHERE token=:t"),{"t":i.token})
    def call():
        try:invoke(db,ROLES[3],"SELECT fee_private.revalidate_period(:t)",{"t":i.token});return False
        except DBAPIError:return True
    with ThreadPoolExecutor(1) as pool:
        with db.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s,0))"),{"s":s.key})
            future=pool.submit(call);time.sleep(.5)
        assert future.result()
    row=read_period(db,s,p);assert row["review_current"] and row["version"]==2 and row["plan_state"]=="review_approved"
    with db.connect() as conn:
        assert conn.execute(text("SELECT consumed_at IS NULL FROM fee_private.intents WHERE token=:t"),{"t":i.token}).scalar_one()
        assert conn.execute(text("SELECT count(*) FROM fee_private.events WHERE period_key=:k"),{"k":key}).scalar_one()==2

def test_identical_refresh_or_unmatched_fresh_approval_refused(db):
    s=scope(db);today,p,t,c,plan=snapshot(s);agree(db,s,t)
    execute(db,reserve(s,plan,c,p,today),"reserve_period",ROLES[3])
    with pytest.raises(DBAPIError):execute(db,refresh(s,plan,c,p,today),"revalidate_period",ROLES[3])
    new=replace(c,reference="Nueva evidencia sin revalidar")
    with pytest.raises(DBAPIError):execute(db,approve(s,plan,new,p,today),"approve_period",ROLES[3])
    assert read_period(db,s,p)["version"]==1 and not read_period(db,s,p)["review_current"]
