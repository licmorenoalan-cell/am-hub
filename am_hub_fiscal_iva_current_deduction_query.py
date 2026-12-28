"""Exact current-only documentary R/P query review; no eligibility or zero amount.

An empty observation requires the original header-only export, same scoped
operator review and different pinned query evidence. This module never
constructs or authenticates a query, a review or an export.
"""
from hashlib import sha256

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_deduction_replay import current_source_inventory, MAX_ROWS
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_recurrence import specimen

QUERY = "AMHUB-IVA-CURRENT-DEDUCTION-QUERY-1"
NONEMPTY_COVERAGE = "complete_exact_filter_reviewed"
EMPTY_COVERAGE = "complete_exact_filter_empty_export_reviewed"
EMPTY_STATE = "empty_deduction_export_and_query_review_only"
NONEMPTY_STATE = "nonempty_deduction_export_and_query_review_only"
MAX_REVIEW = 65536
ROLES = {"source_ret": "ret", "source_perc": "perc"}


def _need(ok):
    if not ok:
        raise ValueError("current_deduction_query_unverified")


def _pin(raw):
    return sha256(raw).hexdigest()


def _scope(owner, period, observed_on, scope_sha256):
    return dict(owner=owner, period=period, observed_on=observed_on.isoformat(),
                scope_sha256=scope_sha256)


def empty_review_requested(raw):
    """Only the explicit new claim opts in; a mislabeled zero also holds.

    Legacy review artifacts can remain arbitrary documentary pins in intake.
    They are not accepted as structured current-empty query reviews.
    """
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_REVIEW:
        return False
    try:
        obj = read_unique_json(raw)
    except Exception:
        return False
    return (type(obj) is dict and obj.get("format") == QUERY
            and (obj.get("coverage") == EMPTY_COVERAGE or obj.get("row_count") == 0))


def decode_query(raw, *, scope, role, file_sha256):
    _need(type(raw) is bytes and 0 < len(raw) <= MAX_REVIEW and role in ROLES)
    obj = read_unique_json(raw)
    _need(type(obj) is dict and set(obj) == {
        "format", "scope", "role", "coverage", "file_sha256", "query_evidence", "row_count"}
        and obj["format"] == QUERY and obj["scope"] == scope and obj["role"] == role
        and obj["file_sha256"] == file_sha256 and type(obj["row_count"]) is int)
    count = obj["row_count"]
    _need((obj["coverage"] == NONEMPTY_COVERAGE and 0 < count <= MAX_ROWS)
          or (obj["coverage"] == EMPTY_COVERAGE and count == 0))
    specimen(obj["query_evidence"])
    _need(obj["query_evidence"]["sha256"] not in (file_sha256, _pin(raw)))
    return obj


def review_current_query(raw, review_raw, *, owner, period, today, scope_sha256, role, read_proof):
    """Return private rows and fixed documentary state after an exact proof read."""
    scope = _scope(owner, period, today, scope_sha256)
    review = decode_query(review_raw, scope=scope, role=role, file_sha256=_pin(raw))
    rows = current_source_inventory(raw, ROLES[role], period, today,
        expected_count=review["row_count"])
    # Reuse caller's distinct role pin registry; malformed proof never passes.
    read_proof(review["query_evidence"])
    state = EMPTY_STATE if review["coverage"] == EMPTY_COVERAGE else NONEMPTY_STATE
    return rows, state


def empty_query_evidence_pins(source_dir, capture, *, owner, today):
    """Reserve nested empty query proof independently of recurrence evidence.

    Intake already validates the original and proof bytes. Resolve the exact
    reviewed references again to reject using the same proof in a later role.
    """
    scope = _scope(owner, capture["period"], today, capture["scope_sha256"])
    pins = set()
    for role in ROLES:
        item = capture["deductions"][role]
        if item is None or item["coverage"] != "complete":
            continue
        ref = item["review"]
        # Current structured reviews are JSON; legacy documentary evidence
        # may be PDF/TXT, and may be large. Do not change legacy behavior.
        if not ref["name"].lower().endswith(".json"):
            continue
        raw = read_private(source_dir, ref["name"], limit=10_000_000)
        _need(_pin(raw) == ref["sha256"])
        if empty_review_requested(raw):
            obj = decode_query(raw, scope=scope, role=role, file_sha256=item["file"]["sha256"])
            evidence = obj["query_evidence"]["sha256"]
            _need(evidence not in pins)
            pins.add(evidence)
    return pins
