from dataclasses import replace
from datetime import datetime, timedelta, timezone
import copy
import hashlib
import json
from types import SimpleNamespace

import pytest
from am_hub_fiscal_operator_scope import SESSION, GRANT
from am_hub_fiscal_stage_ingest import (SESSION_KEY, SOURCE, _binding, _row,
    candidate, enabled, issue, commit)
from am_hub_fiscal_stage_key import stage_observations, stage_card_key
from am_hub_fiscal_progress import build_board
from am_hub_tax_calendar import encode_metadata

NOW = datetime(2027, 1, 1, 15, tzinfo=timezone.utc)
CLIENT = "Cuenta autorizada"
KEY = stage_card_key("profile", "card", "IVA", "MENSUAL","NACIONAL","2026-12")
ALLOWED = {CLIENT}


def snap():
    return dict(clients=[dict(cliente=CLIENT,estado="Activo")],
        profiles=[dict(id="profile",cliente=CLIENT,cuit="30123456781")],
        tasks=[dict(id="card",cliente=CLIENT,estado="Pendiente",
                    id_externo=encode_metadata(dict(impuesto="IVA",obligacion="MENSUAL",
                              jurisdiccion="NACIONAL",periodo="2026-12")))])


class Registry:
    def __init__(self): self.permit=None; self.closed=False; self.events=[]
    def issue_stage(self, actor, session, permit, binding):
        if self.permit or self.closed: raise PermissionError()
        self.permit=(permit,binding)
    def revoke(self,*_): self.closed=True
    def append(self, actor, session, intent, binding):
        if self.closed or self.permit!=(intent.permit,binding): raise PermissionError()
        self.closed=True
        self.events.append(_row(intent.key,intent.observed,intent.stage))
        return True


@pytest.fixture
def active(monkeypatch):
    monkeypatch.setenv("AMHUB_FISCAL_STATUS_LEDGER","1")
    monkeypatch.setenv("AMHUB_FISCAL_STAGE_INGEST","1")
    monkeypatch.setenv("AMHUB_FISCAL_STAGE_INGEST_KEY",KEY)
    registry=Registry()
    state={"auth":True,"logged_in":True,"role":"admin_general","username":"operator",
           SESSION:("operator","private-fixture-login",registry)}
    return state,registry


def auth(actor): return actor=="operator"


def authorize(state, *, stage="revision_requerida", inventory=None):
    issue(state,snapshot=inventory or snap(),allowed=ALLOWED,stage=stage,active_admin=auth,now=NOW)


def consume(state,reg,inventory=None,now=NOW+timedelta(seconds=1)):
    return commit(state,snapshot=inventory or snap(),allowed=ALLOWED,active_admin=auth,
                  append=reg.append,now=now)


def test_one_operator_hold_and_no_verified_stages(active):
    state,reg=active
    authorize(state)
    assert consume(state,reg) is True
    assert SESSION not in state and SESSION_KEY not in state and len(reg.events)==1
    row=reg.events[0]
    assert row["source"]==SOURCE and row["evidence"]=="" and row["operation"]=="read"
    rows,holds=build_board(snap(),role="admin_general",allowed=ALLOWED,
                          event_reader=lambda _:reg.events,now=NOW)
    assert not holds and rows[0]["Adquisición"]=="No verificado"
    for col in ["DDJJ/acuse","VEP","Pago","Borrador de aviso","Última observación"]:
        assert rows[0][col]=="No verificado"
    assert "declarada por operador" in rows[0]["Observación operadora"]
    assert "no acredita" in rows[0]["Bloqueo / próximo paso"]
    with pytest.raises(PermissionError): consume(state,reg)
    assert len(reg.events)==1


@pytest.mark.parametrize("stage",["evidencia_descargada","acuse_verificado","vep_verificado",
                                    "pago_verificado","presentacion_confirmada","borrador_verificado",""])
def test_no_untrusted_evidence_or_fiscal_actions(active,stage):
    state,reg=active
    with pytest.raises(PermissionError): authorize(state,stage=stage)
    assert not reg.events and reg.permit is None


@pytest.mark.parametrize("mutation",["wrong_role","old_export","alias","duplicate","missing_scope",
                                       "inactive","expired","stale_card","stale_account","replay"])
def test_fail_closed(active,mutation):
    state,reg=active; inventory=snap()
    if mutation=="wrong_role": state["role"]="contador"
    if mutation=="old_export": state[GRANT]=object()
    if mutation=="alias": inventory["tasks"].append(dict(inventory["tasks"][0],cliente=CLIENT.lower(),id="alias"))
    if mutation=="duplicate": inventory["tasks"].append(dict(inventory["tasks"][0],id="other"))
    if mutation=="missing_scope": inventory["tasks"]=[]
    if mutation=="inactive": inventory["clients"][0]["estado"]="Inactivo"
    if mutation in {"wrong_role","old_export","alias","duplicate","missing_scope","inactive"}:
        with pytest.raises(PermissionError): authorize(state,inventory=inventory)
    else:
        authorize(state)
        if mutation=="expired":
            with pytest.raises(PermissionError): consume(state,reg,now=NOW+timedelta(minutes=3))
        if mutation=="stale_card":
            inventory["tasks"][0]["descripcion"]="changed"
            with pytest.raises(PermissionError): consume(state,reg,inventory)
        if mutation=="stale_account":
            inventory["profiles"][0]["other"]="changed"
            with pytest.raises(PermissionError): consume(state,reg,inventory)
        if mutation=="replay":
            reg.closed=True
            with pytest.raises(PermissionError): consume(state,reg)
    assert not reg.events


def test_independent_flags_and_exact_key(active,monkeypatch):
    state,reg=active
    for name,value in (("AMHUB_FISCAL_STATUS_LEDGER","0"),("AMHUB_FISCAL_STAGE_INGEST","0"),
                       ("AMHUB_FISCAL_STAGE_INGEST_KEY","f"*64)):
        with monkeypatch.context() as m:
            m.setenv(name,value)
            with pytest.raises(PermissionError): authorize(state)
    assert not reg.events


def test_tampered_operator_event_never_verified(active):
    row=_row(KEY,NOW,"revision_requerida")
    row.update(operation="download",state="evidencia_descargada",evidence="a"*64)
    del row["event_id"];row["event_id"]=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
    got,reason=stage_observations([row],key=KEY,period="2026-12",now=NOW)
    assert not got and "inconsistente" in reason


def test_uncertain_append_closes_local_and_registry_session(active):
    state,reg=active;authorize(state)
    def uncertain(*args):
        reg.append(*args)
        raise TimeoutError()
    with pytest.raises(TimeoutError):
        commit(state,snapshot=snap(),allowed=ALLOWED,active_admin=auth,
            append=uncertain,now=NOW+timedelta(seconds=1))
    assert SESSION not in state and SESSION_KEY not in state and len(reg.events)==1
    with pytest.raises(PermissionError): consume(state,reg)


@pytest.mark.parametrize("managed", [False, True], ids=["clean-pg", "managed-pg17"])
def test_postgres_atomic_consume_and_append(monkeypatch, managed):
    """Only run against the CI's explicit ephemeral PostgreSQL fixture."""
    import os
    from pathlib import Path
    from sqlalchemy import create_engine, event, text
    from sqlalchemy.exc import DBAPIError
    from am_hub_fiscal_operator_pg import PostgresPermits, new_id
    from am_hub_fiscal_stage_ingest import append_hold
    port=os.getenv("AMHUB_TEST_FISCAL_MANAGED_STAGE_PG17_PORT" if managed else "AMHUB_TEST_FISCAL_POSTGRES_PORT","")
    if not port: pytest.skip("Requires isolated PostgreSQL fixture.")
    assert port.isdecimal() and 1024 <= int(port) <= 65535
    url=(f"postgresql+psycopg://supabase_admin:fiscal_fixture@127.0.0.1:{port}/amhub_managed_stage_fixture" if managed
         else f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fiscal_fixture")
    owner=create_engine(url,hide_parameters=True)
    root=Path(__file__).resolve().parents[1]
    if managed:
        # Fresh dedicated PG17 cluster only. No production connection or role
        # changes, and no reuse of the reader fixture or ordinary CI cluster.
        with owner.begin() as db:
            assert db.exec_driver_sql("SELECT current_database()='amhub_managed_stage_fixture' AND current_user='supabase_admin' AND current_setting('server_version_num')::int BETWEEN 170000 AND 179999").scalar_one()
            assert db.exec_driver_sql("SELECT oid=10 AND rolsuper FROM pg_roles WHERE rolname=current_user").scalar_one()
            assert db.exec_driver_sql("SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname IN ('postgres','dashboard_user','anon','authenticated','service_role','outsider','stage_ingest_registry_fixture','stage_ingest_append_fixture','stage_ingest_definer_fixture','stage_ingest_untrusted_fixture'))").scalar_one()
            assert db.exec_driver_sql("SELECT NOT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%%' AND c.relkind IN ('r','p','v','m','f','S'))").scalar_one()
            for statement in (
                "CREATE ROLE postgres LOGIN SUPERUSER CREATEDB CREATEROLE REPLICATION BYPASSRLS",
                "CREATE ROLE dashboard_user NOLOGIN", "CREATE ROLE anon NOLOGIN",
                "CREATE ROLE authenticated NOLOGIN", "CREATE ROLE service_role NOLOGIN",
                "CREATE ROLE outsider NOLOGIN", "CREATE SCHEMA extensions AUTHORIZATION postgres",
                "SET LOCAL ROLE postgres", "CREATE EXTENSION pg_stat_statements WITH SCHEMA extensions VERSION '1.11'",
                "GRANT ALL ON ALL TABLES IN SCHEMA extensions TO postgres WITH GRANT OPTION",
                "GRANT ALL ON ALL TABLES IN SCHEMA extensions TO dashboard_user",
                "GRANT USAGE ON SCHEMA extensions TO anon,authenticated,service_role",
                "GRANT ALL ON SCHEMA extensions TO dashboard_user",
            ): db.exec_driver_sql(statement)
        with owner.begin() as db:
            db.exec_driver_sql("ALTER ROLE postgres NOSUPERUSER")
            db.exec_driver_sql("SET LOCAL ROLE postgres")
            db.exec_driver_sql("CREATE ROLE stage_ingest_registry_fixture LOGIN NOINHERIT PASSWORD 'stage_synthetic_fixture'")
            db.exec_driver_sql("CREATE ROLE stage_ingest_append_fixture LOGIN NOINHERIT PASSWORD 'stage_synthetic_fixture'")
    with owner.begin() as db:
        assert db.exec_driver_sql("SELECT to_regnamespace('fiscal_operator_private') IS NULL").scalar_one()
        for path in ("deploy/fiscal_operator_permits.sql","deploy/fiscal_worker_events.sql",
                     "deploy/fiscal_stage_ingest_candidate.sql"):
            body=(root/path).read_text().split("BEGIN;\n",1)[1].rsplit("COMMIT;",1)[0]
            db.connection.driver_connection.execute(body,prepare=False)
        if not managed:
            db.exec_driver_sql("CREATE ROLE stage_ingest_registry_fixture NOLOGIN")
            db.exec_driver_sql("CREATE ROLE stage_ingest_append_fixture NOLOGIN")
        db.exec_driver_sql("CREATE ROLE stage_ingest_definer_fixture NOLOGIN NOBYPASSRLS")
        db.exec_driver_sql("CREATE ROLE stage_ingest_untrusted_fixture NOLOGIN")
        previous_rls = db.exec_driver_sql("SELECT relrowsecurity FROM pg_class WHERE oid='public.fiscal_worker_events'::regclass").scalar_one()
        # The real proposed owner must not rely on the test migration owner's
        # superuser bypass. Rehearse exact underlying privileges and RLS.
        db.exec_driver_sql("ALTER FUNCTION fiscal_stage_private.append_hold(text,text,text,text,text,text,text,text,text,text) OWNER TO stage_ingest_definer_fixture")
        db.exec_driver_sql("GRANT USAGE ON SCHEMA fiscal_stage_private, fiscal_operator_private TO stage_ingest_definer_fixture")
        db.exec_driver_sql("GRANT EXECUTE ON FUNCTION fiscal_operator_private.transition(text,text,text,text,text) TO stage_ingest_definer_fixture")
        db.exec_driver_sql("GRANT INSERT ON public.fiscal_worker_events TO stage_ingest_definer_fixture")
        db.exec_driver_sql("GRANT SELECT (event_id) ON public.fiscal_worker_events TO stage_ingest_definer_fixture")
        db.exec_driver_sql("ALTER TABLE public.fiscal_worker_events ENABLE ROW LEVEL SECURITY")
        db.exec_driver_sql("""CREATE POLICY stage_ingest_fixture_insert ON public.fiscal_worker_events
            FOR INSERT TO stage_ingest_definer_fixture WITH CHECK (source='authorized_operator'
            AND operation='read' AND state IN ('revision_requerida','sesion_pausada') AND evidence='')""")
        db.exec_driver_sql("""CREATE POLICY stage_ingest_fixture_select ON public.fiscal_worker_events
            FOR SELECT TO stage_ingest_definer_fixture USING (source='authorized_operator')""")
        assert db.exec_driver_sql("""SELECT NOT has_schema_privilege('stage_ingest_untrusted_fixture','fiscal_stage_private','USAGE'),
            NOT has_function_privilege('stage_ingest_untrusted_fixture','fiscal_stage_private.append_hold(text,text,text,text,text,text,text,text,text,text)','EXECUTE')
        """).one()==(True,True)
        db.exec_driver_sql("GRANT USAGE ON SCHEMA fiscal_operator_private TO stage_ingest_registry_fixture")
        db.exec_driver_sql("GRANT EXECUTE ON FUNCTION fiscal_operator_private.transition(text,text,text,text,text) TO stage_ingest_registry_fixture")
        db.exec_driver_sql("GRANT USAGE ON SCHEMA fiscal_stage_private TO stage_ingest_append_fixture")
        db.exec_driver_sql("GRANT EXECUTE ON FUNCTION fiscal_stage_private.append_hold(text,text,text,text,text,text,text,text,text,text) TO stage_ingest_append_fixture")
    def role(name):
        if managed and name in ("stage_ingest_registry_fixture","stage_ingest_append_fixture"):
            # This branch uses a genuine isolated role login, not SET ROLE on
            # a superuser session. Password is synthetic fixture-only.
            return create_engine(f"postgresql+psycopg://{name}:stage_synthetic_fixture@127.0.0.1:{port}/amhub_managed_stage_fixture",hide_parameters=True)
        engine=create_engine(url,hide_parameters=True)
        @event.listens_for(engine,"begin")
        def use_role(db): db.exec_driver_sql("SET LOCAL ROLE "+name)
        return engine
    registry_engine=role("stage_ingest_registry_fixture")
    writer=role("stage_ingest_append_fixture")
    try:
        registry=PostgresPermits(lambda:registry_engine)
        actor,session="stage-fixture",new_id()
        registry.start(actor,session)
        state={"auth":True,"logged_in":True,"role":"admin_general","username":actor,
               SESSION:(actor,session,registry)}
        now=datetime.now(timezone.utc)
        # Use a closed period independent of CI runtime date.
        inventory=snap(); inventory["tasks"][0]["id_externo"]=encode_metadata(dict(
            impuesto="IVA",obligacion="MENSUAL",jurisdiccion="NACIONAL",periodo="2025-01"))
        key=stage_card_key("profile","card","IVA","MENSUAL","NACIONAL","2025-01")
        monkeypatch.setenv("AMHUB_FISCAL_STATUS_LEDGER","1")
        monkeypatch.setenv("AMHUB_FISCAL_STAGE_INGEST","1")
        monkeypatch.setenv("AMHUB_FISCAL_STAGE_INGEST_KEY",key)
        issue(state,snapshot=inventory,allowed=ALLOWED,stage="revision_requerida",active_admin=lambda _:True,now=now)
        intent=state[SESSION_KEY];binding=_binding(session,intent)
        if managed:
            # The real preflight must reject drift before reaching the one
            # permitted append. Restoring each grant must leave the same
            # lease usable; no test creates a real customer or evidence.
            writer_role="stage_ingest_append_fixture"
            def mutate(statements):
                with owner.begin() as db:
                    for q in statements: db.exec_driver_sql(q)
            def rejects(changes, undo):
                mutate(changes)
                try:
                    with pytest.raises(PermissionError,match="El rol del registro no está acotado"):
                        append_hold(writer,actor,session,intent,binding)
                finally: mutate(undo)
            with writer.connect() as db:
                assert db.exec_driver_sql("SELECT current_user=session_user AND NOT has_schema_privilege('extensions','USAGE')").scalar_one()
            for view in ("pg_stat_statements","pg_stat_statements_info"):
                with pytest.raises(DBAPIError) as exc,writer.begin() as db:
                    db.exec_driver_sql("SELECT * FROM extensions."+view+" LIMIT 0")
                assert getattr(exc.value.orig,"sqlstate",None)=="42501"
            rejects([f"GRANT USAGE ON SCHEMA extensions TO {writer_role}"],
                    [f"REVOKE USAGE ON SCHEMA extensions FROM {writer_role}"])
            rejects(["GRANT USAGE ON SCHEMA extensions TO PUBLIC"],
                    ["REVOKE USAGE ON SCHEMA extensions FROM PUBLIC"])
            rejects([f"GRANT dashboard_user TO {writer_role} WITH ADMIN FALSE, INHERIT FALSE, SET TRUE"],
                    [f"REVOKE dashboard_user FROM {writer_role}"])
            rejects([f"GRANT {writer_role} TO outsider WITH ADMIN TRUE, INHERIT FALSE, SET FALSE"],
                    [f"REVOKE {writer_role} FROM outsider"])
            rejects([f"GRANT {writer_role} TO postgres WITH ADMIN TRUE, INHERIT FALSE, SET TRUE"],
                    [f"GRANT {writer_role} TO postgres WITH ADMIN TRUE, INHERIT FALSE, SET FALSE"])
            rejects(["SET LOCAL ROLE postgres",f"GRANT SELECT ON extensions.pg_stat_statements TO {writer_role}"],
                    ["SET LOCAL ROLE postgres",f"REVOKE SELECT ON extensions.pg_stat_statements FROM {writer_role}"])
            rejects(["CREATE VIEW extensions.other AS SELECT 1 AS id","GRANT SELECT ON extensions.other TO PUBLIC"],
                    ["DROP VIEW extensions.other"])
            rejects(["SET LOCAL ROLE postgres","GRANT SELECT(userid) ON extensions.pg_stat_statements TO outsider"],
                    ["SET LOCAL ROLE postgres","REVOKE SELECT(userid) ON extensions.pg_stat_statements FROM outsider"])
            rejects([f"GRANT SELECT ON public.fiscal_worker_events TO {writer_role}"],
                    [f"REVOKE SELECT ON public.fiscal_worker_events FROM {writer_role}"])
            rejects([f"GRANT INSERT ON public.fiscal_worker_events TO {writer_role}"],
                    [f"REVOKE INSERT ON public.fiscal_worker_events FROM {writer_role}"])
            rejects([f"GRANT EXECUTE ON FUNCTION fiscal_operator_private.transition(text,text,text,text,text) TO {writer_role}"],
                    [f"REVOKE EXECUTE ON FUNCTION fiscal_operator_private.transition(text,text,text,text,text) FROM {writer_role}"])
        with pytest.raises(PermissionError):
            append_hold(writer,actor,session,replace(intent,stage="sesion_pausada"),binding)
        assert commit(state,snapshot=inventory,allowed=ALLOWED,active_admin=lambda _:True,
                      append=lambda *args:append_hold(writer,*args),now=datetime.now(timezone.utc))
        with pytest.raises(PermissionError): append_hold(writer,actor,session,intent,binding)
        with owner.connect() as db:
            rows=db.execute(text("SELECT operation,state,evidence,source FROM fiscal_worker_events WHERE obligation=:key"),{"key":key}).all()
            assert rows==[("read","revision_requerida","","authorized_operator")]
        with pytest.raises(DBAPIError),writer.begin() as db:
            db.exec_driver_sql("DELETE FROM fiscal_worker_events")
        with pytest.raises(DBAPIError),writer.begin() as db:
            db.exec_driver_sql("SELECT * FROM fiscal_worker_events")
        with pytest.raises(DBAPIError),registry_engine.begin() as db:
            db.exec_driver_sql("SELECT fiscal_stage_private.append_hold(NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL)")
        definer=role("stage_ingest_definer_fixture")
        with pytest.raises(DBAPIError),definer.begin() as db:
            db.exec_driver_sql("UPDATE fiscal_worker_events SET state='pago_verificado'")
        with pytest.raises(DBAPIError),writer.begin() as db:
            db.exec_driver_sql("SELECT * FROM fiscal_operator_private.lease")
    finally:
        registry_engine.dispose(); writer.dispose()
        with owner.begin() as db:
            db.exec_driver_sql("DELETE FROM fiscal_worker_events WHERE source='authorized_operator'")
            db.exec_driver_sql("DROP SCHEMA fiscal_stage_private CASCADE")
            db.exec_driver_sql("DROP SCHEMA fiscal_operator_private CASCADE")
            db.exec_driver_sql("DROP POLICY stage_ingest_fixture_insert ON public.fiscal_worker_events")
            db.exec_driver_sql("DROP POLICY stage_ingest_fixture_select ON public.fiscal_worker_events")
            if not previous_rls:
                db.exec_driver_sql("ALTER TABLE public.fiscal_worker_events DISABLE ROW LEVEL SECURITY")
            db.exec_driver_sql("REVOKE INSERT ON public.fiscal_worker_events FROM stage_ingest_definer_fixture")
            db.exec_driver_sql("REVOKE SELECT (event_id) ON public.fiscal_worker_events FROM stage_ingest_definer_fixture")
            for name in ("stage_ingest_registry_fixture","stage_ingest_append_fixture","stage_ingest_definer_fixture","stage_ingest_untrusted_fixture"):
                db.exec_driver_sql("DROP ROLE "+name)
