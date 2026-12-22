"""Containment rehearsal on PostgreSQL with local synthetic roles only."""
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("anon", "authenticated", "service_role", "authenticator")


def apply(conn, name):
    for part in (ROOT / "deploy" / name).read_text().split(";"):
        stmt = "\n".join(l for l in part.splitlines() if not l.startswith("--")).strip()
        if stmt and stmt not in ("BEGIN", "COMMIT"):
            conn.execute(text(stmt))


def test_lockdown_hides_table_from_api_roles_and_keeps_tables_unchanged():
    port = os.environ.get("AMHUB_TEST_FISCAL_POSTGRES_PORT")
    if not port:
        pytest.skip("Requiere PostgreSQL efímero de CI.")
    assert port.isdecimal() and 1 <= int(port) <= 65535
    engine = create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fiscal_fixture")
    with engine.connect() as conn:
        trial = conn.begin()
        try:
            for role in ROLES:
                conn.exec_driver_sql("CREATE ROLE " + role + (" BYPASSRLS" if role == "service_role" else ""))
            conn.exec_driver_sql("GRANT anon, authenticated, service_role TO authenticator")
            conn.exec_driver_sql("CREATE TABLE fiscal_lockdown_task (state TEXT)")
            conn.exec_driver_sql("INSERT INTO fiscal_lockdown_task VALUES ('Pendiente')")
            apply(conn, "fiscal_worker_events.sql")
            conn.exec_driver_sql("GRANT ALL ON public.fiscal_worker_events TO anon, authenticated, service_role")
            conn.exec_driver_sql("GRANT SELECT (event_id) ON public.fiscal_worker_events TO PUBLIC")
            apply(conn, "fiscal_worker_events_lockdown.sql")
            apply(conn, "fiscal_worker_events_lockdown.sql")
            rls = conn.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid='public.fiscal_worker_events'::regclass"))
            assert rls.scalar_one() is True
            for role in ROLES:
                for privilege in ("SELECT","INSERT","UPDATE","DELETE"):
                    assert not conn.execute(text("""SELECT has_table_privilege(:role,
                      'public.fiscal_worker_events', :privilege)"""), dict(role=role, privilege=privilege)).scalar_one()
                assert not conn.execute(text("""SELECT has_any_column_privilege(:role,
                      'public.fiscal_worker_events','SELECT,INSERT,UPDATE,REFERENCES')"""),
                      dict(role=role)).scalar_one()
            assert conn.execute(text("SELECT state FROM fiscal_lockdown_task")).scalar_one() == "Pendiente"
        finally:
            trial.rollback()
