"""Synthetic transcriptions; no actual taxpayer evidence in tests or repo."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
import json

import pytest

from am_hub_fiscal_cm03_art10_visible import (
    GENERAL, JURISDICTIONS, LIMITS, MAX_BYTES, MONTHLY, PDF_STATUS, SOURCE,
    VisibleScope, review_historical_art10_visible,
)

NOW = datetime.fromisoformat("2026-12-20T12:00:00-03:00")
OBSERVED = "2026-12-20T11:00:00-03:00"
HOLDER = "DEMO TIGRE"
OWNER = "00000000019"
PERIOD = "2026-10"
FILED = "2026-11-15"
ARCA = "9999999990"
SIFERE = "9999999991"
ACTIVITY = "345678"
POSITIVE = "123456.78"
ZERO = "0.00"


def example():
    context = dict(holder=HOLDER, cuit=OWNER, period=PERIOD, sequence=0, filed=FILED, form="5866")
    summary = {jur: ["0.00"] * 7 for jur in (*JURISDICTIONS, "total")}
    details = {}
    for jur, base, rate, coef in (
        ("901", POSITIVE, ZERO, "0.1200"), ("902", ZERO, "4.00", "0.3400"),
    ):
        details[jur] = dict(
            context, jurisdiction=jur, coefficient=coef, article="10",
            activity=ACTIVITY, description="DEMO actividad profesional ficticia",
            reported_base=base, reported_adjustment=ZERO, reported_net=base,
            reported_rate=rate, reported_tax=ZERO,
            monthly=dict.fromkeys(MONTHLY, ZERO),
            general_totals={k: POSITIVE if k in (GENERAL[0], GENERAL[1], GENERAL[-1])
                            else ZERO for k in GENERAL},
        )
    country = dict(
        holder=HOLDER, cuit=OWNER, sede="902", activity=ACTIVITY, article="10",
        article_2=ZERO, article_6_13=POSITIVE, article_14=ZERO,
        coefficients={j: dict(value=details[j]["coefficient"], start="2026-10-01")
                      for j in JURISDICTIONS},
        coefficient_total="0.4600",
    )
    return dict(
        source=SOURCE, observed_at=OBSERVED, source_pdf_status=PDF_STATUS,
        presentation=dict(context, arca_transaction=ARCA, sifere_transaction=SIFERE, version="600"),
        summary=summary, details=details, country=country, limits=list(LIMITS),
    )


def pack(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def scope(raw):
    return VisibleScope(HOLDER, OWNER, PERIOD, FILED, ARCA, SIFERE, ACTIVITY, OBSERVED,
                        "902", sha256(raw).hexdigest())


def run(obj=None, *, scope_changes=None, raw=None, now=NOW):
    raw = pack(example() if obj is None else obj) if raw is None else raw
    expected = replace(scope(raw), **(scope_changes or {}))
    return review_historical_art10_visible(raw, expected, now=now)


def safe(r):
    assert r["calculation"] == "HOLD" and r["external_actions"] == 0
    assert not any(v for k, v in r.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert not r["detail_transaction_linked"] and not r["country_transaction_linked"]
    for private in (HOLDER, OWNER, ARCA, SIFERE, ACTIVITY, "DEMO actividad profesional ficticia"):
        assert private not in str(r)


def hold(r):
    safe(r)
    assert r["disposition"] == "HOLD"
    assert "reported_jurisdictions" not in r and "reported_country" not in r
    assert type(r["reason"]) is str and 0 < len(r["reason"]) < 100


def test_reported_historical_context_match_does_not_authenticate_or_calculate():
    r = run()
    safe(r)
    assert r["disposition"] == "historical_visible_context_match", r
    assert r["reported_listing_scope_match"] and r["reported_listing_references_match_scope"]
    assert r["reported_detail_context_match"] and r["reported_country_context_match"]
    assert r["reported_summary_totals_match"]
    assert not r["reported_summary_columns_labelled"]
    assert r["reported_summary_columns_per_row"] == 7
    assert r["reported_jurisdiction_codes"] == ["901", "902"]
    assert r["reported_activity_count"] == 1 and r["reported_article"] == "10"
    assert r["reported_jurisdictions"]["901"]["base"] == POSITIVE
    assert r["reported_jurisdictions"]["901"]["positive_base_at_reported_zero_rate"]
    assert r["reported_jurisdictions"]["902"]["base"] == ZERO
    assert r["reported_jurisdictions"]["902"]["rate"] == "4.00"
    assert not r["reported_jurisdictions"]["902"]["positive_base_at_reported_zero_rate"]
    country = r["reported_country"]
    assert country["article_2"] == country["article_14"] == ZERO
    assert country["article_6_13"] == country["base"] == country["income"] == POSITIVE
    assert country["combined_non_taxed_and_exempt_label_only"] == POSITIVE
    assert country["reported_coefficient_total"] == "0.4600"  # not Article 2 sum-to-one
    assert not r["tf_principal_treatment_available"]
    assert "native_pdf_blocked_no_bypass" in r["holds"]


@pytest.mark.parametrize("path,value", [
    (("source",), "Native official PDF"),
    (("source_pdf_status",), "SUCCESS"),
    (("limits",), ["All current values confirmed"]),
    (("observed_at",), "2026-12-20T10:00:00-03:00"),
    (("presentation", "holder"), "DEMO OTHER"),
    (("presentation", "cuit"), "00000000027"),
    (("presentation", "period"), "2026-11"),
    (("presentation", "sequence"), True),
    (("presentation", "sequence"), False),
    (("presentation", "sequence"), 1),
    (("presentation", "filed"), "2026-10-31"),
    (("presentation", "form"), "5865"),
    (("presentation", "version"), "601"),
    (("presentation", "arca_transaction"), "9999999993"),
    (("presentation", "sifere_transaction"), "9999999994"),
    (("presentation", "sifere_transaction"), ARCA),
    (("summary", "901"), [ZERO] * 6),
    (("summary", "902", 0), "1.00"),
    (("summary", "total", 0), "1.00"),
    (("summary", "901", 0), "-0.00"),
    (("summary", "901", 0), 0),
    (("details", "901", "holder"), "DEMO OTHER"),
    (("details", "901", "cuit"), "00000000027"),
    (("details", "901", "period"), "2026-11"),
    (("details", "901", "sequence"), False),
    (("details", "901", "sequence"), 1),
    (("details", "901", "filed"), "2026-11-16"),
    (("details", "901", "form"), "5865"),
    (("details", "901", "jurisdiction"), "902"),
    (("details", "901", "article"), "2"),
    (("details", "901", "article"), "14"),
    (("details", "901", "activity"), "654321"),
    (("details", "901", "description"), "Actividad distinta"),
    (("details", "901", "description"), "Actividad\nOtra"),
    (("details", "901", "coefficient"), "0.120"),
    (("details", "901", "reported_base"), "123.456,78"),
    (("details", "901", "reported_base"), "0123456.78"),
    (("details", "901", "reported_net"), "123456.79"),
    (("details", "901", "reported_adjustment"), "1.00"),
    (("details", "901", "reported_rate"), "4.00"),
    (("details", "901", "reported_tax"), "1.00"),
    (("details", "902", "reported_rate"), "0.00"),
    (("details", "902", "reported_rate"), "101.00"),
    (("details", "902", "reported_tax"), "1.00"),
    (("details", "901", "monthly", "Total Retenciones soportadas"), "1.00"),
    (("details", "901", "monthly", "Monto a Pagar"), "1.00"),
    (("details", "902", "general_totals", GENERAL[0]), "123456.79"),
    (("country", "holder"), "DEMO OTHER"),
    (("country", "cuit"), "00000000027"),
    (("country", "sede"), "901"),
    (("country", "activity"), "234567"),
    (("country", "article"), "14"),
    (("country", "article_2"), "1.00"),
    (("country", "article_6_13"), "123456.79"),
    (("country", "article_14"), "1.00"),
    (("country", "coefficients", "901", "value"), "0.1300"),
    (("country", "coefficients", "901", "start"), "2026-11-01"),
    (("country", "coefficients", "901", "start"), "2026-10-32"),
    (("country", "coefficient_total"), "0.4500"),
])
def test_rehashed_but_modified_capture_is_held(path, value):
    sample = example()
    cursor = sample
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = value
    hold(run(sample))


@pytest.mark.parametrize("path", [
    ("source_pdf_status",), ("presentation", "arca_transaction"),
    ("summary", "902"), ("details", "902"), ("country", "coefficients", "902"),
    ("details", "901", "monthly", "Monto a Ingresar"),
    ("details", "901", "general_totals", GENERAL[1]),
    ("country", "article_6_13"),
])
def test_missing_required_row_or_role_is_not_zero(path):
    sample = example()
    cursor = sample
    for key in path[:-1]:
        cursor = cursor[key]
    del cursor[path[-1]]
    hold(run(sample))


@pytest.mark.parametrize("path", [
    (), ("presentation",), ("summary",), ("details",),
    ("details", "901"), ("details", "901", "monthly"),
    ("details", "901", "general_totals"), ("country",),
    ("country", "coefficients"), ("country", "coefficients", "901"),
])
def test_unobserved_keys_do_not_get_silently_dropped(path):
    sample = example()
    cursor = sample
    for key in path:
        cursor = cursor[key]
    cursor["unknown"] = ZERO
    hold(run(sample))


def test_swapped_details_and_balanced_nonzero_monetary_summary_are_held():
    sample = example()
    sample["details"]["901"], sample["details"]["902"] = sample["details"]["902"], sample["details"]["901"]
    hold(run(sample))
    sample = example()
    sample["summary"]["901"][0] = sample["summary"]["total"][0] = "1.00"
    hold(run(sample))


@pytest.mark.parametrize("field", (GENERAL[0], GENERAL[1], GENERAL[2], GENERAL[-1]))
def test_both_copies_modified_identically_still_do_not_override_country(field):
    sample = example()
    for detail in sample["details"].values():
        detail["general_totals"][field] = "123456.79"
    hold(run(sample))


def test_both_descriptions_with_denial_are_held_even_when_identical():
    sample = example()
    for detail in sample["details"].values():
        detail["description"] = "Actividad observación rechazada"
    hold(run(sample))


@pytest.mark.parametrize("changes", [
    {"capture_sha256": "a" * 64}, {"capture_sha256": "X"},
    {"holder": "DEMO OTHER"}, {"cuit": "00000000027"},
    {"period": "2026-11"}, {"arca_transaction": "9999999992"},
    {"sifere_transaction": "9999999992"}, {"sifere_transaction": ARCA},
    {"activity": "654321"}, {"observed_at": "2026-12-20T11:00:00+00:00"},
    {"observed_at": "2026-12-20T13:00:00-03:00"},
    {"sede": "901"}, {"filed": "2026-10-31"},
])
def test_caller_scope_and_exact_pin_do_not_follow_mutated_capture(changes):
    hold(run(scope_changes=changes))


@pytest.mark.parametrize("raw", [
    b'{"source":1,"source":2}', b'{"source":NaN}', b'{"source":Infinity}',
    b'', b'\xff', b'{}' + b' ' * MAX_BYTES, b'[]',
])
def test_duplicate_or_invalid_json_and_oversized_input_are_held(raw):
    hold(run(raw=raw))


def test_nested_duplicate_json_key_is_held_even_with_correct_pin():
    raw = pack(example()).replace(b'"sequence":0', b'"sequence":9,"sequence":0', 1)
    r = run(raw=raw)
    hold(r)
    assert r["reason"] == "duplicate_json_key"


def test_local_observation_clock_rejects_future_capture_and_naive_clock():
    hold(run(now=datetime.fromisoformat("2026-12-20T10:59:59-03:00")))
    hold(run(now=datetime(2026, 12, 20, 12)))


def test_same_positive_base_change_passes_as_different_pinned_report_not_as_tax():
    # With a separately reviewed replacement capture and internal consistency
    # a reported historical amount may differ. It does not create authority.
    sample = deepcopy(example())
    amount = "500.00"
    sample["details"]["901"]["reported_base"] = amount
    sample["details"]["901"]["reported_net"] = amount
    for d in sample["details"].values():
        for k in (GENERAL[0], GENERAL[1], GENERAL[-1]):
            d["general_totals"][k] = amount
    sample["country"]["article_6_13"] = amount
    r = run(sample); safe(r)
    assert r["disposition"] == "historical_visible_context_match"
    assert r["reported_country"]["base"] == amount
    assert r["reported_country"]["combined_non_taxed_and_exempt_label_only"] == amount
