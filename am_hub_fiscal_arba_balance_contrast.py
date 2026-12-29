"""Read-only archived ARBA R606M vs pinned account-transcription diagnostics.

This reconstructs no obligation, rate, tax, available credit, outstanding debt,
payment or compensation. The modern R606M + separate acuse checks are reused.
The account input is a manually reviewed visible-UI transcription, whose
identity is only a CUIT suffix; exact scope/pins do not authenticate it. All
dispositions remain HOLD, including a contextual numeric match.
"""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_DOWN
from hashlib import sha256
from io import BytesIO
import json
import re
import unicodedata
from zoneinfo import ZoneInfo

from pypdf import PdfReader
from am_hub_fiscal_iibb_local_check import (
    arba, arba_detail_summary, _ARBA_HEADER, _ARBA_MONEY, _scalar, money,
)
from am_hub_fiscal_onboarding import validate_cuit

TZ = ZoneInfo("America/Argentina/Buenos_Aires")
SOURCE = "ARBA Autogestión > Mi cuenta corriente > Ingresos Brutos > deuda > Ver Detalle"
ROLES = ("ddjj", "acuse", "account")
CREDIT_ROLES = ("RETENCION I.B.", "RETENCION BANCARIA", "PERCEPCION I.B.")
ACCOUNT_FIELDS = ("credit_total", "debt_total", "debt_event", "debt_eligible_for_current_plan")
PERIOD_FIELDS = ("debit", "credit_display", "balance", "updated_debt", "credits_detail")
FIELDS = {
    "observed_at", "source", "cuit_ending", "period", "return_receipt",
    "return_filing_date", "return_accumulated_credit", "observed_current_period",
    "observed_account", "comparison",
}
ZERO = Decimal("0.00")
MAX_PDF = 4_000_000
MAX_JSON = 64_000


class Hold(ValueError):
    """Errors exposed to callers are fixed nonidentifying reason codes."""


def _need(ok, reason):
    if not ok:
        raise Hold(reason)


@dataclass(frozen=True)
class ContrastScope:
    """Private reviewed context, separate from parser input; not authorization.

    Full CUIT is verified against the exact original DDJJ/acuse. The account
    transcription only embeds a suffix and copied filing reference/date.
    Its exact pin and the reviewed selector context do not prove its full
    identity, linkage to the transaction, authenticity or current coverage.
    """
    owner: str
    period: str
    expected_reference: str
    expected_due: date
    expected_filed: date
    observed_at: str


def _report():
    return dict(
        mode="ARBA_HISTORICAL_BALANCE_CONTRAST_ONLY",
        disposition="HOLD", calculation="HOLD",
        source_authenticity_verified=False, account_owner_verified=False,
        account_transaction_linked=False, independent_account_coverage_verified=False,
        current_credit_availability_verified=False, current_debt_verified=False,
        current_balance_verified=False, current_deduction_eligibility_verified=False,
        prior_applied_usage_verified=False, current_compensation_verified=False,
        payment_verified=False, plan_eligibility_verified=False, authority_verified=False,
        presentacion_allowed=False, import_allowed=False, vep_allowed=False,
        payment_allowed=False, draft_allowed=False, compensation_allowed=False,
        external_actions=0,
    )


def _keys(obj, fields, reason):
    _need(type(obj) is dict and set(obj) == set(fields), reason)


def _unique(pairs):
    out = {}
    for k, value in pairs:
        _need(k not in out, "duplicate_json_key")
        out[k] = value
    return out


def _bad_constant(_value):
    raise Hold("invalid_json_constant")


def _amount(value, *, signed=False):
    _need(type(value) is str and re.fullmatch(
        (r"-?" if signed else "") + r"(?:0|[1-9][0-9]{0,14})\.[0-9]{2}", value
    ), "money_shape")
    result = Decimal(value)
    _need(value != "-0.00", "negative_zero_shape")
    return result


def _scope(scope, now):
    _need(type(scope) is ContrastScope
          and type(scope.owner) is str and re.fullmatch(r"[0-9]{11}", scope.owner)
          and validate_cuit(scope.owner) == scope.owner
          and type(scope.period) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])", scope.period)
          and type(scope.expected_reference) is str and re.fullmatch(r"[0-9]{9,11}", scope.expected_reference)
          and type(scope.expected_due) is date and type(scope.expected_filed) is date
          and type(scope.observed_at) is str and re.fullmatch(
              r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}-03:00", scope.observed_at)
          and type(now) is datetime and now.tzinfo is not None and now.utcoffset() is not None,
          "scope")
    observed = datetime.fromisoformat(scope.observed_at)
    _need(observed.astimezone(TZ).isoformat() == scope.observed_at and observed <= now
          and scope.period < scope.expected_filed.strftime("%Y-%m")
          and scope.period < scope.expected_due.strftime("%Y-%m")
          and scope.expected_filed <= observed.date(), "scope_dates")
    return observed.date()


def _pinned(files, pins):
    _keys(files, ROLES, "roles")
    _keys(pins, ROLES, "pins")
    _need(all(type(pins[k]) is str and re.fullmatch(r"[a-f0-9]{64}", pins[k])
              and type(files[k]) is bytes and 0 < len(files[k]) <= (
                  MAX_JSON if k == "account" else MAX_PDF)
              and sha256(files[k]).hexdigest() == pins[k] for k in ROLES)
          and len(set(pins.values())) == len(ROLES), "pins")


def _pdf(raw, pages):
    _need(raw.startswith(b"%PDF-"), "pdf_shape")
    r = PdfReader(BytesIO(raw))
    _need(not r.is_encrypted and 1 <= len(r.pages) <= pages, "pdf_layout")
    text = [page.extract_text() or "" for page in r.pages]
    _need(all(t.strip() and "\f" not in t for t in text), "pdf_text")
    return "\f".join(text)


def _archive(files, scope, day):
    detail, receipt = _pdf(files["ddjj"], 2), _pdf(files["acuse"], 1)
    match = arba(detail, receipt, expected_cuit=scope.owner, expected_period=scope.period,
                 expected_transaction=scope.expected_reference, expected_legal_due=scope.expected_due,
                 observed_on=day)
    _need(match[2] == "Conciliado", "original_pair_mismatch")
    summary, modern = arba_detail_summary(detail, observed_on=day)
    _need(modern is not None, "modern_original_required")
    owner, reference, filed, month, year, due = modern
    _need(validate_cuit(owner) == scope.owner and reference == scope.expected_reference
          and f"{year}-{month}" == scope.period
          and datetime.strptime(filed, "%d/%m/%Y").date() == scope.expected_filed
          and datetime.strptime(due, "%d/%m/%Y").date() == scope.expected_due,
          "original_scope")
    # Extract solely from the already fully validated modern original
    # summary's exact row order, without reimplementing its tax parser.
    # This is the same recognized single-sheet or paired-annex layout.
    tail = summary[_ARBA_HEADER.search(summary).end():].strip().splitlines()
    _need(len(tail) in (27, 28), "modern_summary")
    index = 3 if len(tail) == 28 else 2
    determined = _scalar(tail[index])
    deductions = []
    for line in tail[index + 3:index + 8]:
        row = re.fullmatch((_ARBA_MONEY + r"[ \t]+") * 3 + _ARBA_MONEY, line)
        _need(row is not None, "deduction_rows")
        deductions.append(tuple(money(x) for x in row.groups()))
    scalars = tuple(_scalar(line) for line in tail[index + 8:])
    compensation, deduction_total, *other, period_balance, prior, accumulated, cooperative, _, _, _, _, _ = scalars
    _need(len(other) == 6 and compensation == cooperative == ZERO and all(x == ZERO for x in other)
          and deductions[0][3] == deduction_total
          and all(row[1] == row[2] == ZERO for row in deductions)
          and all(x == ZERO for x in deductions[4])
          and accumulated <= ZERO and prior >= ZERO,
          "unsupported_archived_credit_layout")
    # The separate receipt is already correlated to the accumulated signed
    # balance by arba(), not to the period-only balance.
    return dict(
        determined=determined, deductions=deduction_total,
        deduction_rows={k: deductions[i][3] for i, k in enumerate(CREDIT_ROLES, 1)},
        period_balance=period_balance, prior_credit=prior, accumulated=accumulated,
    )


def _account(raw, scope):
    d = json.loads(raw.decode("utf-8", errors="strict"), object_pairs_hook=_unique,
                   parse_constant=_bad_constant)
    _keys(d, FIELDS, "account_inventory")
    _need(d["source"] == SOURCE and d["observed_at"] == scope.observed_at
          and type(d["cuit_ending"]) is str and re.fullmatch(r"[0-9]{4}", d["cuit_ending"])
          and d["cuit_ending"] == scope.owner[-4:] and d["period"] == scope.period
          and d["return_receipt"] == scope.expected_reference
          and d["return_filing_date"] == scope.expected_filed.isoformat(), "account_context")
    # Human remark is opaque, never a directive or a source of figures.
    note = d["comparison"]
    _need(type(note) is str and 0 < len(note) <= 500 and note == note.strip()
          and all(not unicodedata.category(c).startswith("C") for c in note), "comparison_note_shape")
    _keys(d["observed_current_period"], PERIOD_FIELDS, "period_inventory")
    p = d["observed_current_period"]
    _keys(p["credits_detail"], CREDIT_ROLES, "credit_role_inventory")
    _keys(d["observed_account"], ACCOUNT_FIELDS, "account_amount_inventory")
    a = d["observed_account"]
    _need(a["debt_event"] == "PLAN DE PAGOS", "unsupported_account_debt_event")
    debit, credit_display = _amount(p["debit"]), _amount(p["credit_display"])
    period_balance = _amount(p["balance"], signed=True)
    return dict(
        period_display_arithmetic_match=(debit - credit_display == period_balance),
        return_credit=_amount(d["return_accumulated_credit"]),
        debit=debit, credit_display=credit_display, period_balance=period_balance,
        updated_debt=_amount(p["updated_debt"]),
        credit_rows={k: _amount(p["credits_detail"][k]) for k in CREDIT_ROLES},
        account_credit=_amount(a["credit_total"]), account_debt=_amount(a["debt_total"]),
        account_debt_eligible_current_plan=_amount(a["debt_eligible_for_current_plan"]),
    )


def _value(x):
    return f"{x:.2f}"


def compare_historical_arba_balance(files, pins, scope, *, now=None):
    """Compare exact reviewed originals and separate account observation bytes.

    The result contains private historical reported aggregates, never an
    available credit, payable, net account position, eligibility or inferred
    compensation. Do not publish or automatically apply them. A match of the
    DDJJ/receipt and transcription is contextual, not proof of either source's
    authenticity. The copied period/receipt and CUIT suffix of the account
    observation do not establish independent full identity or linkage.
    """
    report = _report()
    try:
        now = datetime.now(TZ) if now is None else now
        day = _scope(scope, now)
        _pinned(files, pins)
        archived, account = _archive(files, scope, day), _account(files["account"], scope)
        _need(-archived["accumulated"] == account["return_credit"],
              "archived_credit_transcription_mismatch")
        details_match = {k: archived["deduction_rows"][k] == account["credit_rows"][k]
                         for k in CREDIT_ROLES}
        debits_match = archived["determined"] == account["debit"]
        detail_sum_matches = sum(account["credit_rows"].values()) == archived["deductions"]
        period_balance_match = archived["period_balance"] == account["period_balance"]
        display_matches_deductions = account["credit_display"] == archived["deductions"]
        accumulated_match = -archived["accumulated"] == account["account_credit"]
        # Compare already reported fields only. A small display difference
        # consistent with the established DDJJ rounding rule is diagnostic,
        # not a claim about the portal's rounding method or corrections.
        rounding_candidate = (
            not display_matches_deductions and debits_match and detail_sum_matches
            and all(details_match.values()) and period_balance_match
            and account["period_display_arithmetic_match"]
            and abs(account["credit_display"] - archived["deductions"]) < Decimal("0.10")
            and (archived["determined"] - archived["deductions"]).quantize(
                Decimal("0.1"), rounding=ROUND_DOWN) == archived["period_balance"]
        )
        holds = [
            "account_transcription_only_cuit_suffix_and_copied_reference",
            "prior_account_carry_not_observed_independently",
            "account_credit_not_availability",
            "plan_debt_separate_not_nettable",
            "no_current_eligibility_or_compensation_proof",
        ]
        if not debits_match or not detail_sum_matches or not all(details_match.values()):
            holds.append("period_reported_debit_or_deduction_role_conflict")
        if not period_balance_match:
            holds.append("period_reported_signed_balance_conflict")
        if not account["period_display_arithmetic_match"]:
            holds.append("account_period_display_arithmetic_conflict")
        if not display_matches_deductions:
            holds.append("period_display_credit_differs_from_declared_deductions")
        if rounding_candidate:
            holds.append("display_difference_consistent_with_reported_rounding_not_proven")
        if not accumulated_match:
            holds.append("archived_accumulated_credit_differs_from_account_credit_total")
        if account["updated_debt"] != ZERO:
            holds.append("period_updated_debt_nonzero_observation_requires_review")
        if account["account_debt"] != ZERO:
            holds.append("account_debt_reported_under_plan_event_requires_separate_review")
        if account["account_debt_eligible_current_plan"] != ZERO:
            holds.append("current_plan_eligible_display_requires_separate_review")
        if not accumulated_match:
            status = "reported_accumulated_credit_conflict"
        elif not (debits_match and detail_sum_matches and all(details_match.values())
                  and period_balance_match and account["period_display_arithmetic_match"]):
            status = "reported_period_component_conflict"
        elif not display_matches_deductions:
            status = "reported_period_display_credit_difference"
        else:
            status = "reported_context_comparison_only"
        return dict(
            report, comparison_status=status,
            archived_original_receipt_documentary_match=True,
            account_suffix_and_copied_return_context_match=True,
            account_prior_carry_embedded=False,
            numeric_matches=dict(
                period_debit=debits_match, deduction_roles=details_match,
                observed_deduction_detail_total=detail_sum_matches,
                signed_period_balance=period_balance_match,
                account_period_display_arithmetic=account["period_display_arithmetic_match"],
                display_credit_equals_archived_deductions=display_matches_deductions,
                archived_accumulated_credit_equals_account_credit_total=accumulated_match,
            ),
            # Comparison deltas only; never applied to a fiscal balance,
            # never netted with account debt, plan or other credit amounts.
            numeric_comparison_differences=dict(
                period_display_credit_minus_archived_deductions=_value(
                    account["credit_display"] - archived["deductions"]),
                account_credit_total_minus_archived_accumulated_credit=_value(
                    account["account_credit"] + archived["accumulated"]),
            ),
            period_credit_display_rounding_candidate_only=rounding_candidate,
            reported_archived_form=dict(
                determined=_value(archived["determined"]), deductions=_value(archived["deductions"]),
                deduction_roles={k: _value(v) for k, v in archived["deduction_rows"].items()},
                signed_period_balance=_value(archived["period_balance"]),
                prior_credit=_value(archived["prior_credit"]),
                signed_accumulated_balance=_value(archived["accumulated"]),
            ),
            reported_account_period=dict(
                debit=_value(account["debit"]), credit_display=_value(account["credit_display"]),
                credit_detail={k: _value(v) for k, v in account["credit_rows"].items()},
                signed_balance=_value(account["period_balance"]),
                updated_debt_display=_value(account["updated_debt"]),
            ),
            reported_account_totals=dict(
                credit_total=_value(account["account_credit"]),
                debt_total=_value(account["account_debt"]),
                debt_event="PLAN DE PAGOS",
                debt_eligible_for_current_plan_display=_value(account["account_debt_eligible_current_plan"]),
                period_attribution_verified=False,
            ),
            holds=holds,
        )
    except Hold as exc:
        return dict(report, reason=str(exc))
    except Exception:
        return dict(report, reason="archive_or_observation_unverified")
