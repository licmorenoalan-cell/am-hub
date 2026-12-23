"""Explicit local command, not ordinary CI. Requires a disposable Unix-socket DB."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import stat
import sys
import time

import psycopg
from psycopg.types.json import Jsonb

from am_hub_fiscal_portable_journal import DraftConflict, execute


def main(socket):
    root = Path(socket)
    if not root.is_absolute() or root.resolve() != root or stat.S_IMODE(root.stat().st_mode) != 0o700:
        raise ValueError("Private local fixture socket directory required")

    def connect():
        return psycopg.connect(host=str(root), port=55441,dbname="postgres",user="fixture_owner",
                               connect_timeout=2,options="-c lock_timeout=5s -c statement_timeout=15s")

    base = Path(__file__).resolve().parents[1]/"deploy"/"portable_worker"
    with connect() as db:
        assert db.execute("SELECT inet_server_addr() IS NULL AND current_user='fixture_owner'").fetchone() == (True,)
        for name in ("fixture_schema.sql","approval_registry_fixture.sql","current_card_fixture.sql"):
            db.execute((base/name).read_text())

    def seed(label, *, closed=False, expired=False, overdue=False):
        ident = "DEMO-"+label
        obligation = sha256(label.encode()).hexdigest()
        pin = sha256(("review:"+label).encode()).hexdigest()
        with connect() as db:
            now, day = db.execute("SELECT clock_timestamp(), (clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date").fetchone()
            due = day - timedelta(days=1) if overdue else day
            manifest = dict(card=ident,card_revision=pin,due=due.isoformat(),mode="draft")
            revision = sha256(json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()).hexdigest()
            db.execute("INSERT INTO fiscal_approval_fixture.current_card VALUES (%s,%s,%s,%s,%s)",
                       (ident,pin,obligation,"closed" if closed else "open",due))
            db.execute("SELECT fiscal_approval_fixture.approve(%s,%s,1,%s,%s,%s)",
                       (obligation,revision,now-timedelta(minutes=4),
                        now+timedelta(minutes=-1 if expired else 4),Jsonb(manifest)))
        return obligation,revision,(ident,pin),manifest

    posts = []

    def dispatch(record, card=None):
        obligation, revision, current, manifest = record
        def save(approved):
            assert approved == manifest
            posts.append(obligation)
            return "9999999991234567890"
        try:
            return execute(connect,obligation,revision,save,lambda ident: None,
                           agenda=1,fixture_registry=True,current_card=card or current)
        except DraftConflict as exc:
            assert str(exc) == "draft_order_not_authorized"
            return "blocked"

    for record in (seed("closed",closed=True),seed("expired",expired=True),seed("due",overdue=True)):
        assert dispatch(record) == "blocked"
    record = seed("changed")
    with connect() as db:
        db.execute("UPDATE fiscal_approval_fixture.current_card SET revision=%s WHERE id=%s",("a"*64,record[2][0]))
    assert dispatch(record) == "blocked"
    assert dispatch(record,card=("DEMO-wrong",record[2][1])) == "blocked"

    record = seed("concurrent-revocation")
    with ThreadPoolExecutor() as workers:
        with connect() as db:
            assert db.execute("SELECT fiscal_approval_fixture.revoke(%s,%s,1)",record[:2]).fetchone() == (True,)
            future = workers.submit(dispatch,record)
            # Observe a lock wait so this is not just a sequential revoke/test.
            with psycopg.connect(host=str(root),port=55441,dbname="postgres",user="fixture_owner",
                                 autocommit=True) as probe:
                until=time.monotonic()+3
                while time.monotonic()<until:
                    if probe.execute("SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE "
                                     "wait_event_type='Lock' AND query LIKE 'SELECT fiscal_approval_fixture.take_current(%')").fetchone()[0]:
                        break
                    time.sleep(.025)
                else:
                    raise AssertionError("concurrent claim did not wait for approval lock")
        assert future.result(timeout=6) == "blocked"
    assert not posts

    record = seed("duplicate")
    with ThreadPoolExecutor() as workers:
        checks = [workers.submit(dispatch,record) for _ in range(2)]
        assert sorted(c.result(timeout=6) for c in checks) == ["draft_needs_manual_reconciliation","draft_verified"]
    assert posts == [record[0]]
    with connect() as db:
        assert db.execute("SELECT count(*) FROM draft_claim").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM fiscal_approval_fixture.claim").fetchone() == (1,)
    print("PostgreSQL: closed, expired, overdue, wrong revision/ID and concurrent revocation blocked; one concurrent save.")


if __name__ == "__main__":
    main(sys.argv[1])
