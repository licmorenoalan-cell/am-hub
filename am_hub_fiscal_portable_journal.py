"""Shared PostgreSQL claim for a fixture-only worker; no production connector."""
import re
from hashlib import sha256
import json


class DraftConflict(RuntimeError):
    pass


def claim(connect, obligation, revision, *, authorized_at=None, agenda=None, after_insert=None,
          fixture_registry=False):
    """Commit a pending claim before network I/O, even across containers."""
    with connect() as conn, conn.cursor() as cur:
        payload = None
        if fixture_registry:
            cur.execute("SET LOCAL ROLE fixture_fiscal_dispatch")
            cur.execute("SELECT fiscal_approval_fixture.take(%s,%s,%s)", (obligation, revision, agenda))
            approval = cur.fetchone()[0]
            cur.execute("RESET ROLE")
            if approval is None:
                # On replay, at most reconcile the existing draft ID.
                cur.execute(
                    "SELECT d.revision,d.state,d.message_id FROM draft_claim d "
                    "JOIN fiscal_approval_fixture.claim a USING (obligation,revision) "
                    "WHERE obligation=%s AND a.agenda=%s", (obligation,agenda))
                existing = cur.fetchone()
                if not existing or existing[0] != revision:
                    raise DraftConflict("draft_order_not_authorized")
                return existing[1], existing[2]
            payload = approval["manifest"]
            if (approval["obligation"], approval["revision"], approval["agenda"]) != (obligation, revision, agenda):
                raise DraftConflict("draft_order_scope_mismatch")
        elif authorized_at is not None:
            # SELECT FOR UPDATE shares a lock with revocation/agenda update.
            # The caller receives the approved bytes only after commit.
            cur.execute(
                "SELECT revision,agenda,scheduled_at,valid_until,revoked,payload "
                "FROM fixture_order WHERE obligation=%s FOR UPDATE",(obligation,))
            order = cur.fetchone()
            if (not order or order[0]!=revision or order[1]!=agenda or order[4]
                    or not order[2] <= authorized_at < order[3]):
                raise DraftConflict("draft_order_not_authorized")
            payload = order[5]
        if (fixture_registry or authorized_at is not None) and sha256(
                json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()!=revision:
            raise DraftConflict("draft_order_content_mismatch")
        cur.execute(
            "INSERT INTO draft_claim(obligation, revision, state) VALUES (%s,%s,'pending') "
            "ON CONFLICT (obligation) DO NOTHING RETURNING obligation", (obligation, revision))
        if cur.fetchone():
            if after_insert:
                after_insert()
            return "create", payload
        cur.execute("SELECT revision,state,message_id FROM draft_claim WHERE obligation=%s", (obligation,))
        existing = cur.fetchone()
        if not existing or existing[0] != revision:
            raise DraftConflict("draft_revision_conflict")
        return existing[1], existing[2]


def finish(connect, obligation, revision, state, message_id=None):
    if state not in {"uncertain","created"} or (state == "created" and not re.fullmatch(r"[0-9]{1,24}", message_id or "")):
        raise ValueError("invalid_draft_transition")
    if state == "uncertain" and message_id is not None:
        raise ValueError("unexpected_message_id")
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE draft_claim SET state=%s,message_id=%s WHERE obligation=%s "
            "AND revision=%s AND state='pending'", (state,message_id,obligation,revision))
        if cur.rowcount != 1:
            raise DraftConflict("draft_claim_changed")


def execute(connect, obligation, revision, save, verify, *, authorized_at=None, agenda=None,
            fixture_registry=False):
    state, message_id = claim(connect, obligation, revision,authorized_at=authorized_at,agenda=agenda,
                              fixture_registry=fixture_registry)
    if state in {"pending","uncertain"}:
        return "draft_needs_manual_reconciliation"
    if state == "create":
        try:
            message_id = save(message_id) if fixture_registry or authorized_at is not None else save()
            if not isinstance(message_id, str) or not re.fullmatch(r"[0-9]{1,24}", message_id):
                raise ValueError("unverified_message_id")
        except Exception:
            finish(connect, obligation, revision, "uncertain")
            return "draft_needs_manual_reconciliation"
        finish(connect, obligation, revision, "created", message_id)
    # A crashed/repeated readback can only query the ID already stored.
    verify(message_id)
    return "draft_verified"
