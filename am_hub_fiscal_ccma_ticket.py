"""Synthetic read-only CCMA ticket and durable local review. No network or mailbox."""
import hashlib
import hmac
import json
import os
from contextlib import closing
from pathlib import Path
import re
import sqlite3


PURPOSE = b"amhub-ccma-read-fixture-v1\0"
SCOPE = dict(client="DEMO-CLIENT", profile="DEMO-PROFILE", cuit="00000000012",
             period="2026-12", service="CCMA", tax="MONOTRIBUTO",
             reference="DEMO-VEP-DIC", access="balance_only")
OBSERVED = {name: SCOPE[name] for name in ("cuit", "period", "service", "tax", "reference")}


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def review_request():
    return dict(SCOPE)


def issue(request, *, key, now):
    """Explicit fixture signer; never expose this key or call from browser/UI."""
    if request != SCOPE or len(key) != 32 or type(now) is not int:
        raise ValueError("fixture_scope_not_approved")
    order = {"scope": request, "issued": now, "expires": now + 600}
    sig = hmac.digest(key, PURPOSE + _encode(order), "sha256").hex()
    return _encode({"order": order, "signature": sig})


def _verify(ticket, *, key, now):
    if len(ticket) > 2048 or len(key) != 32 or type(now) is not int:
        raise ValueError("ticket_invalid")
    try:
        envelope = json.loads(ticket)
        if _encode(envelope) != ticket:
            raise ValueError
        order, sig = envelope["order"], envelope["signature"]
        if (set(envelope) != {"order", "signature"} or set(order) != {"scope", "issued", "expires"}
                or order["scope"] != SCOPE or type(order["issued"]) is not int
                or type(order["expires"]) is not int or not isinstance(sig, str)
                or not re.fullmatch("[a-f0-9]{64}", sig)):
            raise ValueError
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise ValueError("ticket_invalid") from None
    if not hmac.compare_digest(sig, hmac.digest(key, PURPOSE + _encode(order), "sha256").hex()):
        raise ValueError("ticket_invalid")
    if not order["issued"] <= now < order["expires"] <= order["issued"] + 600:
        raise ValueError("ticket_outside_window")
    return order


def _open(directory):
    # This spool is private to the executing user; it is not a system service.
    if directory.is_symlink() or directory.resolve() != directory:
        raise ValueError("private_spool_required")
    metadata = directory.stat()
    if not directory.is_dir() or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError("private_spool_required")
    path = directory / "ccma-fixture.sqlite3"
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb") as file:
        st = os.fstat(file.fileno())
        if not path.is_file() or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_nlink != 1:
            raise ValueError("private_spool_required")
    return sqlite3.connect(path)


def _read_fixture(order, record):
    expected = {k: order["scope"][k] for k in OBSERVED}
    if record != dict(expected, vep="pending", payment="unverified"):
        return {"state": "needs_review", "reason": "scope_or_evidence_not_verified", "draft": "blocked"}
    return {"state": "observed_fixture", "access": "balance_only", "vep": "existing_pending",
            "payment": "unverified", "evidence_sha256": hashlib.sha256(_encode(record)).hexdigest(),
            "draft": "not_authorized"}


def run(ticket, directory, *, key, now, record):
    """Validate before opening the queue and settle the local read transaction once."""
    order = _verify(ticket, key=key, now=now)
    case = hashlib.sha256(_encode(order["scope"])).hexdigest()
    with closing(_open(Path(directory))) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS ccma_read (scope TEXT PRIMARY KEY, result TEXT NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT result FROM ccma_read WHERE scope=?", (case,)).fetchone()
        if prior and json.loads(prior[0])["state"] == "observed_fixture":
            return dict(json.loads(prior[0]), replay=True)
        result = _read_fixture(order, record)
        db.execute("INSERT INTO ccma_read VALUES (?,?) ON CONFLICT(scope) DO UPDATE SET result=excluded.result",
                   (case, _encode(result).decode()))
        return dict(result, replay=False)


def demo_record():
    return dict(OBSERVED, vep="pending", payment="unverified")
