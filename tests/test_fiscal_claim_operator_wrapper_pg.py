"""Exact review-only wrapper against the existing disposable PostgreSQL service.

Never uses an application DSN, credentials, remote server, or production records.
The sibling postgres database belongs solely to the explicit fiscal_fixture CI
container; the exact approved wrapper is not changed to accept arbitrary DBs.
"""
import os
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import RaiseException
from psycopg.rows import dict_row
from sqlalchemy import create_engine

CANDIDATE = Path(__file__).parents[1] / "deploy/fiscal_claim_candidate"
PREFLIGHT = (CANDIDATE / "preflight_readonly.sql").read_text()
WRAPPER = (CANDIDATE / "install_review_only.sql").read_text()
NATIVE_DDL = (CANDIDATE / "claim_registry.sql").read_text()
DDL_BODY = NATIVE_DDL.split("BEGIN;\n", 1)[1].rsplit("COMMIT;", 1)[0]
BODY = WRAPPER.split("BEGIN;\n", 1)[1].rsplit("COMMIT;", 1)[0]
READ_QUERY = PREFLIGHT.split("SET LOCAL statement_timeout='5s';\n", 1)[1].rsplit("ROLLBACK;", 1)[0]
OWNER = "amhub_fiscal_draft_owner"
SCHEMA = "amhub_fiscal_draft_private"
MARKERS = ("clientes", "fiscal_clientes", "tareas", "fiscal_worker_events")


def test_wrapper_exact_native_body_and_no_activation():
    assert BODY.count(DDL_BODY) == 1
    assert "BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY;" in PREFLIGHT
    assert "pg_catalog.pg_event_trigger" in PREFLIGHT and "evtenabled<>'D'" in PREFLIGHT
    assert "draft_install_preflight_no_enabled_ddl_event_triggers" in BODY
    assert BODY.index("draft_install_preflight_no_enabled_ddl_event_triggers") < BODY.index("CREATE ROLE")
    assert BODY.count("CREATE ROLE") == 1
    assert BODY.count("GRANT CREATE ON DATABASE postgres TO amhub_fiscal_draft_owner;") == 1
    assert BODY.count("REVOKE CREATE ON DATABASE postgres FROM amhub_fiscal_draft_owner;") == 1
    assert "SET LOCAL ROLE amhub_fiscal_draft_owner;" in BODY
    assert "DROP SCHEMA" not in BODY and "DROP ROLE" not in BODY


def test_exact_operator_wrapper_disposable_postgres():
    port = os.getenv("AMHUB_TEST_FISCAL_POSTGRES_PORT", "")
    if not port:
        pytest.skip("Requires existing disposable fiscal_fixture PostgreSQL service.")
    assert port.isdecimal() and 1 <= int(port) <= 65535
    assert not any(k.startswith("PG") and v for k,v in os.environ.items())
    engine = create_engine(
        f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/postgres",
        hide_parameters=True,connect_args={"connect_timeout":5,"sslmode":"disable"},
    )
    synthetic = "claim_wrapper_fixture_" + uuid4().hex[:12]
    trigger = "claim_wrapper_guard_" + uuid4().hex[:12]
    setup = installed = trigger_created = False

    def preflight():
        with engine.begin() as db:
            db.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            db.exec_driver_sql("SET LOCAL search_path=pg_catalog, pg_temp")
            db.exec_driver_sql("SET LOCAL statement_timeout='5s'")
            # Exact static query contains literal SQL LIKE percent patterns;
            # send through native driver without SQLAlchemy's empty bind map.
            with db.connection.driver_connection.cursor(row_factory=dict_row) as cur:
                cur.execute(READ_QUERY, prepare=False)
                row=cur.fetchone()
                assert row is not None and cur.fetchone() is None
                return row

    def absent():
        with engine.connect() as db:
            assert db.exec_driver_sql(
                "SELECT to_regnamespace(%s) IS NULL,NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s)",
                (SCHEMA,OWNER)).one()==(True,True)

    def fail_exact(message):
        with pytest.raises(RaiseException) as caught:
            with engine.begin() as db:
                db.connection.driver_connection.execute(BODY,prepare=False)
        assert caught.value.sqlstate=="P0001"
        assert caught.value.diag.message_primary==message
        absent()

    class ForceRollback(Exception):
        pass

    try:
        with engine.begin() as db:
            # Do not proceed if this is anything other than the explicit fixture.
            assert db.exec_driver_sql(
                "SELECT current_database()='postgres',current_user='fiscal_fixture',"
                "(SELECT rolsuper FROM pg_roles WHERE rolname=current_user),"
                "EXISTS(SELECT 1 FROM pg_database d JOIN pg_roles r ON r.oid=d.datdba "
                "WHERE d.datname='fiscal_fixture' AND r.rolname='fiscal_fixture')"
            ).one()==(True,True,True,True)
            assert db.exec_driver_sql(
                "SELECT to_regnamespace(%s) IS NULL,NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s),"
                "NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='public' AND c.relname=ANY(%s))",
                (SCHEMA,OWNER,list(MARKERS))).one()==(True,True,True)
            assert db.exec_driver_sql(
                "SELECT NOT EXISTS(SELECT 1 FROM pg_event_trigger WHERE evtenabled<>'D' "
                "AND evtevent IN ('ddl_command_start','ddl_command_end','sql_drop','table_rewrite'))"
            ).scalar_one()
            for name in MARKERS:
                db.exec_driver_sql(f"CREATE TABLE public.{name}(fixture_only integer)")
            db.exec_driver_sql(f"CREATE SCHEMA {synthetic}")
            db.exec_driver_sql(f"CREATE SEQUENCE {synthetic}.synthetic_seq")
            db.exec_driver_sql(f"CREATE FUNCTION {synthetic}.sentinel_trigger() RETURNS event_trigger "
                               "LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'unexpected_ddl_event_trigger_fired'; END; $$")
            db.exec_driver_sql(f"CREATE FUNCTION {synthetic}.sentinel_definer() RETURNS integer "
                               "LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$ SELECT 1 $$")
        setup=True
        clean=preflight()
        assert clean and all(value is True for value in clean.values()), clean
        with engine.begin() as db:
            db.exec_driver_sql(f"CREATE EVENT TRIGGER {trigger} ON ddl_command_start "
                               f"EXECUTE FUNCTION {synthetic}.sentinel_trigger()")
        trigger_created=True
        assert preflight()["no_enabled_ddl_event_triggers"] is False
        fail_exact("draft_install_preflight_no_enabled_ddl_event_triggers")
        with engine.begin() as db:
            db.exec_driver_sql(f"DROP EVENT TRIGGER {trigger}")
        trigger_created=False

        with engine.begin() as db:
            db.exec_driver_sql(f"GRANT USAGE ON SEQUENCE {synthetic}.synthetic_seq TO PUBLIC")
        assert preflight()["no_unrelated_public_sequence_grants"] is False
        fail_exact("draft_install_preflight_no_unrelated_public_sequence_grants")
        with engine.begin() as db:
            db.exec_driver_sql(f"REVOKE USAGE ON SEQUENCE {synthetic}.synthetic_seq FROM PUBLIC")
            db.exec_driver_sql(f"GRANT USAGE ON SCHEMA {synthetic} TO PUBLIC")
        assert preflight()["no_public_callable_unrelated_definer"] is False
        fail_exact("draft_install_preflight_no_public_callable_unrelated_definer")
        with engine.begin() as db:
            db.exec_driver_sql(f"REVOKE USAGE ON SCHEMA {synthetic} FROM PUBLIC")
        assert all(value is True for value in preflight().values())

        # Complete full exact wrapper, but force transaction abort before commit:
        # both role and schema must disappear, as must temporary database CREATE.
        with pytest.raises(ForceRollback):
            with engine.begin() as db:
                db.connection.driver_connection.execute(BODY,prepare=False)
                assert db.exec_driver_sql("SELECT to_regnamespace(%s) IS NOT NULL",(SCHEMA,)).scalar_one()
                raise ForceRollback()
        absent()
        with engine.begin() as db:
            db.connection.driver_connection.execute(BODY,prepare=False)
        installed=True
        with engine.connect() as db:
            assert db.exec_driver_sql(
                "SELECT NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls AND NOT rolcreatedb "
                "AND NOT rolcreaterole AND NOT rolreplication, "
                "NOT has_database_privilege(r.oid,current_database(),'CREATE'),"
                "NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid) "
                "FROM pg_roles r WHERE r.rolname=%s",(OWNER,)).one()==(True,True,True)
            assert db.exec_driver_sql(f"SELECT (SELECT count(*) FROM {SCHEMA}.draft_claim),"
                                      f"(SELECT count(*) FROM {SCHEMA}.draft_event)").one()==(0,0)
            assert not db.exec_driver_sql(
                "SELECT has_sequence_privilege(%s,%s,'USAGE,SELECT,UPDATE')",
                (OWNER,f"{synthetic}.synthetic_seq")).scalar_one()
            assert not db.exec_driver_sql(
                "SELECT has_schema_privilege(%s,%s,'USAGE,CREATE')",(OWNER,synthetic)).scalar_one()
            for name in MARKERS:
                assert db.exec_driver_sql(f"SELECT count(*) FROM public.{name}").scalar_one()==0
                assert not db.exec_driver_sql(
                    "SELECT has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')",
                    (OWNER,f"public.{name}")).scalar_one()
        # Real wrapper successful run must not be repeatable, but no mutation on second call.
        with pytest.raises(RaiseException) as caught:
            with engine.begin() as db:
                db.connection.driver_connection.execute(BODY,prepare=False)
        assert caught.value.diag.message_primary=="draft_install_preflight_isolated_owner_absent"
    finally:
        # Fixture-only cleanup of exact objects known absent before this test.
        # No such cleanup/drop exists in the review-only production wrapper.
        if setup:
            with engine.begin() as db:
                if trigger_created:
                    db.exec_driver_sql(f"DROP EVENT TRIGGER {trigger}")
                if installed:
                    db.exec_driver_sql(f"DROP SCHEMA {SCHEMA} CASCADE")
                    db.exec_driver_sql(f"DROP ROLE {OWNER}")
                db.exec_driver_sql(f"DROP SCHEMA {synthetic} CASCADE")
                for name in MARKERS:
                    db.exec_driver_sql(f"DROP TABLE public.{name}")
        engine.dispose()
