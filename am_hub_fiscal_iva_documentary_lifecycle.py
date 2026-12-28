"""Read-only routing of exact typed IVA preparation and archived filing evidence.

Never treat an archived document as current issuer state or a prior mail as
proof of delivery. No cached report is trusted, no writer is imported here.
"""
from datetime import date, datetime
from email import policy
from email.parser import BytesParser
from hashlib import sha256
import re

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_acquired_intake import FORMAT_TYPED, MAX_CAPTURE, _Pins, review_acquired_intake
from am_hub_fiscal_iva_acquisition_plan import MAX_REQUEST
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME, decode_prefiling_scope
from am_hub_fiscal_iva_typed_technical import review_typed_technical, _refs
from am_hub_fiscal_recovered_iva_payment_review import review_archived_iva_payment, _observed_original_pair
from am_hub_fiscal_iva_sct_movement import _pdf, review_sct_filed_movement
from am_hub_fiscal_iva_presentation_observation import strict_evidence_pins

FORMAT="AMHUB-IVA-DOCUMENTARY-LIFECYCLE-1"
ADDRESS=r"[A-Za-z0-9_.+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
MAX_MAIL=30_000_000


def _pin(raw):return sha256(raw).hexdigest()


def _need(ok):
    if not ok:raise ValueError("documentary_lifecycle_unverified")


def _hold(stage,**extra):
    return dict(mode="IVA_DOCUMENTARY_LIFECYCLE_ONLY",disposition="HOLD",stage=stage,
        writer_enabled=False,authority_verified=False,current_filing_verified=False,
        source_completeness_verified=False,eligibility_verified=False,current_sct_verified=False,
        payment_verified=False,fiscal_imputation_verified=False,mailbox_verified=False,
        new_ddjj_allowed=False,new_vep_allowed=False,new_draft_allowed=False,send_allowed=False,
        payment_allowed=False,card_closure_allowed=False,external_actions=0,**extra)


def _mail_attachment_evidence(raw,spec,pins,*,filed_at,observed_on):
    """Positive exact PDF match only; no mailbox search/absence/delivery claim.

    A scoped operator archive may represent a draft or a sent copy. The
    serialized MIME message alone cannot authenticate that folder assertion.
    """
    _need(type(raw) is bytes and 0<len(raw)<=MAX_MAIL)
    message=BytesParser(policy=policy.default).parsebytes(raw)
    parts=list(message.walk())
    _need(len(parts)<=50 and not any(p.defects for p in parts))
    for label in ("From","To","Date","Subject","Message-ID"):
        _need(len(message.get_all(label,[]))==1 and not message[label].defects)
    for label,key in (("From","sender"),("To","recipient")):
        values=message[label].addresses
        _need(len(values)==1 and values[0].addr_spec==spec[key])
    _need(not any(message.get_all(k) for k in ("Bcc","Cc","Resent-From","Resent-To","Resent-Date","Resent-Message-ID")))
    dt=message["Date"].datetime
    _need(dt.utcoffset() is not None and filed_at.replace(tzinfo=TZ)<=dt and dt.astimezone(TZ).date()<=observed_on
          and re.fullmatch(r"<[^<>\s]+@[^<>\s]+>",str(message["Message-ID"])) is not None)
    found=set();unknown=0;seen=set()
    for p in parts:
        if p.is_multipart():
            _need(p.get_content_maintype()=="multipart")
            continue
        disposition=p.get_content_disposition()
        filename=p.get_filename()
        if disposition=="attachment" or filename is not None:
            _need(disposition=="attachment" and p.get_content_type()=="application/pdf" and filename is not None
                  and filename.lower().endswith(".pdf"))
            data=p.get_payload(decode=True)
            _need(type(data) is bytes and data.startswith(b"%PDF-") and len(data)<=10_000_000 and not p.defects)
            digest=_pin(data);_need(digest not in seen);seen.add(digest)
            matched=[k for k,v in pins.items() if v==digest]
            if matched:found.add(matched[0])
            else:unknown+=1
        else:_need(p.get_content_type() in ("text/plain","text/html") and disposition in (None,"inline"))
    _need("ddjj" in found)
    return dict(archived_folder_assertion=spec["folder"],exact_filing_attachment_observed=True,
                exact_matching_attachment_roles=sorted(found),other_pdf_attachments=unknown,
                delivery_verified=False,duplicate_notice_reconciliation_required=True)


def review_documentary_lifecycle(case_dir,source_dir,policy_dir,lifecycle_bytes,capture_bytes,
        *,today=None,technical_request_bytes=None,recurrence_bytes=None,history_dir=None,
        drive_manifest_bytes=None,drive_source_dir=None,archive_dir=None,_reserved_selection_pin=None):
    """One explicit scope, current observation and optional separate archive.

    For an already-filed observation, never reopen the preparation source
    inventory. For an unfiled observation, reject any archive contradiction
    before running the exact typed technical validator. No stage grants an
    action even when a document or an old notice is positively matched.
    """
    stage="lifecycle_manifest"
    base={}
    try:
        today=datetime.now(TZ).date() if today is None else today
        _need(type(today) is date and type(lifecycle_bytes) is bytes and 0<len(lifecycle_bytes)<=MAX_REQUEST
              and type(capture_bytes) is bytes and 0<len(capture_bytes)<=MAX_CAPTURE)
        obj=read_unique_json(lifecycle_bytes)
        _need(type(obj) is dict and set(obj)=={"format","capture_sha256","scope_sha256","technical_sha256","archive"}
              and obj["format"]==FORMAT and obj["capture_sha256"]==_pin(capture_bytes)
              and obj["technical_sha256"]==(None if technical_request_bytes is None else _pin(technical_request_bytes)))
        cap=read_unique_json(capture_bytes)
        _need(cap["format"]==FORMAT_TYPED and cap["scope_sha256"]==obj["scope_sha256"]
              and cap["prepare_request"] is None)
        stage="current_observation"
        acquired=review_acquired_intake(case_dir,source_dir,policy_dir,capture_bytes,today=today,history_dir=history_dir,
                _reserved_selection_pin=_reserved_selection_pin)
        if (acquired["disposition"]!="acquired_documentary_review_only"
                and acquired.get("reported_status") not in ("already_filed","uncertain")):
            return _hold(stage,observation_stage=acquired["stage"])
        raw=read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST)
        _need(_pin(raw)==obj["scope_sha256"])
        selected=decode_prefiling_scope(raw)
        status=cap["unfiled"]["status"]
        if status=="uncertain":return _hold(stage,filing_observation="uncertain")
        if status=="unfiled_observed":
            if obj["archive"] is not None or archive_dir is not None:
                return _hold("contradictory_archive",filing_observation="unfiled_observed")
            if technical_request_bytes is None or recurrence_bytes is None:
                return _hold("technical_missing",filing_observation="unfiled_observed")
            stage="technical_preparation"
            result=review_typed_technical(case_dir,source_dir,policy_dir,technical_request_bytes,capture_bytes,
                recurrence_bytes,today=today,history_dir=history_dir,drive_manifest_bytes=drive_manifest_bytes,
                drive_source_dir=drive_source_dir,_reserved_selection_pin=_reserved_selection_pin)
            return _hold(stage,filing_observation="unfiled_observed",technical_disposition=result["disposition"],
                technical_stage=result["stage"],technical=result)
        _need(status=="already_filed" and acquired.get("reported_status")=="already_filed"
              and acquired["stage"]=="unfiled_gate")
        base=dict(filing_observation="already_filed_reported",duplicate_filing_reconciliation_required=True)
        if obj["archive"] is None:return _hold("archive_missing",**base)
        stage="archive_scope"
        _need(archive_dir is not None and technical_request_bytes is None and recurrence_bytes is None
              and drive_manifest_bytes is None and drive_source_dir is None)
        archive=obj["archive"]
        _need(type(archive) is dict and set(archive)=={"scope_sha256","reference","observed_on","files","mail"}
              and archive["scope_sha256"]==obj["scope_sha256"])
        observed=date.fromisoformat(archive["observed_on"])
        _need(observed.isoformat()==archive["observed_on"] and observed<=today)
        files=archive["files"]
        _need(type(files) is dict and {"ddjj","acuse"}<=set(files)<={"ddjj","acuse","payment","vep","sct_movement"})
        # Explicit archive scope plus globally distinct role pins. Current
        # unfiled/plan/source/profile evidence may never stand in for a PDF.
        existing={_pin(lifecycle_bytes),_pin(capture_bytes),_pin(raw),*_refs(cap)}
        if _reserved_selection_pin is not None:
            _need(_reserved_selection_pin not in existing)
            existing.add(_reserved_selection_pin)
        proof_pins=strict_evidence_pins(case_dir,cap,owner=selected.owner,today=today)
        _need(not proof_pins.intersection(existing))
        existing.update(proof_pins)
        plan=read_unique_json(read_private(case_dir,cap["plan"]["name"],limit=MAX_REQUEST))
        existing.add(plan["policy_sha256"])
        reader=_Pins(existing)
        stage="archived_filing_payment"
        documents={k:reader.read(archive_dir,v,extension=".pdf") for k,v in files.items()}
        pins={k:v["sha256"] for k,v in files.items()}
        scope_args=dict(owner=selected.owner,period=selected.period,reference=archive["reference"],observed_on=observed,today=today)
        pair=review_archived_iva_payment({k:documents[k] for k in ("ddjj","acuse")},
            {k:pins[k] for k in ("ddjj","acuse")},**scope_args)
        payment_docs={k:v for k,v in documents.items() if k!="sct_movement"}
        payment_pins={k:pins[k] for k in payment_docs}
        report=review_archived_iva_payment(payment_docs,payment_pins,**scope_args)
        # A conflicting optional payment/vep cannot erase independently
        # observed filing paperwork. Keep both results; neither is current.
        if not pair["filing_document_matched"]:
            return _hold(stage,**base,archive_review=report)
        base["archived_filing_pair_document_matched"]=True
        if "vep" in documents or "payment" in documents:
            base["optional_document_review_conflict"]=(not report["filing_document_matched"]
                or report.get("old_vep_declared_amount_or_timing_conflict") is True)
        base["archive_review"]=report
        # The historical SCT movement is not an account-current/payable
        # query. Reuse only the narrow observed credit layout and preserve
        # all holds. Its monetary result must never enter the outward summary.
        if "sct_movement" in documents:
            movement=review_sct_filed_movement(documents["sct_movement"],documents["ddjj"],documents["acuse"],
                owner=selected.owner,period=selected.period,expected_reference=archive["reference"],
                observed_on=observed,today=today,pins={k:pins[k] for k in ("sct_movement","ddjj","acuse")})
            contextual=(movement.get("disposition")=="filing_recorded_contextual_match"
                        and movement.get("contextual_corroboration") is True
                        and movement.get("sct_transaction_linked") is False
                        and movement.get("sct_sequence_linked") is False
                        and movement.get("current_availability_verified") is False
                        and movement.get("authority_verified") is False
                        and movement.get("eligibility_verified") is False
                        and movement.get("reported_only") is True)
            base["archived_sct_context_matched"]=contextual
            base["archived_sct_context_conflict"]=not contextual
        mail_state="not_observed"
        mail_result=None
        if archive["mail"] is not None and pair["filing_document_matched"]:
            stage="archive_mail"
            m=archive["mail"]
            _need(type(m) is dict and set(m)=={"folder","sender","recipient","file","folder_review"}
                  and m["folder"] in ("drafts","sent")
                  and all(type(m[k]) is str and re.fullmatch(ADDRESS,m[k]) for k in ("sender","recipient")))
            reader.read(archive_dir,m["folder_review"])
            mail_raw=reader.read(archive_dir,m["file"],limit=MAX_MAIL,extension=".eml")
            filed_at,_=_observed_original_pair(_pdf(documents["ddjj"],8),_pdf(documents["acuse"],1),
                selected.owner,selected.period,archive["reference"])
            mail_result=_mail_attachment_evidence(mail_raw,m,payment_pins,filed_at=filed_at,observed_on=observed)
            mail_state="archive_match_operator_only"
        stage="final_recheck"
        reader.recheck()
        _need(read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST)==raw and
              review_acquired_intake(case_dir,source_dir,policy_dir,capture_bytes,today=today,history_dir=history_dir,
                _reserved_selection_pin=_reserved_selection_pin)==acquired)
        return _hold("archived_documentary_only",**base,mail_state=mail_state,
                     archived_mail=mail_result)
    except Exception:
        # Keep the observed duplicate signal even if optional evidence is
        # malformed, but never return matched documents before recheck.
        if base.get("duplicate_filing_reconciliation_required"):
            return _hold(stage,filing_observation="already_filed_reported",
                duplicate_filing_reconciliation_required=True)
        return _hold(stage)
