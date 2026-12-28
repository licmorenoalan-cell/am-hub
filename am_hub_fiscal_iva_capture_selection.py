"""Assemble typed V2 references from explicit, independently reviewed files.

The reviewed status is read and validated before any current original, profile,
history, deduction or balance file. Only an exact one-card scope is accepted.
The result is private in-memory bytes, not a new review or a portal operation.
"""
from dataclasses import dataclass, field
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
import json

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_acquisition_plan import review_acquisition_plan, MAX_REQUEST
from am_hub_fiscal_iva_acquired_intake import FORMAT_TYPED, MAX_CAPTURE, LEDGER_ROLES, DEDUCTION_ROLES
from am_hub_fiscal_iva_deduction_replay import MAX_BYTES as DEDUCTION_MAX
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME, decode_prefiling_scope
from am_hub_fiscal_iva_recurrence import MAX_PACKET, specimen
from am_hub_fiscal_iva_presentation_observation import decode_observation, MAX_REVIEW, MAX_QUERY
from am_hub_fiscal_iva_typed_sources import FORMAT as TYPED_REVIEW, MAX_REVIEW as TYPED_MAX, ZIP, XLSX
from am_hub_fiscal_drive_purchases import POLICY_NAME, MAX_MANIFEST

FORMAT = "AMHUB-IVA-ACQUIRED-SELECTION-1"
MAX_SELECTION = 65536


def _pin(raw):
    return sha256(raw).hexdigest()


def _need(ok):
    if not ok:
        raise ValueError("private_capture_selection_unverified")


def _encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class AssemblyError(ValueError):
    """Fixed stage only; never include path, identifier or underlying error."""


class _Selections:
    def __init__(self):
        self.pins = set()
        self.locations = set()
        self.records = []
        self.total = 0

    def read(self, folder, name, *, limit=10_000_000, extension=None, expected=None):
        _need(folder is not None and type(name) is str and
              (extension is None or name.lower().endswith(extension)))
        location = (Path(folder), name.casefold())
        _need(location not in self.locations)
        raw = read_private(folder, name, limit=limit)
        ref = dict(name=name, sha256=_pin(raw))
        specimen(ref)
        _need(ref["sha256"] not in self.pins and
              (expected is None or ref == expected))
        self.locations.add(location)
        self.pins.add(ref["sha256"])
        self.total += len(raw)
        _need(self.total <= 160_000_000)
        self.records.append((folder, name, limit, ref["sha256"]))
        return raw, ref

    def recheck(self):
        for folder, name, limit, digest in self.records:
            _need(_pin(read_private(folder, name, limit=limit)) == digest)


@dataclass(frozen=True,repr=False)
class SelectedCapture:
    """Internal only; no representation/serialization is exposed by the CLI."""
    capture_bytes: bytes = field(repr=False)
    selection_ref: dict = field(repr=False)
    observation_evidence_pin: str = field(repr=False)
    preparation_ignored: bool
    _reader: _Selections = field(repr=False)

    def recheck(self):
        self._reader.recheck()


def assemble_selected_capture(case_dir, source_dir, policy_dir, selection_name, *, today=None, history_dir=None,
                              archive_selected=False):
    """Return a V2 packet in memory, preserving reviewed evidence unchanged.

    The outer selection is names, not authority. Its operator-supplied exact
    observation must already exist and hash-bind its own distinct query proof.
    An already-filed/uncertain status intentionally ignores every optional
    preparation name (including stale/disappeared files or directories).
    """
    stage = "selection"
    try:
        today = datetime.now(TZ).date() if today is None else today
        _need(type(today) is date and type(archive_selected) is bool)
        r = _Selections()
        raw, selection_ref = r.read(case_dir, selection_name, limit=MAX_SELECTION, extension=".json")
        select = read_unique_json(raw)
        _need(type(select) is dict and set(select) == {
            "format", "plan", "unfiled_review", "profile", "sources", "deductions", "prior_history", "current_balances"}
            and select["format"] == FORMAT)
        stage = "plan_scope"
        plan_raw, plan_ref = r.read(case_dir, select["plan"], limit=MAX_REQUEST, extension=".json")
        plan = review_acquisition_plan(case_dir, policy_dir, plan_raw, today=today)
        _need(plan["disposition"] == "operator_plan_only")
        request = read_unique_json(plan_raw)
        scope_raw, scope_ref = r.read(case_dir, SCOPE_NAME, limit=MAX_REQUEST)
        scope = decode_prefiling_scope(scope_raw)
        _, policy_ref = r.read(policy_dir, POLICY_NAME, limit=MAX_MANIFEST)
        _need(scope_ref["sha256"] == request["scope_sha256"] and policy_ref["sha256"] == request["policy_sha256"]
              and scope.period == plan["period"] and scope.period < today.strftime("%Y-%m"))
        stage = "unfiled_gate"
        reviewed, review_ref = r.read(case_dir, select["unfiled_review"], limit=MAX_REVIEW, extension=".json")
        obs = decode_observation(reviewed, owner=scope.owner, period=scope.period,
            scope_sha256=scope_ref["sha256"], today=today)
        proof = obs["query_evidence"]
        r.read(case_dir, proof["name"], limit=MAX_QUERY, expected=proof)
        # Confirm the exact gate again before opening the first optional
        # file. A later mutation is also checked at assembly and review end.
        r.recheck()
        capture = dict(format=FORMAT_TYPED, plan=plan_ref, scope_sha256=scope_ref["sha256"],
            period=scope.period, observed_on=today.isoformat(),
            unfiled=dict(status=obs["status"], review=review_ref), profile=None,
            sources=dict.fromkeys(LEDGER_ROLES), deductions=dict.fromkeys(DEDUCTION_ROLES),
            prior_history=None, current_balances=None, prepare_request=None)
        ignored = False
        if obs["status"] != "unfiled_observed":
            ignored = (any(select[k] is not None for k in ("profile", "prior_history", "current_balances"))
                       or select["sources"] != dict.fromkeys(LEDGER_ROLES)
                       or select["deductions"] != dict.fromkeys(DEDUCTION_ROLES))
        else:
            stage = "contradictory_archive"
            _need(not archive_selected)
            stage = "source_dir"
            _need(source_dir is not None)
            stage = "current_sources"
            _need(type(select["sources"]) is dict and set(select["sources"]) == set(LEDGER_ROLES)
                  and type(select["deductions"]) is dict and set(select["deductions"]) == set(DEDUCTION_ROLES))
            if select["profile"] is not None:
                _, capture["profile"] = r.read(source_dir, select["profile"], limit=MAX_PACKET, extension=".json")
            for role in LEDGER_ROLES:
                item = select["sources"][role]
                if item is None:
                    continue
                _need(type(item) is dict and set(item) == {"file", "review", "query_evidence"})
                metadata, ref = r.read(source_dir, item["review"], limit=TYPED_MAX, extension=".json")
                ledger_review = read_unique_json(metadata)
                # Kind comes from the actual reviewed record, not a filename.
                kind = ledger_review["source_kind"]
                _need(ledger_review["format"] == TYPED_REVIEW and kind in (ZIP, XLSX)
                      and ledger_review["role"] == role and ledger_review["owner"] == scope.owner
                      and ledger_review["period"] == scope.period and ledger_review["observed_on"] == today.isoformat())
                _, file_ref = r.read(source_dir, item["file"], extension=".zip" if kind == ZIP else ".xlsx")
                _, query_ref = r.read(source_dir, item["query_evidence"])
                _need(file_ref["sha256"] == ledger_review["source_sha256"]
                      and query_ref["sha256"] == ledger_review["query_evidence_sha256"])
                capture["sources"][role] = dict(source_kind=kind, file=file_ref, review=ref, query_evidence=query_ref)
            stage = "deduction_sources"
            for role in DEDUCTION_ROLES:
                item = select["deductions"][role]
                if item is None:
                    continue
                _need(type(item) is dict and set(item) == {"coverage", "file", "review"}
                      and item["coverage"] in ("complete", "partial", "no_rows_observed"))
                _, ref = r.read(source_dir, item["review"])
                file_ref = None
                if item["coverage"] == "no_rows_observed":
                    _need(item["file"] is None)
                else:
                    _, file_ref = r.read(source_dir, item["file"], limit=DEDUCTION_MAX, extension=".xlsx")
                capture["deductions"][role] = dict(coverage=item["coverage"], file=file_ref, review=ref)
            stage = "prior_history"
            if select["prior_history"] is not None:
                _, capture["prior_history"] = r.read(history_dir, select["prior_history"], limit=MAX_REQUEST, extension=".json")
            stage = "current_balances"
            if select["current_balances"] is not None:
                _, capture["current_balances"] = r.read(source_dir, select["current_balances"])
        stage = "input_recheck"
        encoded = _encode(capture)
        _need(len(encoded) <= MAX_CAPTURE and _pin(encoded) not in r.pins)
        r.recheck()
        return SelectedCapture(encoded, selection_ref, proof["sha256"], ignored, r)
    except Exception:
        raise AssemblyError(stage) from None
