"""Closed-period ARBA local preparation, never a liquidation or filing."""
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256

from am_hub_fiscal_arba_deduction_replay import review_current_source_inventory
from am_hub_fiscal_card_schedule import TZ


@dataclass(frozen=True)
class Scope:
    owner: str
    period: str
    # Sorted unique activity codes and independently checked rates (percent).
    activities: tuple[tuple[str, Decimal], ...]


@dataclass(frozen=True)
class Evidence:
    scope: Scope
    role: str
    observed_on: date
    reference: str
    digest: str


def _valid_scope(value):
    return (type(value) is Scope and type(value.owner) is str
            and re.fullmatch(r"[0-9]{11}", value.owner)
            and type(value.period) is str and re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", value.period)
            and type(value.activities) is tuple and bool(value.activities)
            and all(type(row) is tuple and len(row) == 2 and type(row[0]) is str
                    and re.fullmatch(r"[0-9]{6}", row[0])
                    and type(row[1]) is Decimal and row[1].is_finite()
                    and 0 <= row[1] <= 100 for row in value.activities)
            and list(code for code, _ in value.activities)
            == sorted(set(code for code, _ in value.activities)))


def _pinned(ev, scope, role, now, raw):
    return (type(ev) is Evidence and _valid_scope(ev.scope) and ev.scope == scope
            and ev.role == role and type(ev.observed_on) is date and ev.observed_on == now
            and type(ev.reference) is str and 0 < len(ev.reference) <= 200
            and ev.reference == ev.reference.strip() and all(ord(ch) >= 32 and ord(ch) != 127 for ch in ev.reference)
            and type(raw) is bytes and 0 < len(raw) <= 16_000_000
            and type(ev.digest) is str and ev.digest == sha256(raw).hexdigest())


def prepare_closed_period(scope, *, registry, income, source, today=None):
    """Consume independently reviewed inputs (see docs); no I/O or inference.

    Registry and income are (Evidence, pinned bytes); source is the native
    ZIP with separate P/R/B review records. Income bytes are the reviewed
    normalized base, not a generic parser for official vendor exports.
    """
    result = dict(status="hold", holds=[], base=None, source_roles=None,
                  available_deductions=None, prior_applied_usage=None,
                  final_payable=None, import_allowed=False, filing_allowed=False,
                  write_allowed=False)
    now = datetime.now(TZ).date() if today is None else today
    if (type(now) is not date or not _valid_scope(scope)
            or scope.period >= now.strftime("%Y-%m")):
        result["holds"].append("invalid_scope_or_open_period")
        return result
    # Require native owner validation even if the inventory is unavailable.
    from am_hub_fiscal_arba_deduction_replay import _cuit, Hold
    try:
        _cuit(scope.owner)
    except Hold:
        result["holds"].append("invalid_owner")
        return result
    from json import loads

    def pair(pair, role):
        return (type(pair) is tuple and len(pair) == 2
                and _pinned(pair[0], scope, role, now, pair[1]))

    if not pair(registry, "ARBA_LOCAL_SCOPE"):
        result["holds"].append("scope_evidence_missing_or_mismatch")
    if not pair(income, "INDEPENDENT_INCOME_BASE") or (pair(registry, "ARBA_LOCAL_SCOPE")
            and (registry[0].digest == income[0].digest or registry[0].reference.casefold() == income[0].reference.casefold())):
        result["holds"].append("independent_income_evidence_missing_or_mismatch")
    else:
        try:
            rows = loads(income[1])
            codes = [a for a, _ in scope.activities]
            if (type(rows) is not list or len(rows) != len(codes)
                    or any(type(r) is not list or len(r) != 2 or r[0] != code
                           or type(r[1]) is not str
                           or not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,14})\.[0-9]{2}", r[1])
                           for r, code in zip(rows, codes))):
                raise ValueError()
            if "scope_evidence_missing_or_mismatch" not in result["holds"]:
                result["base"] = dict(rows)
        except (ValueError, RecursionError):
            result["holds"].append("income_rows_missing_or_invalid")
    if (type(source) is not tuple or len(source) != 2 or type(source[0]) is not dict
            or set(source[0]) != {"P", "R", "B"}
            or not all(_pinned(source[0][k], scope, k, now, source[1]) for k in ("P", "R", "B"))
            or len({row.reference.casefold() for row in source[0].values()}) != 3):
        result["holds"].append("separate_p_r_b_evidence_missing_or_mismatch")
    elif not pair(registry, "ARBA_LOCAL_SCOPE") or not pair(income, "INDEPENDENT_INCOME_BASE"):
        # Never present a partially reviewed packet as documentary complete.
        pass
    elif (len({registry[0].digest, income[0].digest, source[0]["P"].digest}) != 3
          or len({registry[0].reference.casefold(), income[0].reference.casefold(),
                  *(row.reference.casefold() for row in source[0].values())}) != 5):
        result["holds"].append("independent_evidence_role_reuse")
    else:
        inv = review_current_source_inventory(source[1], owner=scope.owner, period=scope.period,
                    observed_on=now, source_sha256=source[0]["P"].digest, today=now)
        result["source_roles"] = inv.get("roles")
        if result["source_roles"] is None:
            result["holds"].append(inv.get("reason", "source_unverified_not_zero"))
        else:
            result["holds"].extend(inv["holds"])
    if result["base"] is not None and result["source_roles"] is not None:
        result["status"] = "documentary_review_only"
    else:
        result["base"] = None
        result["source_roles"] = None
    return result
