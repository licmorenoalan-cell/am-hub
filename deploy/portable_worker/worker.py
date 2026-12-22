"""Portable OCI fixture. The unconfigured image cannot reach Zoho or any DB."""
from hashlib import sha256
from datetime import datetime, timezone
from http.client import HTTPConnection
import json
import os
import sys

from am_hub_fiscal_portable_journal import DraftConflict, claim, execute

# Literal names/identities exist only on the isolated CI/Docker network.
DB = dict(host="fixture-db", dbname="worker_fixture", user="worker_fixture",
          password="synthetic-fixture-only", connect_timeout=4)
OBLIGATION = sha256(b"DEMO-IVA-2026-11-NACIONAL").hexdigest()
PAYLOAD = dict(mode="draft", fromAddress="operator@example.com", toAddress="operator@example.com",
               subject="Synthetic draft only", pdf_sha256=sha256(b"%PDF-demo").hexdigest())
REVISION = sha256(json.dumps(PAYLOAD,sort_keys=True,separators=(",",":")).encode()).hexdigest()
SLOT = datetime(2026,12,22,12,tzinfo=timezone.utc)


def seed_fixture():
    from psycopg.types.json import Jsonb
    with connect() as db, db.cursor() as cur:
        cur.execute("INSERT INTO fixture_order VALUES (%s,%s,1,%s,%s,false,%s)",
                    (OBLIGATION,REVISION,SLOT.replace(hour=11),SLOT.replace(hour=13),Jsonb(PAYLOAD)))


def connect():
    import psycopg
    return psycopg.connect(**DB)


def http(method, path, payload=None):
    remote = HTTPConnection("fixture-mail", 8080, timeout=35)
    try:
        remote.request(method, path, None if payload is None else json.dumps(payload),
                       {"Content-Type": "application/json"})
        response = remote.getresponse()
        if response.status != 200:
            raise RuntimeError("fixture_response_unavailable")
        return json.loads(response.read(4096))
    finally:
        remote.close()


def run_fixture():
    return execute(connect, OBLIGATION, REVISION,
        lambda approved: http("POST", "/draft", approved)["id"],
        lambda ident: http("GET", "/draft/" + ident), authorized_at=SLOT,agenda=1)


def check_fixture_rollback():
    def abort():
        raise RuntimeError("synthetic_abort")
    try:
        claim(connect,OBLIGATION,REVISION,authorized_at=SLOT,agenda=1,after_insert=abort)
    except RuntimeError as error:
        if str(error) != "synthetic_abort":
            raise
    else:
        raise RuntimeError("rollback_not_exercised")
    with connect() as db, db.cursor() as cur:
        cur.execute("SELECT count(*) FROM draft_claim WHERE obligation=%s",(OBLIGATION,))
        if cur.fetchone() != (0,):
            raise RuntimeError("claim_not_rolled_back")


def check_fixture_revocation():
    with connect() as db, db.cursor() as cur:
        cur.execute("UPDATE fixture_order SET revoked=true WHERE obligation=%s",(OBLIGATION,))
    try:
        run_fixture()
    except DraftConflict as error:
        if str(error) == "draft_order_not_authorized":
            return
        raise
    raise RuntimeError("revoked_order_was_accepted")


def main():
    if sys.argv[1:] == ["--self-check"]:
        print("worker_disabled")
        return 0
    if (sys.argv[1:] not in (["--lost-response-fixture"],["--seed-fixture-order"],
                            ["--check-fixture-rollback"],["--check-fixture-revocation"])
            or os.getenv("AMHUB_PORTABLE_FIXTURE") != "1"):
        print("worker_disabled")
        return 0
    try:
        if sys.argv[1:] == ["--seed-fixture-order"]:
            seed_fixture()
        elif sys.argv[1:] == ["--check-fixture-rollback"]:
            check_fixture_rollback()
        elif sys.argv[1:] == ["--check-fixture-revocation"]:
            check_fixture_revocation()
        else:
            print(run_fixture())
        return 0
    except Exception:
        print("fixture_unverified")
        return 1


if __name__ == "__main__":
    sys.exit(main())
