"""Optional real PG17-only isolated managed shape, NEVER a live DB.

Run against a disposable cluster initialized with bootstrap supabase_admin
and a fresh database amhub_supabase_shape_fixture. This models externally
observed role/ACL metadata; it is not a provisioning script.
"""
import os
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from am_hub_fiscal_status_reader import PREFLIGHT, ROLE


def test_exact_managed_shape_rejects_every_unexpected_grant():
    port = os.getenv("AMHUB_TEST_FISCAL_MANAGED_PG17_PORT", "")
    if not port:
        pytest.skip("dedicated isolated fresh PG17 managed-shape fixture only")
    assert port.isdecimal() and 1024 <= int(port) <= 65535
    engine = create_engine(
        f"postgresql+psycopg://supabase_admin:fiscal_fixture@127.0.0.1:{port}/amhub_supabase_shape_fixture",
        hide_parameters=True,
    )
    def exec_sql(*statements):
        with engine.begin() as db:
            for statement in statements:
                db.exec_driver_sql(statement)
    def preflight():
        with engine.begin() as db:
            db.exec_driver_sql("SET LOCAL SESSION AUTHORIZATION " + ROLE)
            return db.execute(PREFLIGHT, {"role": ROLE}).scalar_one()

    try:
        # Separate explicit fixture, no existing application data/roles or
        # attempt to reuse the normal CI fixture or a remote connection.
        with engine.begin() as db:
            assert db.exec_driver_sql("SELECT current_database()='amhub_supabase_shape_fixture' AND current_user='supabase_admin' AND current_setting('server_version_num')::int BETWEEN 170000 AND 179999").scalar_one()
            assert db.exec_driver_sql("SELECT oid=10 AND rolsuper FROM pg_roles WHERE rolname=current_user").scalar_one()
            assert db.exec_driver_sql("SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname IN ('postgres','dashboard_user','anon','authenticated','service_role','outsider','amhub_fiscal_status_reader'))").scalar_one()
            assert db.exec_driver_sql("SELECT NOT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%%' AND c.relkind IN ('r','p','v','m','f','S'))").scalar_one()
        # Temporarily privileged creator only inside disposable fixture:
        # installing real extension as postgres produces exact observed owner.
        exec_sql(
            "CREATE ROLE postgres LOGIN SUPERUSER CREATEDB CREATEROLE REPLICATION BYPASSRLS",
            "CREATE ROLE dashboard_user NOLOGIN", "CREATE ROLE anon NOLOGIN",
            "CREATE ROLE authenticated NOLOGIN", "CREATE ROLE service_role NOLOGIN",
            "CREATE ROLE outsider NOLOGIN", "CREATE SCHEMA extensions AUTHORIZATION postgres",
            "SET LOCAL ROLE postgres",
            "CREATE EXTENSION pg_stat_statements WITH SCHEMA extensions VERSION '1.11'",
            "GRANT ALL ON ALL TABLES IN SCHEMA extensions TO postgres WITH GRANT OPTION",
            "GRANT ALL ON ALL TABLES IN SCHEMA extensions TO dashboard_user",
            "GRANT USAGE ON SCHEMA extensions TO anon,authenticated,service_role",
            "GRANT ALL ON SCHEMA extensions TO dashboard_user",
        )
        exec_sql("ALTER ROLE postgres NOSUPERUSER")
        exec_sql("SET LOCAL ROLE postgres", f"CREATE ROLE {ROLE} LOGIN NOINHERIT")
        exec_sql("CREATE TABLE public.fiscal_worker_events (id text)",
                 "ALTER TABLE public.fiscal_worker_events ENABLE ROW LEVEL SECURITY",
                 f"GRANT SELECT ON public.fiscal_worker_events TO {ROLE}")
        assert preflight() is True
        with engine.begin() as db:
            db.exec_driver_sql("SET LOCAL SESSION AUTHORIZATION "+ROLE)
            assert db.exec_driver_sql("SELECT NOT pg_has_role(current_user,'postgres','SET') AND NOT pg_has_role(current_user,'postgres','USAGE') AND NOT pg_has_role('postgres',current_user,'SET') AND NOT pg_has_role('postgres',current_user,'USAGE') AND NOT has_schema_privilege('extensions','USAGE')").scalar_one()
            assert db.exec_driver_sql("SELECT count(*)=4 FROM pg_roles a WHERE a.rolname IN ('anon','authenticated','service_role','dashboard_user') AND NOT pg_has_role(a.oid,(SELECT oid FROM pg_roles WHERE rolname=current_user),'MEMBER') AND NOT pg_has_role(a.oid,(SELECT oid FROM pg_roles WHERE rolname=current_user),'SET') AND NOT pg_has_role(a.oid,(SELECT oid FROM pg_roles WHERE rolname=current_user),'USAGE')").scalar_one()
            assert db.exec_driver_sql("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='extensions' AND c.relname IN ('pg_stat_statements','pg_stat_statements_info') AND has_table_privilege(c.oid,'SELECT')").scalar_one() == 2
        for name in ("pg_stat_statements", "pg_stat_statements_info"):
            with pytest.raises(DBAPIError) as exc, engine.begin() as db:
                db.exec_driver_sql("SET LOCAL SESSION AUTHORIZATION "+ROLE)
                db.exec_driver_sql("SELECT * FROM extensions."+name+" LIMIT 0")
            assert getattr(exc.value.orig, "sqlstate", None) == "42501"

        def rejects(changes, undo):
            exec_sql(*changes)
            assert preflight() is False, changes
            exec_sql(*undo)
            assert preflight() is True, undo

        rejects([f"GRANT USAGE ON SCHEMA extensions TO {ROLE}"],
                [f"REVOKE USAGE ON SCHEMA extensions FROM {ROLE}"])
        rejects(["GRANT USAGE ON SCHEMA extensions TO PUBLIC"],
                ["REVOKE USAGE ON SCHEMA extensions FROM PUBLIC"])
        rejects([f"GRANT {ROLE} TO outsider WITH ADMIN TRUE, INHERIT FALSE, SET FALSE"],
                [f"REVOKE {ROLE} FROM outsider"])
        for flag in ("SET", "INHERIT"):
            values = {"SET": "FALSE", "INHERIT": "FALSE"}
            values[flag] = "TRUE"
            rejects([f"GRANT {ROLE} TO postgres WITH ADMIN TRUE, INHERIT {values['INHERIT']}, SET {values['SET']}"],
                    [f"GRANT {ROLE} TO postgres WITH ADMIN TRUE, INHERIT FALSE, SET FALSE"])
        rejects(["SET LOCAL ROLE postgres", f"GRANT {ROLE} TO postgres WITH ADMIN FALSE, INHERIT FALSE, SET TRUE"],
                ["SET LOCAL ROLE postgres", f"REVOKE {ROLE} FROM postgres GRANTED BY postgres"])
        rejects([f"GRANT outsider TO {ROLE} WITH ADMIN FALSE, INHERIT FALSE, SET FALSE"],
                [f"REVOKE outsider FROM {ROLE}"])
        rejects(["SET LOCAL ROLE postgres", f"GRANT SELECT ON extensions.pg_stat_statements TO {ROLE}"],
                ["SET LOCAL ROLE postgres", f"REVOKE SELECT ON extensions.pg_stat_statements FROM {ROLE}"])
        rejects(["SET LOCAL ROLE postgres", "GRANT SELECT ON extensions.pg_stat_statements TO outsider"],
                ["SET LOCAL ROLE postgres", "REVOKE SELECT ON extensions.pg_stat_statements FROM outsider"])
        rejects(["SET LOCAL ROLE postgres", "REVOKE UPDATE ON extensions.pg_stat_statements FROM dashboard_user"],
                ["SET LOCAL ROLE postgres", "GRANT UPDATE ON extensions.pg_stat_statements TO dashboard_user"])
        rejects(["ALTER EXTENSION pg_stat_statements DROP VIEW extensions.pg_stat_statements"],
                ["ALTER EXTENSION pg_stat_statements ADD VIEW extensions.pg_stat_statements"])
        rejects(["CREATE VIEW extensions.other AS SELECT 1 AS id", "GRANT SELECT ON extensions.other TO PUBLIC"],
                ["DROP VIEW extensions.other"])
        rejects(["SET LOCAL ROLE postgres", "GRANT SELECT(userid) ON extensions.pg_stat_statements TO outsider"],
                ["SET LOCAL ROLE postgres", "REVOKE SELECT(userid) ON extensions.pg_stat_statements FROM outsider"])
        rejects(["ALTER VIEW extensions.pg_stat_statements OWNER TO supabase_admin"],
                ["ALTER VIEW extensions.pg_stat_statements OWNER TO postgres"])
    finally:
        engine.dispose()
        # Caller destroys the dedicated fixture cluster; no shared cleanup.
