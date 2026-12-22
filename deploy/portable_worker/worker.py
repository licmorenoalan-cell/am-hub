"""Portable OCI fixture. The unconfigured image cannot reach Zoho or any DB."""
from hashlib import sha256
from datetime import datetime, timedelta, timezone
import base64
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
DEMO_DUE = datetime(2026,12,21,15,tzinfo=timezone.utc)
FULL_KEY = sha256(b"DEMO-CCMA-MONOTRIBUTO-2026-12").hexdigest()
FULL_ORDER = {"subject":"Monotributo 12/2026 · fixture","fromAddress":"operator@example.com",
              "toAddress":"operator@example.com","period":"2026-12","voucher":"VE-FIXTURE-02",
              "due":DEMO_DUE.date().isoformat(),"mode":"draft",
              "pdf_sha256":"cd1d6c65809cda2a326190bf34cef5755c5569c7eafbbce3e3b4054147f3a971"}
FULL_REV = sha256(json.dumps(FULL_ORDER,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def seed_fixture():
    from psycopg.types.json import Jsonb
    with connect() as db, db.cursor() as cur:
        cur.execute("INSERT INTO fixture_order VALUES (%s,%s,1,%s,%s,false,%s)",
                    (OBLIGATION,REVISION,SLOT.replace(hour=11),SLOT.replace(hour=13),Jsonb(PAYLOAD)))
        cur.execute("SET LOCAL ROLE fixture_fiscal_operator")
        now = datetime.now(timezone.utc)
        cur.execute("SELECT fiscal_approval_fixture.approve(%s,%s,1,%s,%s,%s)",
                    (FULL_KEY,FULL_REV,now-timedelta(minutes=1),now+timedelta(minutes=15),Jsonb(FULL_ORDER)))


def connect():
    import psycopg
    return psycopg.connect(**DB)


def http(method, path, payload=None, *, host="fixture-mail"):
    remote = HTTPConnection(host, 8080, timeout=35)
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


def run_full_fixture(clock, agenda=1):
    if clock < DEMO_DUE:
        return "fixture_waiting_for_due_event"

    def save(approved):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        if approved != FULL_ORDER:
            raise ValueError("fixture_writer_scope_mismatch")
        evidence = http("GET","/voucher/" + approved["voucher"],host="fixture-portal")
        if (evidence["voucher"]!=approved["voucher"] or evidence["period"]!=approved["period"]
                or evidence["due"]!=approved["due"] or evidence["payer"]!="DEMO-CCMA"
                or evidence["tax"]!="MONOTRIBUTO" or evidence["status"]!="pending"
                or evidence["expiry"] <= clock.date().isoformat()):
            raise ValueError("fixture_evidence_mismatch")
        pdf = base64.b64decode(evidence["pdf"],validate=True)
        digest = sha256(pdf).hexdigest()
        if not pdf.startswith(b"%PDF-") or digest != evidence["sha256"] or digest != approved["pdf_sha256"]:
            raise ValueError("fixture_document_mismatch")
        with TemporaryDirectory(prefix="fiscal-fixture-") as directory:
            path = Path(directory)/"existing-voucher.pdf"
            with path.open("xb") as file:
                os.fchmod(file.fileno(),0o600)
                file.write(pdf)
            payload = dict(approved,pdf=base64.b64encode(path.read_bytes()).decode(),pdf_sha256=digest)
            ident = http("POST","/draft",payload,host="fixture-full-mail")["id"]
        return ident

    def verify(ident):
        draft = http("GET","/draft/" + ident,host="fixture-full-mail")
        if (draft["id"] != ident or draft["folder"]!="Drafts" or draft["toAddress"]!=FULL_ORDER["toAddress"]
                or draft["voucher"]!=FULL_ORDER["voucher"] or draft["period"]!=FULL_ORDER["period"]
                or draft["subject"]!=FULL_ORDER["subject"] or draft["mode"]!="draft"
                or draft["pdf_sha256"]!=FULL_ORDER["pdf_sha256"]
                or sha256(base64.b64decode(draft["pdf"],validate=True)).hexdigest()!=FULL_ORDER["pdf_sha256"]
                or draft["payment"]!="unverified"):
            raise ValueError("fixture_draft_readback_unverified")

    try:
        return execute(connect,FULL_KEY,FULL_REV,save,verify,agenda=agenda,fixture_registry=True)
    except DraftConflict as error:
        if str(error) != "draft_order_not_authorized":
            raise
        return "fixture_order_not_authorized"


def main():
    if sys.argv[1:] == ["--self-check"]:
        print("worker_disabled")
        return 0
    if (sys.argv[1:] not in (["--lost-response-fixture"],["--seed-fixture-order"],
                            ["--check-fixture-rollback"],["--check-fixture-revocation"],
                            ["--full-fixture"],["--full-fixture-before-due"],["--full-fixture-wrong-agenda"])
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
        elif sys.argv[1:] in (["--full-fixture"],["--full-fixture-before-due"],["--full-fixture-wrong-agenda"]):
            clock = DEMO_DUE.replace(hour=14) if sys.argv[1:] == ["--full-fixture-before-due"] else DEMO_DUE
            print(run_full_fixture(clock, agenda=2 if sys.argv[1:] == ["--full-fixture-wrong-agenda"] else 1))
        else:
            print(run_fixture())
        return 0
    except Exception:
        print("fixture_unverified")
        return 1


if __name__ == "__main__":
    sys.exit(main())
