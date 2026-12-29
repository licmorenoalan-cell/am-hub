"""One operator-local entry for archived IIBB evidence diagnostics.

The reviewed manual scope is NOT an AM Hub card permit. It binds exact private
sources for the two narrow read-only comparators. Only explicitly allowlisted
status/boolean/count/hold fields leave this wrapper; no amounts or identifiers
are returned, no output artifact is created, and all fiscal actions stay HOLD.
"""
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private

FORMAT = "AMHUB-IIBB-ARCHIVED-DIAGNOSTIC-1"
MAX_MANIFEST = 65536
TZ = ZoneInfo("America/Argentina/Buenos_Aires")
COMARB = ("IIBB", "COMARB")
ARBA = ("IIBB", "BUENOS AIRES")
CM_SCOPE = ("holder", "owner_cuit", "period", "filed", "arca_transaction",
            "sifere_transaction", "activity", "observed_at", "sede")
ARBA_SCOPE = ("owner_cuit", "period", "expected_reference", "expected_due",
              "expected_filed", "observed_at")

CM_HOLDS = {
    "manual_visible_transcription_not_native_original_or_receipt",
    "native_pdf_blocked_no_bypass",
    "details_and_country_transactions_not_embedded",
    "source_authenticity_and_independent_verification_not_proven",
    "summary_column_labels_not_transcribed",
    "current_regime_activity_treatment_and_rate_not_verified",
    "independent_deductions_and_provincial_ledger_not_verified",
    "consultas_may_lag_up_to_seven_days",
}
ARBA_REQUIRED_HOLDS = {
    "account_transcription_only_cuit_suffix_and_copied_reference",
    "prior_account_carry_not_observed_independently",
    "account_credit_not_availability",
    "plan_debt_separate_not_nettable",
    "no_current_eligibility_or_compensation_proof",
}
ARBA_HOLDS = ARBA_REQUIRED_HOLDS | {
    "period_reported_debit_or_deduction_role_conflict",
    "period_reported_signed_balance_conflict",
    "account_period_display_arithmetic_conflict",
    "period_display_credit_differs_from_declared_deductions",
    "display_difference_consistent_with_reported_rounding_not_proven",
    "archived_accumulated_credit_differs_from_account_credit_total",
    "period_updated_debt_nonzero_observation_requires_review",
    "account_debt_reported_under_plan_event_requires_separate_review",
    "current_plan_eligible_display_requires_separate_review",
}
CM_REASONS = {
    "capture_scope_or_layout_unverified", "selector_scope", "clock_scope",
    "historical_period_or_observation", "capture_pin", "capture_inventory",
    "capture_source_or_observation", "presentation_inventory",
    "presentation_selector_context", "summary_jurisdictions",
    "summary_column_inventory", "summary_aggregate_mismatch",
    "summary_nonzero_layout", "detail_jurisdictions", "jurisdiction_detail_inventory",
    "jurisdiction_context_or_activity", "jurisdiction_description_status",
    "jurisdiction_reported_amounts", "monthly_row_inventory", "monthly_nonzero_layout",
    "general_total_inventory", "narrow_activity_context", "country_panel_inventory",
    "country_scope", "country_coefficient_inventory", "country_coefficient_entry",
    "country_coefficient_context", "country_reported_coefficient_total",
    "country_unsupported_reported_regime_mix", "duplicated_general_totals_mismatch",
    "country_general_reported_totals", "money_shape", "coefficient_shape",
    "date_shape", "observation_timestamp", "observation_timezone",
    "duplicate_json_key", "invalid_json_constant",
}
ARBA_REASONS = {
    "archive_or_observation_unverified", "scope", "scope_dates", "roles", "pins",
    "pdf_shape", "pdf_layout", "pdf_text", "original_pair_mismatch",
    "modern_original_required", "original_scope", "modern_summary",
    "deduction_rows", "unsupported_archived_credit_layout", "account_inventory",
    "account_context", "comparison_note_shape", "period_inventory",
    "credit_role_inventory", "account_amount_inventory", "unsupported_account_debt_event",
    "money_shape", "negative_zero_shape", "duplicate_json_key",
    "invalid_json_constant", "archived_credit_transcription_mismatch",
}
ARBA_STATUSES = {
    "reported_accumulated_credit_conflict", "reported_period_component_conflict",
    "reported_period_display_credit_difference", "reported_context_comparison_only",
}


class Hold(ValueError):
    """Only fixed, nonidentifying reason codes."""


def _need(condition, reason):
    if not condition:
        raise Hold(reason)


def _keys(obj, fields, reason):
    _need(type(obj) is dict and set(obj) == set(fields), reason)


def _base():
    return dict(
        mode="IIBB_ARCHIVED_EVIDENCE_DIAGNOSTIC_ONLY",
        disposition="HOLD", calculation="HOLD",
        card_scope_verified=False, authority_verified=False,
        historical_source_verified=False, source_authenticity_verified=False,
        portal_session_verified=False, account_owner_verified=False,
        native_original_verified=False, native_receipt_verified=False,
        account_transaction_linked=False, detail_transaction_linked=False,
        country_transaction_linked=False, independently_verified_transaction=False,
        independent_account_coverage_verified=False,
        current_treatment_verified=False, current_eligibility_verified=False,
        current_deduction_eligibility_verified=False, independent_deductions_verified=False,
        current_credit_availability_verified=False, current_balance_verified=False,
        current_debt_verified=False, prior_applied_usage_verified=False,
        current_compensation_verified=False, payment_verified=False,
        plan_eligibility_verified=False, presentacion_allowed=False, import_allowed=False,
        vep_allowed=False, payment_allowed=False, draft_allowed=False,
        compensation_allowed=False, notice_allowed=False, external_actions=0,
    )


def _iso_day(value):
    _need(type(value) is str, "selector_scope")
    d = date.fromisoformat(value)
    _need(d.isoformat() == value, "selector_scope")
    return d


def _manifest(raw, primary, secondary, now):
    _need(type(raw) is bytes and 0 < len(raw) <= MAX_MANIFEST, "manifest_bound")
    doc = read_unique_json(raw)
    _keys(doc, ("format", "route", "scope", "files"), "manifest_inventory")
    _need(doc["format"] == FORMAT and type(doc["route"]) is list
          and tuple(doc["route"]) in (COMARB, ARBA), "diagnostic_route")
    route = tuple(doc["route"])
    fields = CM_SCOPE if route == COMARB else ARBA_SCOPE
    _keys(doc["scope"], fields, "selector_scope_missing_or_incomplete")
    s = doc["scope"]
    roles = ("visible",) if route == COMARB else ("ddjj", "acuse", "account")
    _keys(doc["files"], roles, "source_role_inventory")
    extensions = {"visible": ".json", "ddjj": ".pdf", "acuse": ".pdf", "account": ".json"}
    for role, spec in doc["files"].items():
        _keys(spec, ("name", "sha256"), "source_file_spec")
        name, pin = spec["name"], spec["sha256"]
        # Use the existing protected reader for full directory and file
        # checks; reject non-basename role selections before any I/O.
        _need(type(name) is str and name == Path(name).name and 0 < len(name) <= 255
              and name.casefold().endswith(extensions[role]) and "\\" not in name
              and not any(ord(ch) < 32 or ord(ch) == 127 for ch in name)
              and type(pin) is str and re.fullmatch(r"[a-f0-9]{64}", pin),
              "source_file_spec")
    _need(len({spec["sha256"] for spec in doc["files"].values()}) == len(roles)
          and len({spec["name"].casefold() for spec in doc["files"].values()}) == len(roles),
          "duplicate_source_role")
    _need(primary is not None, "private_source_directory")
    primary = Path(primary)
    _need(primary.is_absolute(), "private_source_directory")
    if route == COMARB:
        _need(secondary is None, "unexpected_secondary_directory")
        from am_hub_fiscal_cm03_art10_visible import VisibleScope, _scope
        scope = VisibleScope(s["holder"], s["owner_cuit"], s["period"], s["filed"],
                             s["arca_transaction"], s["sifere_transaction"], s["activity"],
                             s["observed_at"], s["sede"], doc["files"]["visible"]["sha256"])
        try:
            _scope(scope, now)
        except Exception:
            raise Hold("selector_scope") from None
        locations = {"visible": primary}
    else:
        _need(secondary is not None and Path(secondary).is_absolute()
              and Path(secondary) != primary, "separate_account_source_directory_required")
        from am_hub_fiscal_arba_balance_contrast import ContrastScope, _scope
        scope = ContrastScope(s["owner_cuit"], s["period"], s["expected_reference"],
                               _iso_day(s["expected_due"]), _iso_day(s["expected_filed"]),
                               s["observed_at"])
        try:
            _scope(scope, now)
        except Exception:
            raise Hold("selector_scope") from None
        locations = {"ddjj": primary, "acuse": primary, "account": Path(secondary)}
    return route, scope, doc["files"], locations


def _read(role, spec, folder):
    from am_hub_fiscal_arba_balance_contrast import MAX_PDF, MAX_JSON
    from am_hub_fiscal_cm03_art10_visible import MAX_BYTES
    limit = MAX_BYTES if role == "visible" else MAX_JSON if role == "account" else MAX_PDF
    try:
        raw = read_private(folder, spec["name"], limit=limit)
    except Exception:
        raise Hold("private_source_missing_or_unreadable") from None
    _need(sha256(raw).hexdigest() == spec["sha256"], "private_source_pin_mismatch")
    return raw


def _safe_flags(obj):
    """Reject any unexpected assertion of verified authority/actions before projection."""
    if type(obj) is dict:
        for key, value in obj.items():
            if (key.endswith(("_allowed", "_verified", "_linked"))
                    or key in ("independently_verified_transaction", "tf_principal_treatment_available")):
                _need(value is False, "comparator_safety_flags")
            if key == "external_actions":
                _need(type(value) is int and value == 0, "comparator_safety_flags")
            if key == "calculation":
                _need(value == "HOLD", "comparator_safety_flags")
            if type(value) in (dict, list):
                _safe_flags(value)
    elif type(obj) is list:
        for value in obj:
            if type(value) in (dict, list):
                _safe_flags(value)


def _bool(value):
    _need(type(value) is bool, "comparator_projection_shape")
    return value


def _true_field(result, key):
    value = _bool(result.get(key))
    _need(value, "comparator_projection_shape")
    return value


def _hold_codes(result, allowed):
    values = result.get("holds")
    _need(type(values) is list and bool(values) and all(type(v) is str and v in allowed for v in values)
          and len(set(values)) == len(values), "comparator_hold_codes")
    return list(values)


def _project_cm(result):
    _need(result["disposition"] == "historical_visible_context_match"
          and result.get("reported_jurisdiction_codes") == ["901", "902"]
          and result.get("reported_article") == "10"
          and type(result.get("reported_activity_count")) is int and result["reported_activity_count"] == 1
          and type(result.get("reported_summary_columns_per_row")) is int
          and result["reported_summary_columns_per_row"] == 7, "comparator_projection_shape")
    holds = _hold_codes(result, CM_HOLDS)
    _need(set(holds) == CM_HOLDS, "comparator_hold_codes")
    jurisdictions = result.get("reported_jurisdictions")
    _keys(jurisdictions, ("901", "902"), "comparator_projection_shape")
    country = result.get("reported_country")
    _need(type(country) is dict and result.get("reported_summary_columns_labelled") is False
          and result.get("tf_principal_treatment_available") is False
          and jurisdictions["901"].get("positive_base_at_reported_zero_rate") is True
          and jurisdictions["902"].get("positive_base_at_reported_zero_rate") is False,
          "comparator_projection_shape")
    return dict(
        diagnostic_status="visible_historical_context_compared",
        observations=dict(
            listed_original_scope_match=_true_field(result, "reported_listing_scope_match"),
            listed_references_match_reviewed_scope=_true_field(result, "reported_listing_references_match_scope"),
            jurisdiction_details_context_match=_true_field(result, "reported_detail_context_match"),
            country_context_match=_true_field(result, "reported_country_context_match"),
            summary_monetary_columns_match=_true_field(result, "reported_summary_totals_match"),
            jurisdiction_count=2, historical_article="10", historical_activity_count=1,
            country_reported_jurisdiction_base_sum_matches=_true_field(country, "reported_jurisdiction_base_sum_matches"),
            positive_base_at_reported_zero_rate={
                j: _bool(jurisdictions[j].get("positive_base_at_reported_zero_rate")) for j in ("901", "902")
            },
            summary_column_labels_available=_bool(result.get("reported_summary_columns_labelled")),
            current_treatment_inferred=False, tf_principal_treatment_available=False,
        ),
        holds=holds,
        next_evidence=[
            "native_original_and_separate_acuse_via_authorized_consultation_no_bypass",
            "independent_full_current_regime_activity_treatment_and_rate",
            "independent_jurisdictional_deductions_and_balances",
            "verified_card_scope_required_before_any_separate_workflow",
        ],
    )


def _project_arba(result):
    _need(result["disposition"] == "HOLD" and result.get("comparison_status") in ARBA_STATUSES,
          "comparator_projection_shape")
    holds = _hold_codes(result, ARBA_HOLDS)
    _need(ARBA_REQUIRED_HOLDS <= set(holds) and result.get("account_prior_carry_embedded") is False,
          "comparator_hold_codes")
    metrics = result.get("numeric_matches")
    _keys(metrics, (
        "period_debit", "deduction_roles", "observed_deduction_detail_total",
        "signed_period_balance", "account_period_display_arithmetic",
        "display_credit_equals_archived_deductions",
        "archived_accumulated_credit_equals_account_credit_total",
    ), "comparator_projection_shape")
    roles = metrics["deduction_roles"]
    _keys(roles, ("RETENCION I.B.", "RETENCION BANCARIA", "PERCEPCION I.B."), "comparator_projection_shape")
    _need(all(type(v) is bool for k,v in metrics.items() if k != "deduction_roles")
          and all(type(v) is bool for v in roles.values()), "comparator_projection_shape")
    period_components_match = (
        metrics["period_debit"] and metrics["observed_deduction_detail_total"]
        and all(roles.values()) and metrics["signed_period_balance"]
        and metrics["account_period_display_arithmetic"]
    )
    expected_status = (
        "reported_accumulated_credit_conflict" if not metrics["archived_accumulated_credit_equals_account_credit_total"]
        else "reported_period_component_conflict" if not period_components_match
        else "reported_period_display_credit_difference" if not metrics["display_credit_equals_archived_deductions"]
        else "reported_context_comparison_only"
    )
    _need(result["comparison_status"] == expected_status, "comparator_projection_shape")
    _need(type(result.get("reported_account_totals")) is dict
          and result["reported_account_totals"].get("debt_event") == "PLAN DE PAGOS",
          "comparator_projection_shape")
    return dict(
        diagnostic_status=result["comparison_status"],
        observations=dict(
            archive_original_receipt_documentary_match=_true_field(result, "archived_original_receipt_documentary_match"),
            account_suffix_and_copied_return_context_match=_true_field(result, "account_suffix_and_copied_return_context_match"),
            account_prior_carry_embedded=_bool(result.get("account_prior_carry_embedded")),
            period_debit_match=_bool(metrics["period_debit"]),
            deduction_roles_match={
                "R": _bool(roles["RETENCION I.B."]), "B": _bool(roles["RETENCION BANCARIA"]),
                "P": _bool(roles["PERCEPCION I.B."]),
            },
            deduction_detail_total_match=_bool(metrics["observed_deduction_detail_total"]),
            signed_period_balance_match=_bool(metrics["signed_period_balance"]),
            account_period_display_arithmetic_match=_bool(metrics["account_period_display_arithmetic"]),
            display_credit_equals_archived_deductions=_bool(metrics["display_credit_equals_archived_deductions"]),
            display_credit_difference_retained_in_private_comparator=not metrics["display_credit_equals_archived_deductions"],
            display_credit_rounding_candidate_only=_bool(result.get("period_credit_display_rounding_candidate_only")),
            accumulated_credit_equals_account_credit_total=_bool(metrics["archived_accumulated_credit_equals_account_credit_total"]),
            separate_plan_event_observed=True,
            nonzero_updated_debt_display_observed="period_updated_debt_nonzero_observation_requires_review" in holds,
            nonzero_account_debt_plan_event_observed="account_debt_reported_under_plan_event_requires_separate_review" in holds,
            nonzero_current_plan_eligible_display_observed="current_plan_eligible_display_requires_separate_review" in holds,
        ),
        holds=holds,
        next_evidence=[
            "full_owner_independent_account_capture_exact_period_and_cutoff",
            "separate_prior_carry_and_imputation_movements",
            "independent_plan_debt_scope_no_netting",
            "fresh_current_deduction_eligibility_and_availability",
            "verified_card_scope_required_before_any_separate_workflow",
        ],
    )


def review_archived_iibb_diagnostic(primary_dir, secondary_dir, manifest_bytes, *, now=None):
    """Read exact private sources and emit a strictly redacted HOLD diagnostic.

    The operator needs the previously reviewed scope independently of the
    untrusted parser. No scope/card/DB credential is minted and no route
    result can be promoted to an intake, calculation or notification.
    """
    report = _base()
    try:
        now = datetime.now(TZ) if now is None else now
        route, scope, specs, locations = _manifest(manifest_bytes, primary_dir, secondary_dir, now)
        report["route"] = list(route)
        files = {}
        for role, spec in specs.items():
            try:
                files[role] = _read(role, spec, locations[role])
            except Hold as exc:
                return dict(report, reason=str(exc), failed_role=role)
        if route == COMARB:
            from am_hub_fiscal_cm03_art10_visible import review_historical_art10_visible
            result = review_historical_art10_visible(files["visible"], scope, now=now)
            allowed_reasons = CM_REASONS
            projector = _project_cm
        else:
            from am_hub_fiscal_arba_balance_contrast import compare_historical_arba_balance
            result = compare_historical_arba_balance(files, {k: v["sha256"] for k, v in specs.items()},
                                                      scope, now=now)
            allowed_reasons = ARBA_REASONS
            projector = _project_arba
        _need(type(result) is dict and result.get("calculation") == "HOLD"
              and type(result.get("external_actions")) is int and result["external_actions"] == 0,
              "comparator_safety_flags")
        _safe_flags(result)
        if "reason" in result:
            code = result["reason"]
            reason = code if type(code) is str and code in allowed_reasons else "comparator_rejected_source"
            return dict(report, reason=reason)
        projected = projector(result)
        # Exact re-read after comparison before any diagnostic is delivered.
        for role, spec in specs.items():
            try:
                _need(_read(role, spec, locations[role]) == files[role], "private_source_changed")
            except Hold:
                return dict(report, reason="private_source_changed", failed_role=role)
        return dict(report, source_role_count=len(specs), source_pins_rechecked=True,
                    **projected)
    except Hold as exc:
        return dict(report, reason=str(exc))
    except Exception:
        return dict(report, reason="private_manifest_or_comparator_unverified")
