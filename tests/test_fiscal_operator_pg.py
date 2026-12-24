from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import os

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError

from am_hub_fiscal_operator_pg import PostgresPermits, new_id
from am_hub_fiscal_operator_scope import Grant


def test_shared_lease_is_private_single_use_revocable_and_durable(caplog):
    port = os.getenv("AMHUB_TEST_FISCAL_POSTGRES_PORT", "")
    if not port:
        pytest.skip("Requiere PostgreSQL efímero.")
    assert port.isdecimal() and 1 <= int(port) <= 65535
    url = f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fiscal_fixture"
    owner = create_engine(url, hide_parameters=True)
    with owner.begin() as db:
        assert db.exec_driver_sql("SELECT to_regnamespace('fiscal_operator_private') IS NULL").scalar_one()
        migration = (Path(__file__).resolve().parents[1]/"deploy/fiscal_operator_permits.sql").read_text()
        for _ in range(2):
            body = migration.split("BEGIN;\n", 1)[1].rsplit("COMMIT;", 1)[0]
            db.connection.driver_connection.execute(body, prepare=False)
        db.exec_driver_sql("CREATE ROLE fiscal_operator_runtime_fixture NOLOGIN")
        db.exec_driver_sql("CREATE ROLE fiscal_operator_api_fixture NOLOGIN")
        db.exec_driver_sql("GRANT USAGE ON SCHEMA fiscal_operator_private TO fiscal_operator_runtime_fixture")
        db.exec_driver_sql("GRANT EXECUTE ON FUNCTION fiscal_operator_private.transition(text,text,text,text,text) TO fiscal_operator_runtime_fixture")
        assert db.exec_driver_sql("""SELECT relrowsecurity, NOT has_schema_privilege(
            'fiscal_operator_api_fixture', 'fiscal_operator_private', 'USAGE'),
            NOT has_function_privilege('fiscal_operator_api_fixture',
            'fiscal_operator_private.transition(text,text,text,text,text)', 'EXECUTE')
            FROM pg_class WHERE oid='fiscal_operator_private.lease'::regclass""").one() == (True, True, True)

    def make_runtime():
        engine = create_engine(url, hide_parameters=True)
        @event.listens_for(engine, "begin")
        def scoped_role(db):
            db.exec_driver_sql("SET LOCAL ROLE fiscal_operator_runtime_fixture")
        return engine

    first, second = make_runtime(), make_runtime()
    left, right = PostgresPermits(lambda: first), PostgresPermits(lambda: second)
    actor, session, other = "operator-fixture", new_id(), new_id()
    grant = Grant(new_id(), "demo-card", "demo-revision", "demo-profile")
    with pytest.raises(PermissionError):
        PostgresPermits(lambda: owner).start(actor, session)
    left.start(actor, session)
    with ThreadPoolExecutor(2) as pool:
        def issue(store):
            try:
                store.issue(actor, session, grant)
                return True
            except PermissionError:
                return False
        assert sorted(pool.map(issue, (left,right))) == [False,True]
    assert right.current(actor, session, grant)
    first.dispose()
    restarted = make_runtime()
    left = PostgresPermits(lambda: restarted)
    assert left.current(actor, session, grant)
    def offline():
        raise ConnectionError("fixture unavailable")
    broken = create_engine(url, creator=offline)
    with pytest.raises(ConnectionError):
        PostgresPermits(lambda: broken).consume(actor,session,grant)
    assert right.current(actor,session,grant)
    for a, s, g in [(actor, other, grant), ("other", session, grant),
                    (actor, session, replace(grant,pin="other-card")),
                    (actor, session, replace(grant,revision="other-period")),
                    (actor, session, replace(grant,account_snapshot="other-profile"))]:
        with pytest.raises(PermissionError):
            right.consume(a,s,g)
    with ThreadPoolExecutor(2) as pool:
        def consume(store):
            try:
                store.consume(actor,session,grant)
                return True
            except PermissionError:
                return False
        assert sorted(pool.map(consume, (left,right))) == [False,True]
    with pytest.raises(PermissionError):
        left.start(actor, session)
    assert not right.current(actor,session,grant)
    left.start(actor,other)
    with pytest.raises(DBAPIError):
        left.issue(actor,other,grant)
    grant = replace(grant,id=new_id())
    left.issue(actor,other,grant)
    right.revoke(actor,other)
    assert not left.current(actor,other,grant)
    third = new_id()
    right.start(actor,third)
    grant = replace(grant,id=new_id())
    right.issue(actor,third,grant)
    with owner.begin() as db:
        db.execute(text("UPDATE fiscal_operator_private.lease SET expires_at=clock_timestamp() "
                        "WHERE permit=:permit"), {"permit":grant.id})
    with pytest.raises(PermissionError):
        left.consume(actor,third,grant)
    fourth, fifth = new_id(), new_id()
    left.start(actor,fourth)
    right.start(actor,fifth)
    with pytest.raises(PermissionError):
        left.issue(actor,fourth,grant)
    left.issue(actor,fifth,replace(grant,id=new_id()))
    live = replace(grant,id=new_id())
    sixth = new_id()
    left.start(actor,sixth)
    right.issue(actor,sixth,live)
    def revoke():
        right.revoke(actor,sixth)
    def competing_consume():
        try:
            left.consume(actor,sixth,live)
        except PermissionError:
            pass
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(revoke),pool.submit(competing_consume)]
        for future in futures:
            future.result(timeout=10)
    assert not right.current(actor,sixth,live)
    with pytest.raises(DBAPIError):
        with first.begin() as db:
            db.exec_driver_sql("SELECT * FROM fiscal_operator_private.lease")
    with pytest.raises(DBAPIError):
        with second.begin() as db:
            db.exec_driver_sql("DELETE FROM fiscal_operator_private.lease")
    with pytest.raises(DBAPIError):
        with owner.begin() as db:
            db.exec_driver_sql("SET LOCAL ROLE fiscal_operator_api_fixture")
            db.exec_driver_sql("SELECT * FROM fiscal_operator_private.transition('get', NULL, NULL, NULL, NULL)")
    with owner.begin() as db:
        rows = db.exec_driver_sql("SELECT outcome,to_jsonb(l)::text FROM fiscal_operator_private.lease l").all()
        assert {status for status,_ in rows} == {"expired","revoked","superseded","consumed"}
        for raw in (actor,session,other,third,fourth,fifth,sixth,"demo-profile","demo-card","demo-revision"):
            assert raw not in caplog.text and all(raw not in row for _,row in rows)
        db.exec_driver_sql("DROP SCHEMA fiscal_operator_private CASCADE")
    # An old app/worker can start without this schema; an opted-in store
    # must not replace it with a local permit or accept a missing table.
    with pytest.raises(DBAPIError):
        right.start(actor,new_id())
