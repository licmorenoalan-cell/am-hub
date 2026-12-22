"""Shared PostgreSQL claim for a fixture-only worker; no production connector."""
import re


class DraftConflict(RuntimeError):
    pass


def claim(connect, obligation, revision):
    """Commit a pending claim before network I/O, even across containers."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO draft_claim(obligation, revision, state) VALUES (%s,%s,'pending') "
            "ON CONFLICT (obligation) DO NOTHING RETURNING obligation", (obligation, revision))
        if cur.fetchone():
            return "create", None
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


def execute(connect, obligation, revision, save, verify):
    state, message_id = claim(connect, obligation, revision)
    if state in {"pending","uncertain"}:
        return "draft_needs_manual_reconciliation"
    if state == "create":
        try:
            message_id = save()
            if not isinstance(message_id, str) or not re.fullmatch(r"[0-9]{1,24}", message_id):
                raise ValueError("unverified_message_id")
        except Exception:
            finish(connect, obligation, revision, "uncertain")
            return "draft_needs_manual_reconciliation"
        finish(connect, obligation, revision, "created", message_id)
    # A crashed/repeated readback can only query the ID already stored.
    verify(message_id)
    return "draft_verified"
