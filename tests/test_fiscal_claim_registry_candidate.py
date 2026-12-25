"""SQLite synthetic state-contract replay; not PostgreSQL deployment certification."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import pathlib
import re
import sqlite3
import pytest

DDL = (pathlib.Path(__file__).parents[1] / "deploy/fiscal_claim_candidate/claim_registry.sql").read_text()
A, B, MAIL, APPROVAL, PROOF = (c * 64 for c in "abcde")
PIN = (A, B, MAIL, APPROVAL)


def connection(path):
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA foreign_keys=ON")
    db.create_function("valid_hex", 1, lambda v: int(bool(re.fullmatch("[a-f0-9]{64}", v or ""))))
    db.create_function("valid_id", 1, lambda v: int(bool(re.fullmatch("[1-9][0-9]{0,23}", v or ""))))
    return db


@pytest.fixture
def path(tmp_path):
    target = tmp_path / "synthetic.sqlite"
    # Translate only storage check syntax. Same PK, unique, FK and state constraints.
    table = DDL.split("CREATE TABLE amhub_fiscal_draft_private.draft_claim (")[1].split("\n);")[0]
    table = re.sub(r"(\w+) ~ '\^\[a-f0-9\]\{64\}\$'", r"valid_hex(\1)", table)
    table = re.sub(r"(\w+) ~ '\^\[1-9\]\[0-9\]\{0,23\}\$'", r"\1 IS NULL OR valid_id(\1)", table)
    # SQL CHECK treats null as UNKNOWN; nullable readback digest explicitly allowed.
    table = table.replace("CHECK (valid_hex(readback_digest))", "CHECK (readback_digest IS NULL OR valid_hex(readback_digest))")
    table = table.replace("timestamptz", "text").replace("pg_catalog.clock_timestamp()", "CURRENT_TIMESTAMP")
    with closing(connection(target)) as db, db:
        db.execute("CREATE TABLE draft_claim (" + table + ")")
        db.execute("CREATE TABLE draft_event (obligation TEXT REFERENCES draft_claim(obligation), "
                   "event_no INTEGER CHECK(event_no BETWEEN 1 AND 4), event TEXT NOT NULL "
                   "CHECK(event IN ('reserved','uncertain','identifier_pinned','verified')), "
                   "PRIMARY KEY(obligation,event_no))")
    return target


def transition(path, action, pin=PIN, message=None, proof=PROOF, fail_audit=False):
    """Fixture transaction model for candidate functions; no connector or external I/O."""
    if any(not re.fullmatch("[a-f0-9]{64}", x or "") for x in pin):
        return "conflict"
    if message is not None and not re.fullmatch("[1-9][0-9]{0,23}", message):
        return False
    with closing(connection(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        def event(n, kind):
            if fail_audit:
                raise RuntimeError("synthetic rollback")
            db.execute("INSERT INTO draft_event VALUES(?,?,?)", (pin[0], n, kind))
        if action == "reserve":
            count = db.execute("INSERT INTO draft_claim(obligation,revision,mailbox_digest,approval_digest) "
                               "VALUES(?,?,?,?) ON CONFLICT(obligation) DO NOTHING", pin).rowcount
            if count:
                event(1, "reserved")
                return "create_once_after_commit"
        row = db.execute("SELECT revision,mailbox_digest,approval_digest,state,message_id "
                         "FROM draft_claim WHERE obligation=?", (pin[0],)).fetchone()
        if not row or row[:3] != pin[1:]:
            return "conflict" if action == "reserve" else False
        if action == "reserve":
            return "reconcile_only"
        state, old_id = row[3:]
        if action == "uncertain":
            if state == "verified" or (old_id and message and old_id != message):
                return False
            if state == "pending":
                assert db.execute("UPDATE draft_claim SET state='uncertain',message_id=? "
                                  "WHERE obligation=? AND state='pending'", (message,pin[0])).rowcount == 1
                event(2, "uncertain")
            elif old_id is None and message is not None:
                assert db.execute("UPDATE draft_claim SET message_id=? WHERE obligation=? "
                                  "AND state='uncertain' AND message_id IS NULL", (message,pin[0])).rowcount == 1
                event(3, "identifier_pinned")
            return True
        if action == "verify":
            if message is None or not re.fullmatch("[a-f0-9]{64}",proof or ""):
                return False
            count = db.execute("UPDATE draft_claim SET state='verified',readback_digest=? "
                               "WHERE obligation=? AND revision=? AND mailbox_digest=? AND approval_digest=? "
                               "AND state='uncertain' AND message_id=?", (proof,*pin,message)).rowcount
            if count:
                event(4, "verified")
            return bool(count)
        raise AssertionError("unknown fixture transition")


def snapshot(path):
    with closing(connection(path)) as db:
        return (db.execute("SELECT state,message_id,readback_digest FROM draft_claim ORDER BY obligation").fetchall(),
                db.execute("SELECT event_no,event FROM draft_event ORDER BY obligation,event_no").fetchall())


def test_pending_crash_replay_no_second_creation(path):
    assert transition(path, "reserve") == "create_once_after_commit"
    assert transition(path, "reserve") == "reconcile_only"
    assert transition(path, "uncertain")
    assert transition(path, "reserve") == "reconcile_only"
    assert transition(path, "uncertain", message="10")
    assert transition(path, "verify", message="10")
    assert transition(path, "reserve") == "reconcile_only"
    assert snapshot(path) == ([("verified", "10", PROOF)], [(1,"reserved"),(2,"uncertain"),(3,"identifier_pinned"),(4,"verified")])


def test_concurrent_single_claim(path):
    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(lambda _: transition(path, "reserve"), range(30)))
    assert results.count("create_once_after_commit") == 1
    assert results.count("reconcile_only") == 29


@pytest.mark.parametrize("index", [1,2,3])
def test_scope_drift_never_permits_create_or_recovery(path,index):
    assert transition(path,"reserve") == "create_once_after_commit"
    other=list(PIN); other[index]="f"*64
    assert transition(path,"reserve",tuple(other)) == "conflict"
    assert transition(path,"uncertain",tuple(other),message="10") is False
    assert transition(path,"uncertain",message="10")
    assert transition(path,"verify",tuple(other),message="10") is False


@pytest.mark.parametrize("message", ["0", "01", "-1", "", "123a", "1"*25])
def test_noncanonical_message_id(path,message):
    transition(path,"reserve")
    assert transition(path,"uncertain",message=message) is False


def test_id_and_verified_state_immutable(path):
    transition(path,"reserve")
    assert not transition(path,"verify",message="10")
    assert transition(path,"uncertain",message="10")
    assert not transition(path,"uncertain",message="20")
    assert transition(path,"uncertain")  # no clearing
    assert not transition(path,"verify",message="20")
    assert not transition(path,"verify",message="10",proof=None)
    assert transition(path,"verify",message="10")
    assert not transition(path,"verify",message="10")
    assert not transition(path,"uncertain",message="10")
    assert snapshot(path)[0] == [("verified","10",PROOF)]


def test_colliding_external_id_rolls_back(path):
    transition(path,"reserve")
    transition(path,"uncertain",message="10")
    other=("f"*64,*PIN[1:])
    transition(path,"reserve",other)
    with pytest.raises(sqlite3.IntegrityError):
        transition(path,"uncertain",other,message="10")
    assert snapshot(path)[0].count(("pending", None, None)) == 1
    assert transition(path,"reserve",other) == "reconcile_only"


@pytest.mark.parametrize("step", ["reserve","uncertain","verify"])
def test_audit_and_transition_same_transaction(path,step):
    if step != "reserve":
        transition(path,"reserve")
    if step == "verify":
        transition(path,"uncertain",message="10")
    before=snapshot(path)
    with pytest.raises(RuntimeError):
        transition(path,step,message="10",fail_audit=True)
    assert snapshot(path) == before


def test_candidate_not_activated_or_generic_sql():
    assert "BEGIN;" in DDL and DDL.rstrip().endswith("COMMIT;")
    assert "REVOKE ALL ON SCHEMA" in DDL and "REVOKE ALL ON ALL TABLES" in DDL
    assert "REVOKE ALL ON ALL FUNCTIONS" in DDL and "aclexplode" in DDL
    assert DDL.count("SECURITY DEFINER SET search_path = pg_catalog") == 3
    assert not re.search(r"^\s*(GRANT|CREATE ROLE|CREATE EXTENSION|DELETE|TRUNCATE|DROP)\b", DDL,re.M)
    assert "ON CONFLICT (obligation) DO NOTHING" in DDL
    assert "UNIQUE (mailbox_digest, message_id)" in DDL
    assert DDL.count("ENABLE ROW LEVEL SECURITY") == 2


def test_competing_pin_never_changes_first_identifier(path):
    transition(path,"reserve")
    transition(path,"uncertain")
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda mid: transition(path,"uncertain",message=mid), ("100","200")))
    assert results.count(True) == 1 and results.count(False) == 1
    state, winner, _ = snapshot(path)[0][0]
    assert state == "uncertain"
    other = "200" if winner == "100" else "100"
    assert not transition(path,"verify",message=other)
    assert transition(path,"verify",message=winner)


def test_late_identifier_pin_audit_rolls_back(path):
    transition(path,"reserve")
    transition(path,"uncertain")
    before=snapshot(path)
    with pytest.raises(RuntimeError):
        transition(path,"uncertain",message="10",fail_audit=True)
    assert snapshot(path)==before
    assert transition(path,"reserve")=="reconcile_only"


def test_owner_guard_precedes_ddl():
    assert DDL.index("draft_claim_owner_not_isolated") < DDL.index("CREATE SCHEMA")
    assert DDL.index("draft_claim_owner_unrelated_table_access") < DDL.index("CREATE SCHEMA")
    for property in ("rolcanlogin","rolsuper","rolbypassrls","rolcreatedb","rolcreaterole","rolreplication"):
        assert "NOT "+property in DDL
    assert "WHERE roleid=owner_oid OR member=owner_oid" in DDL
    assert "AUTHORIZATION amhub_fiscal_draft_owner" in DDL
    assert "has_any_column_privilege" in DDL
    assert "SET LOCAL search_path = pg_catalog, pg_temp;" in DDL
    assert not re.search(r"\bFROM pg_roles\b", DDL)
