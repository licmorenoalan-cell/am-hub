"""Offline, pre-filing classification manifest of already captured raw IVA exports.

This is a *candidate* review, not a fiscal determination or source authorization.
An operator must independently verify scope, business linkage, evidence and
eligibility. No output can authorize writes, filings, imports or payment.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
import re

from am_hub_fiscal_iva_documentary_replay import _raw, _raw_rows, _index, _period, _decimal_csv, _zip_member
from am_hub_fiscal_onboarding import validate_cuit

ZERO = Decimal("0.00")
CENT = Decimal(".01")
ROLES = ("ventas_raw", "compras_raw")
CANDIDATES = {
    "sale_debit": ("ventas_raw", {1, 63}, "business_sale"),
    "sale_credit_note": ("ventas_raw", {3}, "linked_sale_credit_note"),
    "purchase_candidate_cf": ("compras_raw", {1, 63}, "business_purchase_candidate"),
    "purchase_credit_note": ("compras_raw", {3}, "linked_purchase_credit_note"),
}
NO_CREDIT = {
    "included_no_credit": "business_purchase_no_credit",
    "documented_excluded": "documented_non_business",
}
HOLD_REASONS = {"pending_business_review", "unverified_identity", "unreconciled_components",
                "uncertain_tax_treatment", "missing_fx_evidence", "missing_nc_linkage",
                "historical_membership_only", "historical_not_registered_unexplained"}


class ClassificationHold(ValueError):
    """Reason codes only; never carry underlying source row text."""


def require(condition, reason):
    if not condition:
        raise ClassificationHold(reason)


def digest(value):
    return type(value) is str and bool(re.fullmatch(r"[0-9a-f]{64}", value))


def exact_decimal(value, places=2):
    return (type(value) is Decimal and value.is_finite() and value >= ZERO
            and value.as_tuple().exponent >= -places
            and value < Decimal("10000000000000000"))


def rate_check(row):
    # Only ordinary rate-bucket arithmetic, not proof of legal rate or CF.
    # Differences from invoice/item-level rounding remain review exceptions.
    for label, rate in (("2,5%", "2.5"), ("5%", "5"), ("10,5%", "10.5"),
                        ("21%", "21"), ("27%", "27")):
        vat = row["IVA "+label]
        if vat:
            base = _decimal_csv(row["Imp. Neto Gravado IVA "+label], 2)
            expected = (base*Decimal(rate)/100).quantize(CENT, rounding=ROUND_HALF_UP)
            if _decimal_csv(vat, 2) != expected:
                return False
    return True


@dataclass(frozen=True)
class ClassificationRow:
    """Private work product: opaque row pin, amounts and exceptions only."""
    row_pin: str
    role: str
    kind: int
    currency: str
    exchange: Decimal
    native_net: Decimal
    native_vat: Decimal
    native_total: Decimal
    residual: Decimal
    owner_relation: str
    rates_consistent: bool


@dataclass(frozen=True)
class ReviewedEntry:
    row_pin: str
    role: str
    treatment: str
    reason: str
    source_native_vat: Decimal
    candidate_ars: Decimal
    evidence_sha256: str | None = None
    exchange_evidence_sha256: str | None = None
    linkage_evidence_sha256: str | None = None


@dataclass(frozen=True)
class ReviewManifest:
    owner: str
    period: str
    source_pins: tuple
    source_reviews: tuple
    profile_review_sha256: str
    observed_on: date
    reviewed_on: date
    entries: tuple


def _capture_date(raw, period, observed_on):
    filename, _ = _zip_member(raw)
    match = re.search(r"_([0-9]{8}-[0-9]{4}) \(montos expresados en pesos\)\.csv$", filename)
    require(match is not None, "source_capture_timestamp")
    try:
        stamp = datetime.strptime(match.group(1), "%Y%m%d-%H%M")
    except ValueError:
        raise ClassificationHold("source_capture_timestamp") from None
    require(stamp.strftime("%Y%m%d-%H%M") == match.group(1), "source_capture_timestamp")
    require(stamp.strftime("%Y-%m") > period, "source_capture_before_close")
    if observed_on is not None:
        require(stamp.date() == observed_on, "source_capture_day_mismatch")


def _inventory(files, owner, period, pins, observed_on=None):
    owner = validate_cuit(owner)
    period = _period(period)
    require(type(files) is dict and set(files) == set(ROLES), "source_roles")
    require(type(pins) is dict and set(pins) == set(ROLES), "source_pins")
    require(all(type(files[r]) is bytes and digest(pins[r]) and sha256(files[r]).hexdigest() == pins[r] for r in ROLES),
            "source_pin_mismatch")
    require(len(set(pins.values())) == 2, "source_reused")
    records = []
    for role in ROLES:
        side = role.split("_")[0]
        # Reuse the verified official-layout parser and identity constraints.
        # Raw full-row pin includes all cells, even CAE/name/unused buckets,
        # not just the reduced Invoice projection. Both reads use same bytes.
        _capture_date(files[role], period, observed_on)
        raw_rows = _raw_rows(files[role], side, owner)
        invoices = _raw(files[role], side, owner, period)
        _index(invoices, side)
        require(len(raw_rows) == len(invoices) and invoices, "source_empty_or_ambiguous")
        for raw_row, invoice in zip(raw_rows, invoices):
            token = sha256(json.dumps({"role": role, "source": pins[role], "row": raw_row},
                                      ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            records.append(ClassificationRow(token, role, invoice.key[1], invoice.currency,
                                              invoice.exchange, invoice.net, invoice.vat, invoice.total,
                                              invoice.component_residual, invoice.owner_relation,
                                              rate_check(raw_row)))
    require(len({r.row_pin for r in records}) == len(records), "duplicate_row_pin")
    return tuple(records)


def inspect_inventory(*, files, owner, period, pins):
    """Explicit private preparation helper, no raw IDs or counterparty data.

    Operator receives immutable pins and reported source amounts only. The
    caller retains exact official files locally and must review them separately.
    Invalid source is a safe exception, not an empty inventory.
    """
    try:
        require(type(files) is dict and type(pins) is dict, "source_roles")
        return _inventory(dict(files), owner, period, dict(pins))
    except ClassificationHold:
        raise
    except Exception:
        raise ClassificationHold("source_or_scope_unverified") from None


def _unique_map(items):
    require(type(items) is tuple and len(items) == 2, "scope_roles")
    require(all(type(item) is tuple and len(item) == 2 and item[0] in ROLES and digest(item[1]) for item in items),
            "scope_roles")
    out = dict(items)
    require(set(out) == set(ROLES), "scope_roles")
    return out


def _evidence(value, forbidden):
    require(digest(value) and value not in forbidden, "review_evidence_required")


def review_manifest(*, files, manifest, as_of):
    """Check explicit per-row decisions without certifying evidence semantics.

    Filename timestamp must agree with reviewed capture day; it is not a signed source timestamp.
    No automatic eligibility, no default classifications or presumed zero
    turnover. Unknown/stale/alias/residual/missing evidence hold all execution.
    Candidate sums are separate magnitudes, never netted into a tax result.
    """
    result = {"mode": "RAW_CLASSIFICATION_REVIEW_ONLY", "calculation": "HOLD",
              "presentacion_allowed": False, "import_allowed": False,
              "vep_allowed": False, "draft_allowed": False, "payment_allowed": False,
              "external_actions": 0, "eligibility_verified": False,
              "authority_verified": False}
    try:
        require(type(manifest) is ReviewManifest and type(as_of) is date
                and type(manifest.observed_on) is date and type(manifest.reviewed_on) is date,
                "manifest_scope")
        require(manifest.observed_on == manifest.reviewed_on == as_of
                and _period(manifest.period) < as_of.strftime("%Y-%m"), "stale_or_open_period")
        pins = _unique_map(manifest.source_pins)
        reviews = _unique_map(manifest.source_reviews)
        forbidden = set(pins.values())
        require(len(set(reviews.values())) == 2 and not forbidden.intersection(reviews.values()), "independent_source_review_required")
        _evidence(manifest.profile_review_sha256, forbidden|set(reviews.values()))
        forbidden |= set(reviews.values())|{manifest.profile_review_sha256}
        require(type(files) is dict, "source_roles")
        rows = _inventory(dict(files), manifest.owner, manifest.period, pins, manifest.observed_on)
        by_pin = {r.row_pin: r for r in rows}
        forbidden |= set(by_pin)
        require(type(manifest.entries) is tuple and len(manifest.entries) == len(rows), "classification_incomplete")
        seen = set()
        counts = Counter()
        holds = Counter()
        group = Counter()
        for entry in manifest.entries:
            require(type(entry) is ReviewedEntry and digest(entry.row_pin)
                    and entry.row_pin in by_pin and entry.row_pin not in seen, "classification_identity")
            seen.add(entry.row_pin)
            row = by_pin[entry.row_pin]
            require(entry.role == row.role and exact_decimal(entry.source_native_vat)
                    and entry.source_native_vat == row.native_vat
                    and exact_decimal(entry.candidate_ars), "classification_amount_or_scope")
            if entry.treatment == "hold":
                require(entry.reason in HOLD_REASONS and entry.candidate_ars == ZERO
                        and entry.evidence_sha256 is None and entry.exchange_evidence_sha256 is None
                        and entry.linkage_evidence_sha256 is None, "invalid_hold")
                holds[entry.reason] += 1
                # Also surface objective exceptions even if reviewer says pending.
                if row.owner_relation != "exact": holds["source_identity_exception"] += 1
                if row.residual != ZERO: holds["source_component_exception"] += 1
                if not row.rates_consistent: holds["source_rate_exception"] += 1
            else:
                require(row.owner_relation == "exact" and row.residual == ZERO
                        and row.rates_consistent, "source_exception_must_hold")
                _evidence(entry.evidence_sha256, forbidden)
                if entry.treatment in CANDIDATES:
                    role, kinds, reason = CANDIDATES[entry.treatment]
                    require((row.role, entry.reason) == (role, reason) and row.kind in kinds
                            and row.native_vat > ZERO, "classification_treatment")
                    if row.currency != "ARS":
                        _evidence(entry.exchange_evidence_sha256, forbidden|{entry.evidence_sha256})
                    else:
                        require(entry.exchange_evidence_sha256 is None, "unexpected_fx_evidence")
                    if row.kind == 3:
                        _evidence(entry.linkage_evidence_sha256,
                                  forbidden|{entry.evidence_sha256, entry.exchange_evidence_sha256})
                    else:
                        require(entry.linkage_evidence_sha256 is None, "unexpected_nc_evidence")
                    expected = (row.native_vat*row.exchange).quantize(CENT, rounding=ROUND_HALF_UP)
                    require(entry.candidate_ars == expected, "candidate_amount_mismatch")
                    group[entry.treatment] += expected
                else:
                    require(entry.treatment in NO_CREDIT and row.role == "compras_raw"
                            and entry.reason == NO_CREDIT[entry.treatment]
                            and row.kind != 3 and entry.candidate_ars == ZERO
                            and entry.exchange_evidence_sha256 is None and entry.linkage_evidence_sha256 is None,
                            "no_credit_treatment")
                    # Foreign/no-credit disposition does not assert converted tax.
            counts[entry.treatment] += 1
        require(seen == set(by_pin), "classification_incomplete")
        return dict(result, disposition="review_exceptions" if counts["hold"] else "classification_complete_unverified",
                    reviewed_row_count=len(rows), classification_counts=dict(counts),
                    exception_counts=dict(holds),
                    candidate_totals_ars={k:str(group[k].quantize(CENT)) for k in CANDIDATES if counts[k]},
                    evidence_status="operator_references_only_not_verified")
    except ClassificationHold as e:
        return dict(result, disposition="held_manifest", reason=str(e))
    except Exception:
        return dict(result, disposition="held_manifest", reason="source_or_scope_unverified")
