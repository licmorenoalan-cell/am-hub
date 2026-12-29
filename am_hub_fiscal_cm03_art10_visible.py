"""Read-only contextual comparison of a pinned structured Consultas transcription.

This is not an issuer PDF/receipt parser. The capture was manually transcribed
from visible UI, so even a complete match is only a match of the reported
historical observations to the selected scope. All current determination,
authority and execution flags remain false, including historical source
authentication and transaction-linkage of jurisdictional detail. No I/O,
portal, persistence, calculations of tax or fiscal writer dependencies.
"""
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import json
import re
import unicodedata
from zoneinfo import ZoneInfo

from am_hub_fiscal_onboarding import validate_cuit

SOURCE = "SIFERE WEB - Módulo Consultas; manual structured transcription of authenticated visible UI, not original PDF/acuse"
PDF_STATUS = "ERR_BLOCKED_BY_CLIENT"
LIMITS = (
    "No native PDF or receipt was downloaded; no new declaration, any write or tax determination.",
    "Consultas reports up to 7-day lag. These are past declared figures; current activity allocation, tax treatment and independent deductions remain unverified.",
)
JURISDICTIONS = ("901", "902")
MONTHLY = (
    "Impuesto determinado", "Saldo a Favor DDJJ anteriores",
    "Total Retenciones soportadas", "Total de Recaudaciones Bancarias soportadas",
    "Total Percepciones a deducir", "Total Percepciones Aduaneras a deducir",
    "Total de deducciones", "Subtotal a favor del contribuyente",
    "Subtotal a favor de la D.G.R.", "Total Otros Debitos", "Intereses",
    "Monto a Ingresar", "Subtotal 2 a favor del contribuyente",
    "Créditos de este anticipo", "Pagos no Bancarios", "Otros Créditos",
    "Monto a Pagar", "Total a favor del Contribuyente",
)
GENERAL = (
    "Total de Ingresos en el País", "Total de Montos No Gravados y Exentos",
    "Total Exportaciones", "Total IVA", "Total Impuestos Internos",
    "Total Venta Bs. de Uso", "Total Otros", "Base Imponible Total",
)
PRESENTATION = {
    "holder", "cuit", "period", "sequence", "filed", "form",
    "arca_transaction", "sifere_transaction", "version",
}
DETAIL = {
    "holder", "cuit", "period", "sequence", "filed", "form", "jurisdiction",
    "coefficient", "article", "activity", "description", "reported_base",
    "reported_adjustment", "reported_net", "reported_rate", "reported_tax",
    "monthly", "general_totals",
}
COUNTRY = {
    "holder", "cuit", "sede", "activity", "article", "article_2",
    "article_6_13", "article_14", "coefficients", "coefficient_total",
}
SCOPE_CONTEXT_FIELDS = ("holder", "cuit", "period", "sequence", "filed", "form")
MAX_BYTES = 131072
TZ = ZoneInfo("America/Argentina/Buenos_Aires")
ZERO = Decimal("0.00")


class Hold(ValueError):
    """Only fixed, private-data-free reason codes may be exposed."""


def _need(condition, reason):
    if not condition:
        raise Hold(reason)


@dataclass(frozen=True)
class VisibleScope:
    """Caller-reviewed selector context; not a grant of authority.

    Supply the scope independently of the untrusted input parser. The digest
    binds the exact capture bytes that were reviewed, not their authenticity.
    The scope can itself derive from the same operator observation; a match
    never asserts externally authenticated or independent transaction proof.
    """
    holder: str
    cuit: str
    period: str
    filed: str
    arca_transaction: str
    sifere_transaction: str
    activity: str
    observed_at: str
    sede: str
    capture_sha256: str


def _empty_report():
    return dict(
        mode="CM03_ART10_VISIBLE_TRANSCRIPTION_ONLY",
        disposition="HOLD", calculation="HOLD",
        historical_source_verified=False, native_original_verified=False,
        native_receipt_verified=False, portal_session_verified=False,
        detail_transaction_linked=False, country_transaction_linked=False,
        independently_verified_transaction=False, authority_verified=False,
        current_treatment_verified=False, current_eligibility_verified=False,
        current_balance_verified=False, independent_deductions_verified=False,
        presentacion_allowed=False, import_allowed=False, vep_allowed=False,
        payment_allowed=False, draft_allowed=False, external_actions=0,
    )


def _exact_keys(value, keys, reason):
    _need(type(value) is dict and set(value) == set(keys), reason)


def _unique_object(pairs):
    result = {}
    for k, value in pairs:
        _need(k not in result, "duplicate_json_key")
        result[k] = value
    return result


def _reject_constant(_value):
    raise Hold("invalid_json_constant")


def _safe_visible_text(value, max_length):
    return (
        type(value) is str and 0 < len(value) <= max_length and value == value.strip()
        and all(not unicodedata.category(ch).startswith("C") for ch in value)
    )


def _strict_date(value):
    _need(type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value),
          "date_shape")
    return date.fromisoformat(value)


def _strict_timestamp(value):
    _need(type(value) is str and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}-03:00", value
    ), "observation_timestamp")
    parsed = datetime.fromisoformat(value)
    _need(parsed.astimezone(TZ).isoformat() == value, "observation_timezone")
    return parsed


def _amount(value):
    # Narrow observed normalized transcription grammar: two decimal places,
    # no thousands separators, negatives, signs, floats, or special values.
    _need(type(value) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,14})\.[0-9]{2}", value),
          "money_shape")
    return Decimal(value)


def _coefficient(value):
    _need(type(value) is str and re.fullmatch(r"(?:0\.[0-9]{4}|1\.0000)", value),
          "coefficient_shape")
    return Decimal(value)


def _scope(scope, now):
    _need(type(scope) is VisibleScope and _safe_visible_text(scope.holder, 200)
          and type(scope.cuit) is str and re.fullmatch(r"[0-9]{11}", scope.cuit)
          and validate_cuit(scope.cuit) == scope.cuit
          and type(scope.period) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])", scope.period)
          and type(scope.arca_transaction) is str and re.fullmatch(r"[0-9]{9,12}", scope.arca_transaction)
          and type(scope.sifere_transaction) is str and re.fullmatch(r"[0-9]{9,12}", scope.sifere_transaction)
          and scope.arca_transaction != scope.sifere_transaction
          and type(scope.activity) is str and re.fullmatch(r"[0-9]{6}", scope.activity)
          and int(scope.activity) > 0 and scope.sede in JURISDICTIONS
          and type(scope.capture_sha256) is str and re.fullmatch(r"[a-f0-9]{64}", scope.capture_sha256),
          "selector_scope")
    _need(type(now) is datetime and now.tzinfo is not None and now.utcoffset() is not None,
          "clock_scope")
    observed = _strict_timestamp(scope.observed_at)
    filed = _strict_date(scope.filed)
    year, month = (int(x) for x in scope.period.split("-"))
    close = date(year, month, monthrange(year, month)[1])
    _need(close < filed <= observed.date() and observed <= now, "historical_period_or_observation")
    return close


def _decode(raw, scope):
    _need(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES
          and sha256(raw).hexdigest() == scope.capture_sha256, "capture_pin")
    data = json.loads(raw.decode("utf-8", errors="strict"), object_pairs_hook=_unique_object,
                      parse_constant=_reject_constant)
    _exact_keys(data, {"source", "observed_at", "source_pdf_status", "presentation",
                       "summary", "details", "country", "limits"}, "capture_inventory")
    _need(data["source"] == SOURCE and data["source_pdf_status"] == PDF_STATUS
          and type(data["limits"]) is list and tuple(data["limits"]) == LIMITS
          and data["observed_at"] == scope.observed_at, "capture_source_or_observation")
    return data


def _presentation(data, scope):
    _exact_keys(data, PRESENTATION, "presentation_inventory")
    expected = dict(
        holder=scope.holder, cuit=scope.cuit, period=scope.period, sequence=0,
        filed=scope.filed, form="5866", version="600",
        arca_transaction=scope.arca_transaction, sifere_transaction=scope.sifere_transaction,
    )
    _need(type(data["sequence"]) is int and data == expected, "presentation_selector_context")
    return {k: data[k] for k in SCOPE_CONTEXT_FIELDS}


def _summary(data):
    _exact_keys(data, {*JURISDICTIONS, "total"}, "summary_jurisdictions")
    # All seven amounts as transcribed; their original column labels are not
    # embedded in this capture, so do not attach invented semantics to them.
    parsed = {}
    for k in (*JURISDICTIONS, "total"):
        _need(type(data[k]) is list and len(data[k]) == 7, "summary_column_inventory")
        parsed[k] = tuple(_amount(x) for x in data[k])
    _need(all(parsed["901"][i] + parsed["902"][i] == parsed["total"][i]
              for i in range(7)), "summary_aggregate_mismatch")
    _need(all(a == ZERO for row in parsed.values() for a in row), "summary_nonzero_layout")


def _detail(data, jur, context, scope):
    _exact_keys(data, DETAIL, "jurisdiction_detail_inventory")
    _need(type(data["sequence"]) is int and {k: data[k] for k in SCOPE_CONTEXT_FIELDS} == context
          and data["jurisdiction"] == jur and data["article"] == "10"
          and data["activity"] == scope.activity
          and _safe_visible_text(data["description"], 240), "jurisdiction_context_or_activity")
    # Activity description is contextual only. Explicit denial/status text
    # must not be silently accepted as a historical description.
    text = unicodedata.normalize("NFKD", data["description"]).casefold()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    _need(not re.search(r"\b(?:rechaz\w*|denegad\w*|borrador|anulad\w*|pendiente|estado|"
                        r"ddjj|presentacion|observacion|invalid\w*|error\w*)\b", text),
          "jurisdiction_description_status")
    base, adjustment, net, rate, tax = (_amount(data[k]) for k in
        ("reported_base", "reported_adjustment", "reported_net", "reported_rate", "reported_tax"))
    # Narrow positive/zero layout, not a tax computation. Preserve declared
    # values and reject any unsupported adjustments or nonzero reported tax.
    _need(adjustment == ZERO and net == base + adjustment and rate <= 100 and tax == ZERO
          and (base == ZERO or rate == ZERO), "jurisdiction_reported_amounts")
    _exact_keys(data["monthly"], MONTHLY, "monthly_row_inventory")
    _need(all(_amount(data["monthly"][k]) == ZERO for k in MONTHLY), "monthly_nonzero_layout")
    _exact_keys(data["general_totals"], GENERAL, "general_total_inventory")
    generals = {k: _amount(data["general_totals"][k]) for k in GENERAL}
    coef = _coefficient(data["coefficient"])
    return dict(
        description=data["description"], base=base, adjustment=adjustment, net=net,
        rate=rate, tax=tax, coefficient=coef, generals=generals,
    )


def _country(data, scope, detail, close):
    _exact_keys(data, COUNTRY, "country_panel_inventory")
    _need((data["holder"], data["cuit"], data["sede"], data["activity"], data["article"])
          == (scope.holder, scope.cuit, scope.sede, scope.activity, "10"), "country_scope")
    _exact_keys(data["coefficients"], JURISDICTIONS, "country_coefficient_inventory")
    coefficients = {}
    for jur in JURISDICTIONS:
        entry = data["coefficients"][jur]
        _exact_keys(entry, {"value", "start"}, "country_coefficient_entry")
        coefficients[jur] = _coefficient(entry["value"])
        _need(coefficients[jur] == detail[jur]["coefficient"]
              and _strict_date(entry["start"]) <= close, "country_coefficient_context")
    _need(sum(coefficients.values()) == _coefficient(data["coefficient_total"]),
          "country_reported_coefficient_total")
    # Reporting consistency only, never Article 2 allocation or sum-to-one.
    article_2, article_6_13, article_14 = (_amount(data[k]) for k in
                                         ("article_2", "article_6_13", "article_14"))
    _need(article_2 == ZERO and article_14 == ZERO and article_6_13 > ZERO,
          "country_unsupported_reported_regime_mix")
    general = detail["901"]["generals"]
    _need(general == detail["902"]["generals"], "duplicated_general_totals_mismatch")
    # These simultaneously reported numbers are NOT an exemption finding.
    # In this observed layout income, non-taxed+exempt combined amount, and
    # base are all the same positive value. Do not subtract or classify them.
    _need(general[GENERAL[0]] == general[GENERAL[1]] == general[GENERAL[-1]]
          and all(general[k] == ZERO for k in GENERAL[2:-1])
          and sum((article_2, article_6_13, article_14)) == general[GENERAL[-1]]
          and sum(detail[j]["net"] for j in JURISDICTIONS) == general[GENERAL[-1]],
          "country_general_reported_totals")
    return article_2, article_6_13, article_14, general, coefficients


def _display(value):
    return f"{value:.2f}"


def review_historical_art10_visible(raw, scope, *, now=None):
    """Compare a bounded exact JSON byte capture, with explicit HOLD outputs.

    Successful output contains only reported historical amounts and indicators
    for the narrow observed layout, not identifiers/names/transactions/raw
    descriptions. The caller is responsible for private handling of the
    returned financial figures. A full comparison never authenticates PDFs,
    native acuse or current authority. No input actual or synthetic is treated
    as a declaration, payment, calculation or current assignment.
    """
    report = _empty_report()
    try:
        now = datetime.now(TZ) if now is None else now
        close = _scope(scope, now)
        data = _decode(raw, scope)
        context = _presentation(data["presentation"], scope)
        _summary(data["summary"])
        _exact_keys(data["details"], JURISDICTIONS, "detail_jurisdictions")
        detail = {j: _detail(data["details"][j], j, context, scope) for j in JURISDICTIONS}
        _need(detail["901"]["description"] == detail["902"]["description"]
              and detail["901"]["base"] > ZERO and detail["901"]["rate"] == ZERO
              and detail["902"]["base"] == ZERO and detail["902"]["rate"] > ZERO,
              "narrow_activity_context")
        a2, a6_13, a14, general, coefficients = _country(data["country"], scope, detail, close)
        return dict(
            report, disposition="historical_visible_context_match",
            transcription_context_match=True, reported_listing_scope_match=True,
            reported_listing_references_match_scope=True,
            reported_detail_context_match=True, reported_country_context_match=True,
            reported_summary_totals_match=True,
            reported_summary_columns_per_row=7, reported_summary_columns_labelled=False,
            reported_jurisdiction_codes=list(JURISDICTIONS), reported_article="10",
            reported_activity_count=1,
            reported_jurisdictions={
                j: dict(
                    base=_display(detail[j]["base"]), net=_display(detail[j]["net"]),
                    adjustment=_display(detail[j]["adjustment"]), rate=_display(detail[j]["rate"]),
                    tax=_display(detail[j]["tax"]), coefficient=f"{coefficients[j]:.4f}",
                    positive_base_at_reported_zero_rate=(detail[j]["base"] > ZERO and detail[j]["rate"] == ZERO),
                    reported_monthly_rows_zero=True,
                ) for j in JURISDICTIONS
            },
            reported_country=dict(
                article_2=_display(a2), article_6_13=_display(a6_13), article_14=_display(a14),
                income=_display(general[GENERAL[0]]),
                combined_non_taxed_and_exempt_label_only=_display(general[GENERAL[1]]),
                base=_display(general[GENERAL[-1]]),
                reported_jurisdiction_base_sum_matches=True,
                reported_coefficient_total=f"{sum(coefficients.values()):.4f}",
            ),
            tf_principal_treatment_available=False,
            holds=[
                "manual_visible_transcription_not_native_original_or_receipt",
                "native_pdf_blocked_no_bypass",
                "details_and_country_transactions_not_embedded",
                "source_authenticity_and_independent_verification_not_proven",
                "summary_column_labels_not_transcribed",
                "current_regime_activity_treatment_and_rate_not_verified",
                "independent_deductions_and_provincial_ledger_not_verified",
                "consultas_may_lag_up_to_seven_days",
            ],
        )
    except Hold as exc:
        return dict(report, reason=str(exc))
    except Exception:
        return dict(report, reason="capture_scope_or_layout_unverified")
