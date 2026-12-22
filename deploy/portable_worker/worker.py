"""Portable OCI fixture. The unconfigured image cannot reach Zoho or any DB."""
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
import sys

from am_hub_fiscal_portable_journal import execute

# Literal names/identities exist only on the isolated CI/Docker network.
DB = dict(host="fixture-db", dbname="worker_fixture", user="worker_fixture",
          password="synthetic-fixture-only", connect_timeout=4)
OBLIGATION = sha256(b"DEMO-IVA-2026-11-NACIONAL").hexdigest()
PAYLOAD = dict(mode="draft", fromAddress="operator@example.com", toAddress="operator@example.com",
               subject="Synthetic draft only", pdf_sha256=sha256(b"%PDF-demo").hexdigest())
REVISION = sha256(json.dumps(PAYLOAD, sort_keys=True).encode()).hexdigest()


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
        lambda: http("POST", "/draft", PAYLOAD)["id"],
        lambda ident: http("GET", "/draft/" + ident))


def main():
    if sys.argv[1:] == ["--self-check"]:
        print("worker_disabled")
        return 0
    if sys.argv[1:] != ["--lost-response-fixture"] or os.getenv("AMHUB_PORTABLE_FIXTURE") != "1":
        print("worker_disabled")
        return 0
    try:
        print(run_fixture())
        return 0
    except Exception:
        print("fixture_unverified")
        return 1


if __name__ == "__main__":
    sys.exit(main())
