"""Current ordinary IVA documentary exception triage, not tax determination.

The existing typed candidate is re-evaluated, not trusted from a caller.
Five prior accepted inventories help detect potential collisions; neither
absence nor presence proves actual legal prior use. Current R/P XLSX omits
owner; reviewed exact query provenance remains external evidence.
"""
from collections import Counter
from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_acquired_intake import _Pins, MAX_CAPTURE
from am_hub_fiscal_iva_acquisition_plan import MAX_REQUEST
from am_hub_fiscal_iva_deduction_replay import source_perception_inventory, applied, MAX_BYTES
from am_hub_fiscal_iva_current_deduction_query import QUERY, EMPTY_STATE, empty_review_requested, review_current_query
from am_hub_fiscal_iva_historical_replay import read_private, _declared
from am_hub_fiscal_iva_presentation_observation import strict_evidence_pins
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME, decode_prefiling_scope
from am_hub_fiscal_iva_prior_history import prior_periods, review_prior_history, ROLES
from am_hub_fiscal_iva_typed_technical import review_typed_technical, _refs
from am_hub_fiscal_iva_recurrence import MAX_PACKET, PacketFiles, propose_recurrence, digest
from am_hub_fiscal_drive_purchases import POLICY_NAME, MAX_MANIFEST

FORMAT = "AMHUB-IVA-CURRENT-TRIAGE-1"
BALANCES = "AMHUB-IVA-CURRENT-SCT-QUERY-1"
ZERO = Decimal("0.00")


def _need(ok):
    if not ok:
        raise ValueError("triage_unverified")


def _hash(raw):
    return sha256(raw).hexdigest()


def _hold(stage, **extra):
    return dict(mode="IVA_CURRENT_DOCUMENTARY_TRIAGE_ONLY", disposition="HOLD", stage=stage,
                calculation="HOLD", eligibility_verified=False, authority_verified=False,
                prior_actual_use_verified=False, independent_availability_verified=False,
                allowable_deductions=None, available_technical=None, available_free=None,
                writer_enabled=False, presentacion_allowed=False, import_allowed=False,
                vep_allowed=False, draft_allowed=False, payment_allowed=False, external_actions=0, **extra)


def _digests(obj):
    # Conservative pin reservation for nested role manifests. Never interpret
    # arbitrary digests as provenance or disclose them.
    if type(obj) is dict:
        for value in obj.values():
            yield from _digests(value)
    elif type(obj) is list:
        for value in obj:
            yield from _digests(value)
    elif digest(obj):
        yield obj


def _identity(kind, row):
    if kind == "ret":
        tax, regime, agent, when, doc, cert, dtype, amount = row
    else:
        tax, regime, agent, cert, when, doc, dtype, amount = row
    # Canonical numeric-shaped certificate/document aliases are potential
    # collisions only. Never merge rows or treat textual aliases as equal.
    return ((tax, regime, agent, int(cert)), (tax, regime, agent, int(doc)),
            (tax, regime, agent, int(doc), when, dtype, amount),
            (tax, regime, agent, int(doc), dtype, amount))


def _counts(rows, historical, kind):
    old_cert, old_doc, old_full, old_undated = (set(k[i] for k in historical) for i in range(4))
    current = [_identity(kind, r) for r in rows]
    local_docs = Counter(k[1] for k in current)
    local_full = Counter(k[2] for k in current)
    gross = sum((r[-1] for r in rows if r[-1] > ZERO), ZERO)
    reversal = -sum((r[-1] for r in rows if r[-1] < ZERO), ZERO)
    return dict(rows=len(rows), observed_documentary_amounts_only=dict(gross=str(gross), reversals=str(reversal), net=str(gross-reversal)), positive_rows=sum(r[-1] > ZERO for r in rows),
                reversal_rows=sum(r[-1] < ZERO for r in rows),
                candidate_prior_certificate_rows=sum(k[0] in old_cert for k in current),
                candidate_prior_document_rows=sum(k[1] in old_doc for k in current),
                candidate_prior_full_payload_rows=sum(k[2] in old_full for k in current),
                candidate_prior_undated_payload_rows=sum(k[3] in old_undated for k in current),
                repeated_current_full_payload_rows=sum(local_full[k[2]] > 1 for k in current),
                repeated_current_document_rows=sum(local_docs[k[1]] > 1 for k in current),
                no_prior_key_hit_rows=sum(k[0] not in old_cert and k[1] not in old_doc for k in current))


def review_current_triage(case_dir, source_dir, policy_dir, history_dir, request_bytes,
                          technical_request_bytes, capture_bytes, recurrence_bytes, *,
                          today=None, drive_manifest_bytes=None, drive_source_dir=None,
                          _reserved_outer_pins=()):
    """Read one closed current packet and distinct evidence, no persistence.

    The capture's current deduction review files carry the strictly scoped
    QUERY schema. Its current_balances file carries BALANCES. The latter
    links two independent exact query captures but cannot validate monetary
    amounts from unimplemented SCT layouts. No amount is accepted from them.
    """
    stage = "request"
    try:
        today = datetime.now(TZ).date() if today is None else today
        _need(type(today) is date and all(type(raw) is bytes and 0 < len(raw) <= limit for raw, limit in
             ((request_bytes, MAX_REQUEST), (technical_request_bytes, MAX_REQUEST),
              (capture_bytes, MAX_CAPTURE), (recurrence_bytes, MAX_PACKET))))
        request = read_unique_json(request_bytes)
        _need(request == dict(format=FORMAT, technical_request_sha256=_hash(technical_request_bytes),
                              capture_sha256=_hash(capture_bytes), recurrence_sha256=_hash(recurrence_bytes)))
        capture = read_unique_json(capture_bytes)
        packet_pins = {_hash(x) for x in (request_bytes, technical_request_bytes, capture_bytes, recurrence_bytes)}
        if drive_manifest_bytes is not None:
            _need(type(drive_manifest_bytes) is bytes)
            packet_pins.add(_hash(drive_manifest_bytes))
        _need(len(packet_pins) == (4 if drive_manifest_bytes is None else 5))
        # A containing read-only workflow may additionally reserve its own
        # manifests. This can only reject role reuse; never grants authority.
        _need(type(_reserved_outer_pins) is tuple and len(_reserved_outer_pins)<=3
              and all(digest(p) for p in _reserved_outer_pins)
              and len(set(_reserved_outer_pins))==len(_reserved_outer_pins)
              and not packet_pins.intersection(_reserved_outer_pins))
        packet_pins.update(_reserved_outer_pins)
        _need(not packet_pins.intersection({capture["scope_sha256"], *_refs(capture), *_refs(read_unique_json(recurrence_bytes))}))
        stage = "technical_candidate"
        args = dict(today=today, history_dir=history_dir, drive_manifest_bytes=drive_manifest_bytes,
                    drive_source_dir=drive_source_dir)
        technical = review_typed_technical(case_dir, source_dir, policy_dir, technical_request_bytes,
                                           capture_bytes, recurrence_bytes, **args)
        if technical["disposition"] != "complete_technical_candidates_only":
            return _hold(stage, technical_stage=technical["stage"])
        scope_raw = read_private(case_dir, SCOPE_NAME, limit=MAX_REQUEST)
        _need(_hash(scope_raw) == capture["scope_sha256"])
        selected = decode_prefiling_scope(scope_raw)
        scope = dict(owner=selected.owner, period=selected.period, observed_on=today.isoformat(),
                     scope_sha256=capture["scope_sha256"])
        _need(selected.period < today.strftime("%Y-%m"))
        stage = "accepted_prior_history"
        spec = capture["prior_history"]
        if spec is None or history_dir is None:
            return _hold(stage, reason="prior_history_missing")
        hist_raw = read_private(history_dir, spec["name"], limit=MAX_REQUEST)
        _need(_hash(hist_raw) == spec["sha256"])
        hist = read_unique_json(hist_raw)
        _need(hist["owner_cuit"] == selected.owner and hist["target_period"] == selected.period)
        months = prior_periods(selected.period)
        folders = {p: {role: Path(history_dir)/p for role in ROLES} for p in months}
        prior = review_prior_history(folders, hist_raw, expected_manifest_sha256=spec["sha256"], today=today)
        if prior["disposition"] != "historical_five_period_documentary_match":
            return _hold(stage, reason="accepted_prior_inventory_unverified")
        history_pins = {item["sha256"] for period in hist["periods"].values() for item in period["files"].values()}
        all_capture_refs = {*_refs(capture), capture["scope_sha256"]}
        observation_pins = strict_evidence_pins(case_dir,capture,owner=selected.owner,today=today)
        _need(not observation_pins.intersection(packet_pins | all_capture_refs))
        all_capture_refs.update(observation_pins)
        recurrence_packet = read_unique_json(recurrence_bytes)
        reader = PacketFiles(source_dir)
        _need(propose_recurrence(source_dir, recurrence_bytes, today=today,
                                 _prepared_reader=reader)["disposition"] == "recurrence_proposals_complete")
        recurrence_refs = set(_digests(recurrence_packet)) | {_hash(raw) for raw in reader.cache.values()}
        plan_raw = read_private(case_dir, capture["plan"]["name"], limit=MAX_REQUEST)
        _need(_hash(plan_raw) == capture["plan"]["sha256"])
        plan = read_unique_json(plan_raw)
        policy_raw = read_private(policy_dir, POLICY_NAME, limit=MAX_MANIFEST)
        _need(_hash(policy_raw) == plan["policy_sha256"])
        reserved = set(_digests(plan)) | set(_digests(read_unique_json(policy_raw))) | {_hash(policy_raw)}
        if drive_manifest_bytes is not None:
            reserved.update(_digests(read_unique_json(drive_manifest_bytes)))
        _need(not packet_pins.intersection(reserved | recurrence_refs | history_pins)
              and not observation_pins.intersection(reserved | recurrence_refs | history_pins))
        _need(not history_pins.intersection(packet_pins | all_capture_refs))
        old = {"ret": [], "perc": []}
        for month in months:
            files = hist["periods"][month]["files"]
            for role in ("applied_ret", "source_perc"):
                item = files[role]
                raw = read_private(folders[month][role], item["name"], limit=MAX_BYTES)
                _need(_hash(raw) == item["sha256"])
                if role == "applied_ret":
                    old["ret"].extend(_identity("ret", r) for r in applied(raw, "ret", month, today))
                else:
                    old["perc"].extend(_identity("perc", r) for r in source_perception_inventory(raw, month, today)[1])
        # Prior DDJJ reported amounts are not gross uses or current balance.
        carry_item = hist["periods"][months[-1]]["files"]["ddjj"]
        carry_raw = read_private(folders[months[-1]]["ddjj"], carry_item["name"], limit=10_000_000)
        _need(_hash(carry_raw) == carry_item["sha256"])
        carry = _declared(carry_raw)
        stage = "current_deduction_queries"
        # Existing capture validates outer role pins. New nested query
        # evidence cannot recycle any other current or historical artifact.
        pins = _Pins(packet_pins | history_pins | all_capture_refs | recurrence_refs | reserved)
        counts = {}
        for role, kind in (("source_ret", "ret"), ("source_perc", "perc")):
            item = capture["deductions"][role]
            if item is None or item["coverage"] != "complete":
                return _hold(stage, reason="missing_partial_or_no_rows_not_zero", role=role)
            raw = read_private(source_dir, item["file"]["name"], limit=MAX_BYTES)
            review_raw = read_private(source_dir, item["review"]["name"], limit=MAX_REQUEST)
            _need(_hash(raw) == item["file"]["sha256"] and _hash(review_raw) == item["review"]["sha256"])
            if empty_review_requested(review_raw):
                _need(item["review"]["name"].lower().endswith(".json"))
            rows, source_state = review_current_query(raw,review_raw,owner=selected.owner,period=selected.period,
                today=today,scope_sha256=capture["scope_sha256"],role=role,
                read_proof=lambda ref:pins.read(source_dir,ref))
            counts[role] = _counts(rows, old[kind], kind)
            counts[role]["source_observation"] = source_state
            if source_state == EMPTY_STATE:
                # A zero-row document records zero rows, not an amount that
                # can be applied, deducted or treated as available credit.
                counts[role]["observed_documentary_amounts_only"] = None
        stage = "current_sct_queries"
        item = capture["current_balances"]
        if item is None:
            return _hold(stage, reason="current_balance_and_uses_missing")
        bundle = read_private(source_dir, item["name"], limit=MAX_REQUEST)
        _need(_hash(bundle) == item["sha256"])
        b = read_unique_json(bundle)
        _need(type(b) is dict and set(b) == {"format", "scope", "origin_period_through", "balance_query", "uses_query"}
              and b["format"] == BALANCES and b["scope"] == scope and b["origin_period_through"] == months[-1])
        for role in ("balance_query", "uses_query"):
            q = b[role]
            _need(type(q) is dict and set(q) == {"coverage", "evidence", "tax", "establishment", "query_from", "query_through"} and
                  q["coverage"] in ("complete_reviewed", "partial", "no_rows_observed") and
                  q["tax"] == "30" and type(q["establishment"]) is int and q["establishment"] == 0)
            first = date.fromisoformat(q["query_from"])
            last = date.fromisoformat(q["query_through"])
            _need(first.isoformat() == q["query_from"] and last.isoformat() == q["query_through"] and
                  first <= last <= today)
            if role == "balance_query":
                _need(last.strftime("%Y-%m") == months[-1] and last.day == monthrange(last.year, last.month)[1] and first.day == 1 and
                      first.strftime("%Y-%m") <= months[0])
            else:
                _need(last == today and first <= date.fromisoformat(months[-1]+"-01"))
            pins.read(source_dir, q["evidence"])
        stage = "final_recheck"
        pins.recheck()
        _need(review_typed_technical(case_dir, source_dir, policy_dir, technical_request_bytes,
                                     capture_bytes, recurrence_bytes, **args) == technical)
        # Typed recheck covers current top-level and history pins, including
        # accepted pair contents and original current export sources.
        return _hold("documentary_triage", disposition_detail="review_current_exceptions_only",
            deduction_triage=counts, historical_period_count=len(months),
            previous_filing_reported_only=dict(technical=str(carry["tecnico_favor"]), free=str(carry["libre_favor"])),
            sct_query_coverage={role: b[role]["coverage"] for role in ("balance_query", "uses_query")},
            holds=["source_owner_and_query_review_external", "current_certificate_eligibility_not_proven",
                   "five_month_prior_inventory_not_complete_legal_history", "no_hit_not_proof_unused",
                   "prior_perception_applied_certificate_absent", "signed_reversals_require_linkage",
                   "customs_and_special_regimes_not_proven", "current_sct_layout_and_movements_unverified",
                   "no_tax_determination_or_payable"]+
                   (["header_only_query_not_proof_of_zero_deductions_or_availability"]
                    if any(row["source_observation"]==EMPTY_STATE for row in counts.values()) else []))
    except Exception:
        return _hold(stage)
