from dataclasses import replace
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from am_hub_fiscal_status import Event, Grant, initialized_for_tests, overview, publish, publish_from_private_worker


def test_status_ledger_transaction_replay_order_and_access(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "status.sqlite3"))
    initialized_for_tests(engine)
    at = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
    key = "a" * 64
    grants = [Grant(key, op, at + timedelta(hours=1), "fixture") for op in ("read", "download")]
    pause = Event(key, at, "read", "sesion_pausada")
    downloaded = Event(key, at + timedelta(seconds=1), "download", "evidencia_descargada", "b" * 64)
    resumed = Event(key, at + timedelta(seconds=1), "read", "acuse_verificado", "b" * 64)
    now = at + timedelta(seconds=2)
    assert publish(None, [pause], [], now) == 0
    with pytest.raises(ValueError):
        publish(engine, [pause, replace(downloaded, operation="read")], grants, now, enabled=True, fixture=True)
    assert overview(engine, role="admin_general", enabled=True, fixture=True) == []
    assert publish(engine, [downloaded, resumed, pause], grants, now, enabled=True, fixture=True) == 3
    assert publish(engine, [pause, downloaded], grants, now, enabled=True, fixture=True) == 0
    assert overview(engine, role="cliente", enabled=True, fixture=True) == []
    assert overview(engine, role="admin_general", enabled=True) == []
    assert {r["state"] for r in overview(engine, role="admin_general", enabled=True, fixture=True)} == {
        "acuse_verificado", "evidencia_descargada", "sesion_pausada"}
    for operation, state in (("file", "presentacion_confirmada"), ("draft", "borrador_verificado")):
        grant = Grant(key, operation, at + timedelta(hours=1), "fixture")
        with pytest.raises(ValueError):
            publish(engine, [Event(key, at, operation, state, "b"*64)], [grant], now, enabled=True, fixture=True)
    with pytest.raises(ValueError):
        publish(engine, [pause], grants, now, enabled=True)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM fiscal_worker_events")).scalar_one() == 3


def test_fixture_browser_diary_to_backend(tmp_path):
    import sqlite3
    from am_hub_fiscal_browser_worker import BrowserJournal

    tmp_path.chmod(0o700)
    journal = BrowserJournal(tmp_path.resolve())
    at = datetime(2026,12,22,12,tzinfo=timezone.utc)
    key = "c"*64
    with sqlite3.connect(journal.path) as conn:
        conn.execute("INSERT INTO event VALUES (?,?,?)", (key,"sesion_pausada",at.isoformat()))
        conn.execute("INSERT INTO event VALUES (?,?,?)", (key,"verificado",(at+timedelta(seconds=1)).isoformat()))
        conn.execute("INSERT INTO evidence VALUES (?,?)", (key,"fixture:sha256:first",))
    engine = create_engine("sqlite:///" + str(tmp_path / "hub.sqlite3"))
    initialized_for_tests(engine)
    grants = [Grant(key, op, at + timedelta(hours=1), "fixture") for op in ("read","download")]
    events = journal.ledger_events()
    now = at + timedelta(seconds=2)
    assert publish(engine, events, grants, now, enabled=True, fixture=True) == 3
    assert publish(engine, events, grants, now, enabled=True, fixture=True) == 0
    assert {r["state"] for r in overview(engine, role="admin_general", enabled=True, fixture=True)} == {
        "lectura_recuperada", "evidencia_descargada"}


def test_postgres_migration_and_private_publisher(monkeypatch):
    port = os.environ.get("AMHUB_TEST_FISCAL_POSTGRES_PORT")
    if not port:
        pytest.skip("Requiere el PostgreSQL efímero de CI.")
    assert port.isdecimal() and 1 <= int(port) <= 65535
    engine = create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fiscal_fixture")
    migration = (Path(__file__).resolve().parents[1]/"deploy"/"fiscal_worker_events.sql").read_text()
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS fiscal_fixture_task (id TEXT PRIMARY KEY, state TEXT NOT NULL)"))
        conn.execute(text("INSERT INTO fiscal_fixture_task VALUES ('fixture-task','Pendiente') ON CONFLICT DO NOTHING"))
        conn.execute(text("CREATE ROLE fiscal_test_publisher NOLOGIN"))
        conn.execute(text("CREATE ROLE fiscal_test_viewer NOLOGIN"))
        for _ in range(2):
            for command in migration.split(";"):
                sql = "\n".join(line for line in command.splitlines() if not line.startswith("--")).strip()
                if sql and sql not in {"BEGIN", "COMMIT"}:
                    conn.execute(text(sql))
        conn.execute(text("GRANT INSERT ON fiscal_worker_events TO fiscal_test_publisher"))
        conn.execute(text("GRANT SELECT (event_id) ON fiscal_worker_events TO fiscal_test_publisher"))
        conn.execute(text("GRANT SELECT ON fiscal_worker_events TO fiscal_test_viewer"))
    now = datetime(2026,12,22,12,tzinfo=timezone.utc)
    event = Event("d"*64, now, "download", "evidencia_descargada", "e"*64, "authorized_reader")
    grant = Grant(event.obligation, event.operation, now+timedelta(hours=1), event.source)
    monkeypatch.delenv("AMHUB_FISCAL_STATUS_PUBLISH", raising=False)
    assert publish_from_private_worker(None, [event], [grant], now) == 0
    from sqlalchemy import event as sqlalchemy_event
    from sqlalchemy.exc import DBAPIError

    def restricted_actor(role):
        actor = create_engine(engine.url)
        @sqlalchemy_event.listens_for(actor, "begin")
        def select_role(conn):
            conn.exec_driver_sql("SET LOCAL ROLE " + role)
        return actor

    writer = restricted_actor("fiscal_test_publisher")
    viewer = restricted_actor("fiscal_test_viewer")
    monkeypatch.setenv("AMHUB_FISCAL_STATUS_PUBLISH","1")
    assert publish_from_private_worker(writer, [event], [grant], now) == 1
    assert publish_from_private_worker(writer, [event], [grant], now) == 0
    assert overview(viewer,role="admin_general",enabled=True) == [{"state":"evidencia_descargada","cantidad":1}]
    with pytest.raises(DBAPIError), writer.begin() as conn:
        conn.execute(text("UPDATE fiscal_fixture_task SET state='Finalizada'"))
    with pytest.raises(DBAPIError), viewer.begin() as conn:
        conn.execute(text("DELETE FROM fiscal_worker_events"))
    with engine.connect() as conn:
        assert conn.execute(text("SELECT state FROM fiscal_fixture_task WHERE id='fixture-task'")).scalar_one() == "Pendiente"
