"""Typed-original IVA technical candidate, not a liquidation or authority.

Never sum an unresolved inventory. The existing recurrence engine is the
only source of treatment proposals; exact accepted historical items or
standing criteria are reused without reclassifying every known invoice.
"""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from collections import Counter

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_acquired_intake import (review_acquired_intake, FORMAT_TYPED,
    LEDGER_ROLES, MAX_CAPTURE)
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope, SCOPE_NAME
from am_hub_fiscal_iva_acquisition_plan import MAX_REQUEST
from am_hub_fiscal_iva_recurrence import PacketFiles, propose_recurrence, MAX_PACKET, money, specimen
from am_hub_fiscal_iva_typed_sources import ZIP
from am_hub_fiscal_iva_presentation_observation import strict_evidence_pins
from am_hub_fiscal_iva_current_deduction_query import query_evidence_pins
from am_hub_fiscal_iva_current_sct_query import sct_evidence_pins
from am_hub_fiscal_drive_purchases import POLICY_NAME, MAX_MANIFEST, policy_for_client, review_packet

FORMAT="AMHUB-IVA-TYPED-TECHNICAL-1"
ZERO=Decimal("0.00")
CANDIDATES={"sale_debit":"ventas_raw","purchase_candidate_cf":"compras_raw",
            "included_no_credit":"compras_raw","documented_excluded":"compras_raw"}


def _need(ok):
    if not ok:raise ValueError("technical_packet_unverified")


def _pin(raw):return sha256(raw).hexdigest()


def _hold(stage,**extra):
    return dict(mode="IVA_TYPED_TECHNICAL_CANDIDATE_ONLY",disposition="HOLD",stage=stage,
        calculation="HOLD",writer_enabled=False,authority_verified=False,eligibility_verified=False,
        source_authority_verified=False,independent_availability_verified=False,prior_applied_usage_verified=False,
        presentacion_allowed=False,import_allowed=False,vep_allowed=False,draft_allowed=False,
        payment_allowed=False,external_actions=0,**extra)


def _refs(obj):
    if type(obj) is dict:
        if set(obj)=={"name","sha256"}:yield obj["sha256"]
        else:
            for value in obj.values():yield from _refs(value)
    elif type(obj) is list:
        for value in obj:yield from _refs(value)


def review_typed_technical(case_dir, source_dir, policy_dir, request_bytes, capture_bytes, recurrence_bytes,
                           *, today=None, history_dir=None, drive_manifest_bytes=None, drive_source_dir=None,
                           _reserved_selection_pin=None):
    """One closed typed packet, same private source/scope/policy/recurrence.

    Aggregates are documentary candidates only and not a balance. In
    particular, potential purchase credit is not verified computable credit.
    No authority, deduction eligibility, carry balance, payable, current
    submission status or write is inferred from this operation.
    """
    stage="request"
    try:
        today=datetime.now(TZ).date() if today is None else today
        _need(type(today) is date and type(request_bytes) is bytes and 0<len(request_bytes)<=MAX_REQUEST
              and type(capture_bytes) is bytes and 0<len(capture_bytes)<=MAX_CAPTURE
              and type(recurrence_bytes) is bytes and 0<len(recurrence_bytes)<=MAX_PACKET
              and (drive_source_dir is None or drive_manifest_bytes is not None))
        _need(drive_manifest_bytes is None or type(drive_manifest_bytes) is bytes and 0<len(drive_manifest_bytes)<=MAX_MANIFEST)
        request=read_unique_json(request_bytes)
        expected=dict(format=FORMAT,capture_sha256=_pin(capture_bytes),recurrence_sha256=_pin(recurrence_bytes),
            drive_manifest_sha256=None if drive_manifest_bytes is None else _pin(drive_manifest_bytes))
        packet_pins={_pin(request_bytes),_pin(capture_bytes),_pin(recurrence_bytes),
                     *([] if drive_manifest_bytes is None else [_pin(drive_manifest_bytes)])}
        _need(request==expected and len(packet_pins)==(3 if drive_manifest_bytes is None else 4))
        if _reserved_selection_pin is not None:
            specimen(dict(name="selection",sha256=_reserved_selection_pin))
            _need(_reserved_selection_pin not in packet_pins)
            packet_pins.add(_reserved_selection_pin)
        capture=read_unique_json(capture_bytes)
        _need(capture["format"]==FORMAT_TYPED and capture["prepare_request"] is None
              and not packet_pins.intersection({capture["scope_sha256"],*_refs(capture)}))
        stage="acquired_current_sources"
        acquired=review_acquired_intake(case_dir,source_dir,policy_dir,capture_bytes,today=today,history_dir=history_dir,
            _reserved_selection_pin=_reserved_selection_pin)
        if acquired["disposition"]!="acquired_documentary_review_only":return _hold(stage,capture_stage=acquired["stage"])
        _need(acquired["source_states"]["profile"]=="reviewed_reference_only"
              and all(acquired["source_states"][r] in ("typed_inventory_review_only","empty_export_and_observation_review_only") for r in LEDGER_ROLES))
        counts={r:acquired["typed_source_inventory"][r]["count"] for r in LEDGER_ROLES}
        stage="scope_and_policy"
        raw_scope=read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST)
        _need(_pin(raw_scope)==capture["scope_sha256"])
        selected=decode_prefiling_scope(raw_scope);scope_obj=read_unique_json(raw_scope)
        expected_scope=dict(client=scope_obj["client"],profile=scope_obj["profile"],owner=selected.owner,period=selected.period)
        _need(selected.period==capture["period"] and selected.period<today.strftime("%Y-%m"))
        observation_pins=strict_evidence_pins(case_dir,capture,owner=selected.owner,today=today)
        query_pins=query_evidence_pins(source_dir,capture,owner=selected.owner,today=today)
        sct_pins=sct_evidence_pins(source_dir,capture,owner=selected.owner,today=today)
        _need(not sct_pins.intersection(observation_pins|query_pins))
        query_pins.update(sct_pins)
        _need(not observation_pins.intersection(query_pins)
              and not (observation_pins|query_pins).intersection(packet_pins))
        observation_pins.update(query_pins)
        plan_raw=read_private(case_dir,capture["plan"]["name"],limit=MAX_REQUEST)
        _need(_pin(plan_raw)==capture["plan"]["sha256"])
        plan=read_unique_json(plan_raw)
        policy_raw=read_private(policy_dir,POLICY_NAME,limit=MAX_MANIFEST)
        _need(_pin(policy_raw)==plan["policy_sha256"] and _pin(policy_raw) not in packet_pins)
        policy=policy_for_client(policy_raw,client=expected_scope["client"],profile=expected_scope["profile"],owner=selected.owner)["decision"]
        stage="recurrence_binding"
        packet=read_unique_json(recurrence_bytes)
        _need(packet["scope"]==expected_scope and packet["observed_on"]==today.isoformat()
              and packet["profile"]==capture["profile"])
        expected_sources={role:dict(capture["sources"][role]["file"],source_kind=capture["sources"][role]["source_kind"],
            review=capture["sources"][role]["review"],query_evidence=capture["sources"][role]["query_evidence"]) for role in LEDGER_ROLES}
        _need(packet["sources"]==expected_sources)
        stage="purchase_source_gate"
        if policy=="official_only":
            _need(drive_manifest_bytes is None);gate="official_only_explicit"
        elif policy=="drive":
            if capture["sources"]["compras_raw"]["source_kind"]!=ZIP:
                return _hold(stage,reason="typed_xlsx_drive_independent_comparison_not_supported")
            if drive_manifest_bytes is None:return _hold(stage,reason="drive_required_missing")
            drive_manifest=read_unique_json(drive_manifest_bytes)
            drive_refs={*_refs(drive_manifest),drive_manifest["arca"]["review_sha256"],
                        drive_manifest["drive"]["enumeration_sha256"]}
            _need(not observation_pins.intersection(drive_refs)
                  and (_reserved_selection_pin is None or _reserved_selection_pin not in drive_refs))
            arca=drive_manifest["arca"]
            _need(arca["file"]==capture["sources"]["compras_raw"]["file"] and
                  arca["observed_on"]==today.isoformat() and arca["review_sha256"]==capture["sources"]["compras_raw"]["review"]["sha256"] and
                  arca["provenance"]=="official_zip")
            proof=review_packet(case_dir,drive_source_dir if drive_source_dir is not None else source_dir,drive_manifest_bytes,
                today=today,expected_scope=(expected_scope["client"],expected_scope["profile"],selected.owner,selected.period),
                expected_arca_sha256=expected_sources["compras_raw"]["sha256"],policy_dir=policy_dir)
            if not (proof["disposition"]=="documentary_comparison_only" and proof.get("same_capture_day") is True and
                    proof.get("source_covers_arca_asserted") is True and proof.get("source_covers_drive_asserted") is True and
                    proof.get("unique_arca")==counts["compras_raw"] and not proof.get("exceptions")):
                return _hold(stage,reason="drive_comparison_unresolved")
            gate="drive_documentary_comparison_only"
        else:return _hold(stage,reason="purchase_source_policy_unverified")
        stage="recurrence_proposals"
        reader=PacketFiles(source_dir)
        recurrence=propose_recurrence(source_dir,recurrence_bytes,today=today,_prepared_reader=reader)
        if recurrence["disposition"] not in ("recurrence_proposals_complete","recurrence_proposals_with_exceptions"):
            return _hold(stage,purchase_source_gate=gate)
        _need(recurrence["inventory_rows"]==sum(counts.values()))
        # Do not reuse separately scoped current deduction/balance/unfiled
        # evidence as invoice facts or a historical classification criterion.
        other_pins={*packet_pins,*observation_pins,_pin(raw_scope),_pin(plan_raw),_pin(policy_raw),
                    *_refs(capture["unfiled"]),*_refs(capture["deductions"]),*_refs(capture["current_balances"]),*_refs(capture["prior_history"])}
        _need(not other_pins.intersection(_pin(raw) for raw in reader.cache.values()))
        if recurrence["exception_rows"] or recurrence["disposition"]!="recurrence_proposals_complete":
            return _hold(stage,purchase_source_gate=gate,inventory_rows=recurrence["inventory_rows"],
                exception_rows=recurrence["exception_rows"],exception_counts=recurrence["exception_counts"])
        stage="complete_candidate"
        by_role=Counter();by_treatment=Counter();seen=set();amounts=Counter()
        _need(len(recurrence["proposals"])==len(recurrence["classifications"])==recurrence["inventory_rows"])
        for proposal,e in zip(recurrence["proposals"],recurrence["classifications"]):
            _need(proposal["classification"]==e and e["row_pin"] not in seen and e["treatment"] in CANDIDATES
                  and e["role"]==CANDIDATES[e["treatment"]])
            seen.add(e["row_pin"]);amount=money(e["candidate_ars"]);source_vat=money(e["source_native_vat"])
            _need(amount==source_vat and amount>ZERO if e["treatment"] in ("sale_debit","purchase_candidate_cf") else amount==ZERO)
            by_role[e["role"]]+=1;by_treatment[e["treatment"]]+=1;amounts[e["treatment"]]+=amount
        _need(all(by_role[r]==counts[r] for r in LEDGER_ROLES))
        stage="final_evidence_recheck"
        # Re-read the exact recurrence evidence and top-level capture pins.
        # No stale cached classification is returned if originals changed.
        for name,raw in reader.cache.items():
            _need(read_private(source_dir,name,limit=len(raw))==raw)
        _need(review_acquired_intake(case_dir,source_dir,policy_dir,capture_bytes,today=today,history_dir=history_dir,
            _reserved_selection_pin=_reserved_selection_pin)==acquired)
        if policy=="drive":
            _need(review_packet(case_dir,drive_source_dir if drive_source_dir is not None else source_dir,drive_manifest_bytes,
                today=today,expected_scope=(expected_scope["client"],expected_scope["profile"],selected.owner,selected.period),
                expected_arca_sha256=expected_sources["compras_raw"]["sha256"],policy_dir=policy_dir)==proof)
        return dict(_hold("documentary_technical_only"),disposition="complete_technical_candidates_only",
            purchase_source_gate=gate,inventory_rows=sum(counts.values()),classification_counts=dict(by_treatment),
            source_counts=counts,technical_candidates_ars=dict(sale_debit=str(Decimal(amounts["sale_debit"]).quantize(ZERO)),
                potential_purchase_credit=str(Decimal(amounts["purchase_candidate_cf"]).quantize(ZERO))),
            recurrence_basis_documentary_only=True,documentary_source_completeness_asserted=True,
            holds=["source_and_unfiled_observations_not_external_authority","purchase_credit_eligibility_not_verified",
                   "deductions_and_prior_use_not_verified","current_carry_and_uses_not_verified","no_tax_determination_or_payable"])
    except Exception:return _hold(stage)
