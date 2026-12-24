"""Shared PostgreSQL claim for a fixture-only worker; no production connector."""
import re
from hashlib import sha256
import json


class DraftConflict(RuntimeError):
    pass


def claim(connect, obligation, revision, *, authorized_at=None, agenda=None, after_insert=None,
          fixture_registry=False, current_card=None):
    """Commit a pending claim before network I/O, even across containers."""
    if current_card is not None and (
            not fixture_registry or type(current_card) is not tuple or len(current_card) != 2
            or not isinstance(current_card[0],str) or not current_card[0].startswith("DEMO-")
            or not isinstance(current_card[1],str) or not re.fullmatch("[a-f0-9]{64}",current_card[1])):
        raise DraftConflict("draft_order_scope_mismatch")
    with connect() as conn, conn.cursor() as cur:
        payload = None
        if fixture_registry:
            cur.execute("SET LOCAL ROLE fixture_fiscal_dispatch")
            if current_card is None:
                cur.execute("SELECT fiscal_approval_fixture.take(%s,%s,%s)", (obligation, revision, agenda))
            else:
                cur.execute("SELECT fiscal_approval_fixture.take_current(%s,%s,%s,%s,%s)",
                            (*current_card,obligation,revision,agenda))
            approval = cur.fetchone()[0]
            cur.execute("RESET ROLE")
            if approval is None:
                if current_card is not None:
                    # Missing authorization or a prior claim both fail closed.
                    # Do not use the historic claim as permission to access Mail.
                    existing = cur.execute(
                        "SELECT 1 FROM draft_claim WHERE obligation=%s AND revision=%s",
                        (obligation,revision)).fetchone()
                    if existing:
                        return "uncertain", None
                    raise DraftConflict("draft_order_not_authorized")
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
            if current_card is not None and (approval["card"],approval["card_revision"]) != current_card:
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
            fixture_registry=False, current_card=None):
    state, message_id = claim(connect, obligation, revision,authorized_at=authorized_at,agenda=agenda,
                              fixture_registry=fixture_registry,current_card=current_card)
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
