"""Consume one supervised acquisition packet; prepare/audit privately, no writes.

Uses the existing native-format, classification, deduction and prior-history
readers. All inputs must be independently acquired under appropriate scoped
permissions. Pins and operator observations establish documentary consistency,
not portal authenticity, entitlement, current independent credit or payment.
"""
from datetime import date,datetime
from hashlib import sha256
from pathlib import Path
import json

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_acquisition_plan import review_acquisition_plan,MAX_REQUEST
from am_hub_fiscal_iva_deduction_replay import source,MAX_BYTES as DEDUCTION_MAX
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prefiling_readiness import (FORMAT as PREFILING_FORMAT,SCOPE_NAME,
    decode_prefiling_scope,review_prefiling_packet)
from am_hub_fiscal_iva_prepare import prepare_iva
from am_hub_fiscal_iva_prior_history import review_prior_history,prior_periods,ROLES as PRIOR_ROLES
from am_hub_fiscal_iva_recurrence import PacketFiles,read_profile,MAX_PACKET,specimen
from am_hub_fiscal_drive_purchases import POLICY_NAME,MAX_MANIFEST
from am_hub_fiscal_iva_presentation_observation import decode_observation,MAX_QUERY
from am_hub_fiscal_iva_current_deduction_query import structured_review_requested, review_current_query
from am_hub_fiscal_iva_current_sct_query import structured_sct_requested, review_sct

FORMAT="AMHUB-IVA-ACQUIRED-INTAKE-1"
FORMAT_TYPED="AMHUB-IVA-ACQUIRED-INTAKE-2"
AUDIT_FORMAT="AMHUB-IVA-ACQUIRED-PRIVATE-AUDIT-1"
MAX_CAPTURE=65536
LEDGER_ROLES=("ventas_raw","compras_raw")
DEDUCTION_ROLES=("source_ret","source_perc")


def _need(ok):
    if not ok:raise ValueError("acquired_packet_unverified")


def _digest(raw):return sha256(raw).hexdigest()


def _encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),default=str,allow_nan=False).encode()


def _held(stage,**extra):
    return dict(mode="IVA_ACQUIRED_INTAKE_ONLY",disposition="HOLD",stage=stage,calculation="HOLD",
                authority_verified=False,eligibility_verified=False,source_authority_verified=False,
                independent_availability_verified=False,prior_applied_usage_verified=False,
                presentacion_allowed=False,import_allowed=False,vep_allowed=False,draft_allowed=False,
                payment_allowed=False,external_actions=0,**extra)


class _Pins:
    """Read reviewed bytes once, with distinct role pins; no path search."""
    def __init__(self,pins):
        self.pins=set(pins)
        self.locations=set()
        self.records=[]
        self.total=0
    def read(self,folder,spec,*,limit=10_000_000,extension=None):
        specimen(spec)
        _need(extension is None or spec["name"].lower().endswith(extension))
        location=(Path(folder),spec["name"].casefold())
        _need(spec["sha256"] not in self.pins and location not in self.locations)
        raw=read_private(folder,spec["name"],limit=limit)
        _need(_digest(raw)==spec["sha256"])
        self.pins.add(spec["sha256"])
        self.locations.add(location)
        self.records.append((folder,dict(spec),limit))
        self.total+=len(raw)
        _need(self.total<=160_000_000)
        return raw
    def recheck(self):
        # Do not issue an audit for a changed top-level capture. Original
        # subpacket readers retain their own independent nested pins.
        for folder,spec,limit in self.records:
            _need(_digest(read_private(folder,spec["name"],limit=limit))==spec["sha256"])


def _capture(folder,pins,item,*,extension,limit=10_000_000):
    """One source and distinct contemporaneous operator-review evidence."""
    if item is None:return None,"missing",None
    _need(type(item) is dict and set(item)=={"coverage","file","review"}
          and item["coverage"] in ("complete","partial","no_rows_observed"))
    reviewed=pins.read(folder,item["review"])
    if item["coverage"]=="no_rows_observed":
        _need(item["file"] is None)
        return None,"no_rows_not_zero",reviewed
    raw=pins.read(folder,item["file"],limit=limit,extension=extension)
    return raw,("captured_pin_only" if item["coverage"]=="complete" else "partial"),reviewed


def review_acquired_intake(case_dir,source_dir,policy_dir,capture_bytes,*,today=None,history_dir=None,
                           drive_manifest_bytes=None,drive_source_dir=None,include_private_audit=False,
                           _reserved_selection_pin=None):
    """Review exact current captures and optionally stage private artifact in memory.

    No nonempty source is invented for an observed no-row query; no partial
    calculation. Preparer can classify captured originals even while deduction
    entitlement, independent availability and filing remain blocked.
    """
    stage="capture_manifest"
    try:
        today=datetime.now(TZ).date() if today is None else today
        _need(type(today) is date and type(capture_bytes) is bytes and 0<len(capture_bytes)<=MAX_CAPTURE
              and type(include_private_audit) is bool
              and (drive_source_dir is None or drive_manifest_bytes is not None))
        doc=read_unique_json(capture_bytes)
        _need(type(doc) is dict and set(doc)=={"format","plan","scope_sha256","period","observed_on","unfiled",
              "profile","sources","deductions","prior_history","current_balances","prepare_request"}
              and doc["format"] in (FORMAT,FORMAT_TYPED) and doc["observed_on"]==today.isoformat()
              and type(doc["sources"]) is dict and set(doc["sources"])==set(LEDGER_ROLES)
              and type(doc["deductions"]) is dict and set(doc["deductions"])==set(DEDUCTION_ROLES))
        stage="plan_scope"
        plan_spec=doc["plan"];specimen(plan_spec)
        plan_bytes=read_private(case_dir,plan_spec["name"],limit=MAX_REQUEST)
        _need(_digest(plan_bytes)==plan_spec["sha256"])
        plan=review_acquisition_plan(case_dir,policy_dir,plan_bytes,today=today)
        if plan["disposition"]!="operator_plan_only":
            return _held(stage,plan_state=plan["reason"])
        request=read_unique_json(plan_bytes)
        scope_bytes=read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST)
        _need(_digest(scope_bytes)==request["scope_sha256"]==doc["scope_sha256"]
                and doc["period"]==plan["period"])
        scope=decode_prefiling_scope(scope_bytes);data=read_unique_json(scope_bytes)
        _need(scope.period==doc["period"])
        policy_raw=read_private(policy_dir,POLICY_NAME,limit=MAX_MANIFEST)
        _need(_digest(policy_raw)==request["policy_sha256"])
        expected_scope=dict(client=data["client"],profile=data["profile"],owner=scope.owner,period=scope.period)
        reserved=(_digest(capture_bytes),plan_spec["sha256"],doc["scope_sha256"],request["policy_sha256"])
        if _reserved_selection_pin is not None:
            # The containing names-only selection is a distinct private
            # role, never an evidence file (even in a nested profile/history).
            specimen(dict(name="selection",sha256=_reserved_selection_pin))
            reserved+=(_reserved_selection_pin,)
        pins=_Pins(reserved)
        _need(len(pins.pins)==len(reserved))
        stage="unfiled_gate"
        uf=doc["unfiled"]
        _need(type(uf) is dict and set(uf)=={"status","review"}
              and uf["status"] in ("unfiled_observed","already_filed","uncertain"))
        observed=pins.read(case_dir,uf["review"])
        # The optional structured observation is checked on EVERY intake
        # re-entry, not only during name selection. Legacy observations
        # retain their previous documentary-only semantics.
        strict=None
        if doc["format"]==FORMAT_TYPED and uf["review"]["name"].lower().endswith(".json"):
            strict=decode_observation(observed,owner=scope.owner,period=scope.period,
                scope_sha256=doc["scope_sha256"],today=today,status=uf["status"],required=False)
            if strict is not None:pins.read(case_dir,strict["query_evidence"],limit=MAX_QUERY)
        if uf["status"]!="unfiled_observed":
            if strict is not None:
                _need(_digest(read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST))==doc["scope_sha256"]
                      and _digest(read_private(policy_dir,POLICY_NAME,limit=MAX_MANIFEST))==request["policy_sha256"]
                      and _digest(read_private(case_dir,plan_spec["name"],limit=MAX_REQUEST))==plan_spec["sha256"])
                pins.recheck()
            return _held(stage,reported_status=uf["status"],handoff="historical_review_only_if_separately_authorized")
        # No subsequent acquisition or input is read before the exact first gate.
        stage="current_sources"
        states={}
        typed=doc["format"]==FORMAT_TYPED;typed_counts={}
        profile=doc["profile"]
        if profile is None:states["profile"]="missing"
        else:
            profile_raw=pins.read(source_dir,profile,limit=MAX_PACKET,extension=".json")
            read_profile(PacketFiles(source_dir),profile,expected_scope,today)
            if typed:
                profile_doc=read_unique_json(profile_raw)
                for name in ("registration_evidence","normative_evidence"):
                    pins.read(source_dir,profile_doc[name])
            states["profile"]="reviewed_reference_only"
        if typed:
            from am_hub_fiscal_iva_typed_sources import review_typed_ledger,MAX_REVIEW,XLSX,ZIP
            for role in LEDGER_ROLES:
                spec=doc["sources"][role]
                if spec is None:states[role]="missing";continue
                _need(type(spec) is dict and set(spec)=={"source_kind","file","review","query_evidence"} and spec["source_kind"] in (ZIP,XLSX))
                raw=pins.read(source_dir,spec["file"],extension=".xlsx" if spec["source_kind"]==XLSX else ".zip")
                reviewed=pins.read(source_dir,spec["review"],limit=MAX_REVIEW,extension=".json")
                observation=pins.read(source_dir,spec["query_evidence"])
                audited=review_typed_ledger(raw=raw,source_kind=spec["source_kind"],role=role,owner=scope.owner,period=scope.period,observed_on=today,review_bytes=reviewed,query_evidence_bytes=observation)
                if audited["disposition"]=="HOLD":return _held("typed_current_source",role=role)
                states[role]=audited["disposition"]
                typed_counts[role]=dict(count=audited["count"],exceptions=audited["document_exceptions"],source_kind=audited["source_kind"])
        else:
            for role in LEDGER_ROLES:
                _,states[role],_=_capture(source_dir,pins,doc["sources"][role],extension=".zip")
        # Deliberately do not treat a different layout or partial source as
        # complete. Maintain independent source evidence flags below.
        pre=None;prefiling=None;prepared=None
        if states["profile"]=="reviewed_reference_only" and all(states[x]=="captured_pin_only" for x in LEDGER_ROLES):
            stage="prefiling_review"
            pre=dict(format=PREFILING_FORMAT,role="admin_general",scope_sha256=doc["scope_sha256"],
                 period=scope.period,observed_on=today.isoformat(),reviewed_on=today.isoformat(),classifications=[],
                 unfiled_review=dict(status="unfiled_observed",observed_on=today.isoformat(),sha256=uf["review"]["sha256"]),
                 profile_review_sha256=profile["sha256"],
                 files={k:dict(doc["sources"][k]["file"],review_sha256=doc["sources"][k]["review"]["sha256"]) for k in LEDGER_ROLES})
            pre_bytes=_encode(pre)
            drive_args=dict(drive_policy_dir=policy_dir,drive_manifest_bytes=drive_manifest_bytes,drive_source_dir=drive_source_dir)
            prefiling=review_prefiling_packet(case_dir,source_dir,pre_bytes,today=today,**drive_args)
            if prefiling["disposition"]!="pending_explicit_classifications":
                return _held(stage,source_states=states,prefiling_state=prefiling["disposition"])
            if doc["prepare_request"] is not None:
                stage="native_preparation"
                requested=pins.read(source_dir,doc["prepare_request"],limit=MAX_PACKET,extension=".json")
                # Existing runner binds exact scope, source ZIP, profile,
                # evidence, rules and Drive policy; no new classification rule.
                prepared=prepare_iva(case_dir,source_dir,requested,pre_bytes,today=today,
                            include_private_lineage=include_private_audit,**drive_args)
        stage="deduction_sources"
        counts={}
        for role in DEDUCTION_ROLES:
            item=doc["deductions"][role]
            raw,states[role],reviewed=_capture(source_dir,pins,item,extension=".xlsx",limit=DEDUCTION_MAX)
            if states[role]=="captured_pin_only":
                # Explicit V2 query format: validate independent reviewed
                # proof for nonempty and empty inventories, before history.
                if typed and structured_review_requested(reviewed):
                    _need(item["review"]["name"].lower().endswith(".json"))
                    rows,state=review_current_query(raw,reviewed,owner=scope.owner,period=scope.period,
                        today=today,scope_sha256=doc["scope_sha256"],role=role,
                        read_proof=lambda ref:pins.read(source_dir,ref))
                    states[role]=state
                    counts[role]=len(rows)  # documentary row count, never currency/eligibility
                    continue
                try:
                    inventory=source(raw,"ret" if role=="source_ret" else "perc",scope.period,today)
                    counts[role]=len(inventory)
                    states[role]="source_inventory_only_owner_and_eligibility_unverified"
                except Exception:
                    states[role]="unsupported_or_unverified_inventory"
        stage="prior_history"
        prior=None
        if doc["prior_history"] is not None:
            _need(history_dir is not None)
            raw=pins.read(history_dir,doc["prior_history"],limit=MAX_REQUEST,extension=".json")
            m=read_unique_json(raw)
            _need(m.get("owner_cuit")==scope.owner and m.get("target_period")==scope.period)
            # The existing reviewer validates all five periods, original
            # DDJJ/acuse, applied/detail cardinality and cross-period groups.
            folders={p:{role:Path(history_dir)/p for role in PRIOR_ROLES} for p in prior_periods(scope.period)}
            prior=review_prior_history(folders,raw,expected_manifest_sha256=doc["prior_history"]["sha256"],today=today)
            states["prior_history"]=prior["disposition"]
            if typed and prior["disposition"]=="historical_five_period_documentary_match":
                # The historical reader already verifies every original byte.
                # Reserve its exact manifest pins so a current proof cannot
                # also serve as a prior-file or later balance observation.
                prior_pins=[spec["sha256"] for period in m["periods"].values() for spec in period["files"].values()]
                _need(len(set(prior_pins))==len(prior_pins) and not pins.pins.intersection(prior_pins))
                pins.pins.update(prior_pins)
        else:states["prior_history"]="missing"
        stage="current_balances"
        sct_coverage=None
        if doc["current_balances"] is not None:
            # No existing validator proves current independent availability
            # from arbitrary SCT screenshots/notes. Keep only a reviewed
            # source pin; do not parse/pay from an unsupported layout.
            balance_raw=pins.read(source_dir,doc["current_balances"])
            states["current_balances"]="pinned_document_only_independent_availability_unverified"
            if typed and structured_sct_requested(balance_raw):
                _need(doc["current_balances"]["name"].lower().endswith(".json"))
                expected=dict(owner=scope.owner,period=scope.period,observed_on=today.isoformat(),scope_sha256=doc["scope_sha256"])
                sct_coverage=review_sct(balance_raw,scope=expected,today=today,read_proof=lambda ref:pins.read(source_dir,ref))
                states["current_balances"]="scoped_sct_queries_documentary_only"
        else:states["current_balances"]="missing"
        stage="final_scope_and_policy"
        _need(_digest(read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST))==doc["scope_sha256"]
              and _digest(read_private(policy_dir,POLICY_NAME,limit=MAX_MANIFEST))==request["policy_sha256"]
              and _digest(read_private(case_dir,plan_spec["name"],limit=MAX_REQUEST))==plan_spec["sha256"])
        pins.recheck()
        prep_state="not_requested" if doc["prepare_request"] is None else "awaiting_complete_current_sources"
        if prepared is not None:prep_state=prepared["disposition"]
        preview_state=(prefiling["disposition"] if prefiling is not None else
                       "typed_inventory_review_only_prefiling_format_not_yet_supported" if typed else "awaiting_exact_current_sources")
        if typed and doc["prepare_request"] is not None:prep_state="HOLD_typed_prefiling_manifest_not_yet_supported"
        gate=prefiling.get("purchase_source_gate","HOLD_policy_not_checked") if prefiling is not None else "HOLD_policy_not_checked"
        # The packet is a documentary inventory, not a completed preliquidation.
        result=dict(_held("audit_inventory"),disposition="acquired_documentary_review_only",
                   source_states=states,deduction_source_rows=counts,prefiling_state=preview_state,
                   preparation_state=prep_state,purchase_source_gate=gate,
                   initial_missing_classifications=prefiling.get("missing_classifications") if prefiling else None,
                   production_action_readiness={
                       "calculation":"HOLD_requires_restricted_current_authority_eligibility_deduction_uses_independent_availability",
                       "filing":"HOLD_requires_separate_verified_filing_authorization_and_live_submission_path",
                       "vep":"HOLD_requires_verified_filing_and_independent_payable_balance",
                       "draft":"HOLD_requires_official_filed_pair_current_payment_state_and_reviewed_notice",
                   })
        if typed:result["typed_source_inventory"]=typed_counts
        if sct_coverage is not None:result["sct_query_coverage"]=sct_coverage
        if prepared is not None:
            # Only aggregate counts in normal output; no raw document facts.
            result["preparation_exceptions"]=prepared.get("exception_rows")
            result["preparation_exception_counts"]=prepared.get("exception_counts",{})
            result["preparation_document_exception_counts"]=prepared.get("document_exception_counts",{})
        if include_private_audit:
            artifact=dict(format=AUDIT_FORMAT,capture_sha256=_digest(capture_bytes),capture=doc,
                prefiling_manifest=pre,prepared_private_lineage=(prepared or {}).get("private_lineage"),
                preparation_lineage_sha256=(prepared or {}).get("lineage_sha256"),
                source_states=states,deduction_source_rows=counts,prior_history_documentary_review=prior,
                action_readiness=result["production_action_readiness"])
            result["private_audit_sha256"]=_digest(_encode(artifact))
            result["private_audit"]=artifact
        return result
    except Exception:
        return _held(stage)
