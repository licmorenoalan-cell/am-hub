"""One-obligation synthetic rehearsal, never connected to AM Hub or Zoho.

Existing durable claim contract plus recovery of a unique verified draft ID.
A missing ID or blank mailbox is never permission to repeat a POST.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
import re
from threading import Lock

from am_hub_fiscal_dispatch import ART
from am_hub_fiscal_draft_pipeline import _fixture_scope, obligation_id
from am_hub_fiscal_portable_journal import DraftConflict, claim, finish
from am_hub_fiscal_reviewed_notice import Packet, private_archive, review


@dataclass(frozen=True)
class FixtureApproval:
    revision: str
    scope_pin: str
    approved_at: datetime
    valid_until: datetime


@dataclass(frozen=True)
class FixtureRecord:
    message_id: str
    obligation: str
    revision: str
    account: str
    sender: str
    recipient: str
    subject: str
    html: str
    attachments: tuple


def _expected(packet, ident):
    return FixtureRecord(ident, obligation_id(packet.scope), packet.revision,
                         packet.scope.account_id, packet.sender,packet.scope.email,
                         packet.subject,packet.html,
                         tuple((n,sha256(raw).hexdigest()) for n,raw in packet.attachments))


class FixtureMailbox:
    """Synthetic complete inventory by obligation, not an invented Zoho API."""
    def __init__(self):
        self.drafts = {}
        self.sent = {}
        self.complete = True
        self.posts = 0
        self.mode = "normal"
        self.lock = Lock()

    def lookup(self, obligation):
        with self.lock:
            return (self.complete,
                    tuple(v for v in self.drafts.values() if v.obligation == obligation),
                    tuple(v for v in self.sent.values() if v.obligation == obligation))

    def save(self, packet):
        with self.lock:
            self.posts += 1
            ident = str(self.posts + 1000)
            if self.mode == "timeout_before":
                raise TimeoutError("synthetic")
            self.drafts[ident] = _expected(packet, ident)
            if self.mode == "timeout_after":
                raise TimeoutError("synthetic")
            if self.mode == "cut_after":
                raise KeyboardInterrupt
            if self.mode == "bad_id":
                return "invalid"
            return ident

    def verify(self, packet, ident):
        with self.lock:
            return self.drafts.get(ident) == _expected(packet, ident)


def _approved(status, packet, approval, now):
    if (type(packet) is not Packet or not _fixture_scope(packet.scope)
            or (packet.scope.tax, packet.scope.jurisdiction) != ("IVA", "NACIONAL")
            or packet.scope.account_id != "1" or packet.sender != "sender@example.com"
            or packet.route != "iva_pdf_candidate_only" or type(approval) is not FixtureApproval
            or not isinstance(now,datetime) or now.utcoffset() is None
            or not isinstance(approval.approved_at,datetime) or approval.approved_at.utcoffset() is None
            or not isinstance(approval.valid_until,datetime) or approval.valid_until.utcoffset() is None
            or (approval.revision,approval.scope_pin) != (packet.revision,packet.case_pin)
            or not approval.approved_at <= now < approval.valid_until
            or approval.valid_until-approval.approved_at > timedelta(minutes=15)
            or approval.approved_at.astimezone(ART).date() != now.astimezone(ART).date()):
        raise ValueError("Solo aprobación ficticia vigente de un IVA y buzón exactos.")
    # Existing reviewed packet contract validates scope, fields, exact hashes,
    # HTML, ICS and unchanged source revision. It is still not a writer grant.
    private_archive(status,packet)


def _inspect(mailbox, packet):
    complete,drafts,sent=mailbox.lookup(obligation_id(packet.scope))
    if sent:
        return "prior_sent_review_only",None
    if not complete:
        return "mailbox_review_incomplete",None
    if not drafts:
        return "absence",None
    if len(drafts)!=1:
        return "multiple_drafts_review_only",None
    ident=drafts[0].message_id
    if not re.fullmatch(r"[0-9]{1,24}",ident) or not mailbox.verify(packet,ident):
        return "draft_content_mismatch_review_only",None
    return "exact_existing_draft",ident


def _recover(connect, key, version, ident):
    # A CAS against the existing fixture journal. Never clear or replace a claim;
    # the only recovery is a verified existing ID. A concurrent winner with a
    # different ID remains a conflict, never a new creation opportunity.
    with connect() as conn,conn.cursor() as cur:
        cur.execute("UPDATE draft_claim SET state='created',message_id=%s WHERE obligation=%s "
                    "AND revision=%s AND state IN ('pending','uncertain') AND message_id IS NULL",
                    (ident,key,version))
        if cur.rowcount==1:
            return True
        cur.execute("SELECT revision,state,message_id FROM draft_claim WHERE obligation=%s",(key,))
        return cur.fetchone()==(version,"created",ident)


def rehearse(connect, archive, status, packet, approval, mailbox, now):
    """Run only synthetic fixtures with test DB connections and mock mailbox."""
    if type(mailbox) is not FixtureMailbox:
        raise ValueError("Solo buzón sintético local.")
    _approved(status,packet,approval,now)
    try:
        fresh_status,fresh_packet=review(archive,now=now,fixture=True)
    except Exception:
        raise ValueError("No se pudo cotejar nuevamente la evidencia ficticia.") from None
    if fresh_status!=status or fresh_packet!=packet:
        raise ValueError("La evidencia ficticia vigente no coincide con la revisión aprobada.")
    key,version=obligation_id(packet.scope),packet.revision
    preflight,initial_ident=_inspect(mailbox,packet)
    if preflight not in {"absence","exact_existing_draft"}:
        return preflight
    # A shared claim precedes all possible saves, so two sessions/colliding
    # content revisions cannot both POST. No TTL ever frees this obligation.
    try:
        state,prior=claim(connect,key,version)
    except DraftConflict:
        return "revision_conflict_review_only"
    status,ident=_inspect(mailbox,packet)
    if status=="exact_existing_draft":
        if any(previous is not None and previous!=ident for previous in (prior,initial_ident)):
            return "different_record_review_only"
        return "draft_verified_no_send" if _recover(connect,key,version,ident) else "journal_conflict_review_only"
    if status!="absence":
        return status
    if state!="create" or initial_ident is not None:
        return "uncertain_no_retry"
    # Empty complete inventory AND newly committed claim. No external mailbox
    # user can be fenced by this fixture; a real rollout needs operator control.
    try:
        ident=mailbox.save(packet)
        if not isinstance(ident,str) or not re.fullmatch(r"[0-9]{1,24}",ident):
            raise ValueError("invalid synthetic acknowledgement")
    except Exception:
        try:
            finish(connect,key,version,"uncertain")
        except DraftConflict:
            pass  # Another session may already have recovered the exact ID.
        return "uncertain_no_retry"
    try:
        finish(connect,key,version,"created",ident)
    except DraftConflict:
        # Recovery racing with a save may have already adopted this same ID.
        if not _recover(connect,key,version,ident):
            return "journal_conflict_review_only"
    # Read both folders again. A sent/mismatched/duplicate record never gets
    # confirmed, even if a numeric acknowledgement was returned.
    status,observed=_inspect(mailbox,packet)
    return "draft_verified_no_send" if status=="exact_existing_draft" and observed==ident else "draft_readback_review_only"
