"""Exact, optional PostgreSQL fixture integration. Never use an app DB/DSN."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import RaiseException
from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError, IntegrityError

from am_hub_fiscal_claim_catalog import CATALOG_SQL, assess_metadata

DDL = (Path(__file__).parents[1] / "deploy/fiscal_claim_candidate/claim_registry.sql").read_text()
BODY = DDL.split("BEGIN;\n", 1)[1].rsplit("COMMIT;", 1)[0]
SCHEMA = "amhub_fiscal_draft_private"
OWNER = "amhub_fiscal_draft_owner"
PIN = tuple(c * 64 for c in "abcd")
PROOF = "e" * 64


def test_exact_candidate_postgresql_disposable_fixture():
    port = os.getenv("AMHUB_TEST_FISCAL_POSTGRES_PORT", "")
    if not port:
        pytest.skip("Requires the existing disposable fiscal_fixture PostgreSQL service.")
    assert port.isdecimal() and 1 <= int(port) <= 65535
    assert not any(k.startswith("PG") and v for k,v in os.environ.items()), "Ambient libpq config forbidden."
    engine = create_engine(
        f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fiscal_fixture",
        hide_parameters=True, connect_args={"connect_timeout": 5, "sslmode": "disable"},
    )
    suffix = uuid4().hex[:12]
    outsider = "claim_fixture_" + suffix
    unrelated = "claim_unrelated_" + suffix
    setup_done = False
    schema_created = False

    def apply_under(role=None):
        with engine.begin() as db:
            if role:
                db.exec_driver_sql(f"SET LOCAL ROLE {role}")
            db.connection.driver_connection.execute(BODY, prepare=False)

    def schema_absent():
        with engine.connect() as db:
            return db.exec_driver_sql("SELECT to_regnamespace(%s) IS NULL",(SCHEMA,)).scalar_one()

    def error_exact(expected, role=None):
        # The exact multi-statement DDL is sent through psycopg's native
        # driver connection, not SQLAlchemy's wrapped exec_driver_sql.
        with pytest.raises(RaiseException) as caught:
            apply_under(role)
        assert caught.value.sqlstate == "P0001"
        assert caught.value.diag.message_primary == expected
        assert schema_absent(), "DDL transaction must leave no objects after rejection."

    def call(function, *args):
        assert function in {"reserve", "mark_uncertain", "verify_exact"}
        # owner only in exact synthetic fixture; no runtime grants to the candidate.
        with engine.begin() as db:
            db.exec_driver_sql(f"SET LOCAL ROLE {OWNER}")
            marks = ",".join(["%s"] * len(args))
            result = db.exec_driver_sql(f"SELECT {SCHEMA}.{function}({marks})", args).scalar_one()
        # Do not return a new-reservation result until COMMIT has succeeded.
        return result

    def catalog():
        # No schema usage, no table SELECT and no function execution needed.
        with engine.begin() as db:
            db.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            db.exec_driver_sql("SET LOCAL search_path = pg_catalog, pg_temp")
            db.exec_driver_sql(f"SET LOCAL ROLE {outsider}")
            result = db.exec_driver_sql(CATALOG_SQL).mappings().one()
            return assess_metadata(dict(result))

    def row(key):
        with engine.connect() as db:
            return db.exec_driver_sql(f"SELECT state,message_id,readback_digest FROM "
                                      f"{SCHEMA}.draft_claim WHERE obligation=%s", (key,)).one()

    def events(key):
        with engine.connect() as db:
            return db.exec_driver_sql(f"SELECT event_no,event FROM {SCHEMA}.draft_event "
                                      "WHERE obligation=%s ORDER BY event_no", (key,)).all()

    try:
        with engine.begin() as db:
            assert db.exec_driver_sql(
                "SELECT current_database()='fiscal_fixture',current_user='fiscal_fixture',"
                "(SELECT rolsuper FROM pg_roles WHERE rolname=current_user)").one() == (True,True,True)
            assert db.exec_driver_sql("SELECT to_regnamespace(%s) IS NULL",(SCHEMA,)).scalar_one()
            assert db.exec_driver_sql("SELECT NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN (%s,%s))",
                                      (OWNER,outsider)).scalar_one()
            db.exec_driver_sql(f"CREATE ROLE {OWNER} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION")
            db.exec_driver_sql(f"CREATE ROLE {outsider} NOLOGIN")
            # Temporary CREATE in the *synthetic* database for owner to install the exact DDL.
            db.exec_driver_sql(f"GRANT CREATE ON DATABASE fiscal_fixture TO {OWNER}")
            db.exec_driver_sql(f"CREATE SCHEMA {unrelated}")
            db.exec_driver_sql(f"CREATE TABLE {unrelated}.demo (item integer)")
        setup_done = True

        assert catalog()["state"] == "hold_no_private_claim_registry"
        error_exact("draft_claim_owner_not_isolated")  # fixture superuser isn't the dedicated owner
        with engine.begin() as db:
            db.exec_driver_sql(f"ALTER ROLE {OWNER} LOGIN")
        error_exact("draft_claim_owner_not_isolated",OWNER)
        with engine.begin() as db:
            db.exec_driver_sql(f"ALTER ROLE {OWNER} NOLOGIN")
            db.exec_driver_sql(f"GRANT {OWNER} TO {outsider}")
        error_exact("draft_claim_owner_not_isolated",OWNER)
        with engine.begin() as db:
            db.exec_driver_sql(f"REVOKE {OWNER} FROM {outsider}")
            db.exec_driver_sql(f"GRANT {outsider} TO {OWNER}")
        error_exact("draft_claim_owner_not_isolated",OWNER)
        with engine.begin() as db:
            db.exec_driver_sql(f"REVOKE {outsider} FROM {OWNER}")
            db.exec_driver_sql(f"GRANT USAGE ON SCHEMA {unrelated} TO {OWNER}")
            db.exec_driver_sql(f"GRANT SELECT ON {unrelated}.demo TO {OWNER}")
        error_exact("draft_claim_owner_unrelated_table_access",OWNER)
        with engine.begin() as db:
            db.exec_driver_sql(f"REVOKE SELECT ON {unrelated}.demo FROM {OWNER}")
            db.exec_driver_sql(f"GRANT SELECT(item) ON {unrelated}.demo TO {OWNER}")
        error_exact("draft_claim_owner_unrelated_table_access",OWNER)
        with engine.begin() as db:
            db.exec_driver_sql(f"REVOKE SELECT(item) ON {unrelated}.demo FROM {OWNER}")
            db.exec_driver_sql(f"REVOKE USAGE ON SCHEMA {unrelated} FROM {OWNER}")
            db.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} GRANT EXECUTE ON FUNCTIONS TO {outsider}")
        error_exact("draft_claim_unexpected_acl",OWNER)
        with engine.begin() as db:
            db.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} REVOKE EXECUTE ON FUNCTIONS FROM {outsider}")
            db.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} GRANT SELECT ON TABLES TO {outsider}")
        error_exact("draft_claim_unexpected_acl",OWNER)
        with engine.begin() as db:
            db.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} REVOKE SELECT ON TABLES FROM {outsider}")
        apply_under(OWNER)
        schema_created = True
        with engine.begin() as db:
            db.exec_driver_sql(f"REVOKE CREATE ON DATABASE fiscal_fixture FROM {OWNER}")
            assert db.exec_driver_sql(
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "JOIN pg_roles r ON r.oid=c.relowner WHERE n.nspname=%s AND c.relkind='r' "
                "AND c.relrowsecurity AND r.rolname=%s", (SCHEMA,OWNER)).scalar_one() == 2
            assert db.exec_driver_sql(
                "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
                "JOIN pg_roles r ON r.oid=p.proowner WHERE n.nspname=%s AND p.prosecdef "
                "AND p.proconfig=ARRAY['search_path=pg_catalog'] AND r.rolname=%s",
                (SCHEMA,OWNER)).scalar_one() == 3
            assert db.exec_driver_sql("SELECT has_schema_privilege(%s,%s,'USAGE'),"
                                      "has_table_privilege(%s,%s,'SELECT,UPDATE,DELETE,INSERT,TRUNCATE'),"
                                      "has_function_privilege(%s,%s,'EXECUTE')",
                                      (outsider,SCHEMA,outsider,f"{SCHEMA}.draft_claim",outsider,
                                       f"{SCHEMA}.reserve(text,text,text,text)")).one() == (False,False,False)
        shape = catalog()
        assert shape["state"] == "metadata_shape_only_review_required"
        assert not shape["writer_ready"] and not shape["writer_authorized"]
        with engine.begin() as db:
            db.exec_driver_sql(f"GRANT SELECT(message_id) ON {SCHEMA}.draft_claim TO {outsider}")
        assert catalog()["state"] == "hold_private_claim_shape_or_permissions"
        with engine.begin() as db:
            db.exec_driver_sql(f"REVOKE SELECT(message_id) ON {SCHEMA}.draft_claim FROM {outsider}")
        with pytest.raises(DBAPIError):
            with engine.begin() as db:
                db.exec_driver_sql(f"SET LOCAL ROLE {outsider}")
                db.exec_driver_sql(f"SELECT {SCHEMA}.reserve(%s,%s,%s,%s)", PIN)
        with pytest.raises(DBAPIError):
            with engine.begin() as db:
                db.exec_driver_sql(f"SET LOCAL ROLE {outsider}")
                db.exec_driver_sql(f"SELECT * FROM {SCHEMA}.draft_claim")
        # Even a test role given only schema usage cannot execute a raw function.
        with engine.begin() as db:
            db.exec_driver_sql(f"GRANT USAGE ON SCHEMA {SCHEMA} TO {outsider}")
        with pytest.raises(DBAPIError):
            with engine.begin() as db:
                db.exec_driver_sql(f"SET LOCAL ROLE {outsider}")
                db.exec_driver_sql(f"SELECT {SCHEMA}.reserve(%s,%s,%s,%s)", PIN)
        with engine.begin() as db:
            db.exec_driver_sql(f"REVOKE USAGE ON SCHEMA {SCHEMA} FROM {outsider}")

        with ThreadPoolExecutor(2) as pool:
            answers=list(pool.map(lambda _:call("reserve",*PIN),range(2)))
        assert sorted(answers)==["create_once_after_commit","reconcile_only"]
        assert row(PIN[0])==("pending",None,None)
        # Re-open connection/pool as after worker crash before external POST.
        engine.dispose()
        assert call("reserve",*PIN)=="reconcile_only"
        for i in (1,2,3):
            changed=list(PIN);changed[i]="f"*64
            assert call("reserve",*changed)=="conflict"
            assert call("mark_uncertain",*changed,"123") is False
        assert call("mark_uncertain",*PIN,None) is True
        with ThreadPoolExecutor(2) as pool:
            answers=list(pool.map(lambda mid:call("mark_uncertain",*PIN,mid),("123","456")))
        assert sorted(answers)==[False,True]
        winner=row(PIN[0])[1]
        assert call("verify_exact",*PIN,"456" if winner=="123" else "123",PROOF) is False
        assert call("verify_exact",*PIN,winner,PROOF) is True
        assert call("verify_exact",*PIN,winner,PROOF) is False
        assert call("mark_uncertain",*PIN,None) is False
        assert call("reserve",*PIN)=="reconcile_only"
        assert row(PIN[0])==("verified",winner,PROOF)
        assert events(PIN[0])==[(1,"reserved"),(2,"uncertain"),(3,"identifier_pinned"),(4,"verified")]

        other=("f"*64,*PIN[1:])
        assert call("reserve",*other)=="create_once_after_commit"
        with pytest.raises(IntegrityError):
            call("mark_uncertain",*other,winner)
        assert row(other[0])==("pending",None,None)
        assert events(other[0])==[(1,"reserved")]
        assert call("reserve",*other)=="reconcile_only"

        # Force an audit collision in the disposable fixture only; update and
        # audit must roll back together, and the unresolved claim cannot re-create.
        with engine.begin() as db:
            db.exec_driver_sql(f"INSERT INTO {SCHEMA}.draft_event(obligation,event_no,event) "
                               "VALUES(%s,2,'uncertain')",(other[0],))
        with pytest.raises(IntegrityError):
            call("mark_uncertain",*other,"789")
        assert row(other[0])==("pending",None,None)
        assert call("reserve",*other)=="reconcile_only"
    finally:
        # Only remove objects whose exact absence and successful fixture creation
        # were verified in this test. No production rollback/delete behavior.
        if setup_done:
            with engine.begin() as db:
                if schema_created:
                    db.exec_driver_sql(f"DROP SCHEMA {SCHEMA} CASCADE")
                db.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} REVOKE EXECUTE ON FUNCTIONS FROM {outsider}")
                db.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} REVOKE SELECT ON TABLES FROM {outsider}")
                db.exec_driver_sql(f"REVOKE {OWNER} FROM {outsider}")
                db.exec_driver_sql(f"REVOKE {outsider} FROM {OWNER}")
                db.exec_driver_sql(f"REVOKE CREATE ON DATABASE fiscal_fixture FROM {OWNER}")
                db.exec_driver_sql(f"DROP SCHEMA {unrelated} CASCADE")
                db.exec_driver_sql(f"DROP ROLE {outsider}")
                db.exec_driver_sql(f"DROP ROLE {OWNER}")
        engine.dispose()
