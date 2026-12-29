"""Synthetic archives & transcriptions; no real names, balances or document refs."""
from dataclasses import replace
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import json

import pytest
from reportlab.pdfgen import canvas

from am_hub_fiscal_arba_balance_contrast import (
    CREDIT_ROLES, SOURCE, ContrastScope, compare_historical_arba_balance,
)
from test_fiscal_arba_multipage import SUMMARY, ANNEX, ACK_NOV, SINGLE, DEDUCTIONS
from test_fiscal_iibb_local_check import ARBA, ACK

OWNER = "00000000019"
REF = "999999990"
PERIOD = "2026-11"
FILED = date(2026, 12, 3)
DUE = date(2026, 12, 29)
OBS = "2026-12-29T10:00:00-03:00"
NOW = datetime.fromisoformat("2026-12-29T10:01:00-03:00")
SCOPE = ContrastScope(OWNER, PERIOD, REF, DUE, FILED, OBS)


def pdf(pages):
    buf = BytesIO()
    c = canvas.Canvas(buf, invariant=True)
    for page in pages:
        t = c.beginText(30, 800); t.setFont("Helvetica", 10); t.setLeading(8)
        for line in page.splitlines():
            t.textLine(line)
        c.drawText(t); c.showPage()
    c.save()
    return buf.getvalue()


def summary(original=SUMMARY, *, exact_credit=False):
    # Existing validated synthetic modern layout; three distinct deduction
    # roles. Tax 8.70, sum 58.76, one-decimal period result -50.00,
    # prior credit 100.00 and accumulated credit 150.00.
    total, perc = ("58,70", "23,40") if exact_credit else ("58,76", "23,46")
    def row(value):
        return f"$ {value} $ 0,00 $ 0,00 $ {value}\n"
    replacement = ("Deducciones del contribuyenteDeducciones de los agentes\nAgregadas Eliminadas Total\n"
                   + row(total) + row("15,20") + row("20,10") + row(perc) + row("0,00"))
    return original.replace(DEDUCTIONS, replacement).replace(
        replacement + "$ 0,00\n$ 58,70\n", replacement + "$ 0,00\n$ " + total + "\n")


def observation(*, exact_credit=False):
    perc = "23.40" if exact_credit else "23.46"
    return dict(
        observed_at=OBS, source=SOURCE, cuit_ending=OWNER[-4:],
        period=PERIOD, return_receipt=REF, return_filing_date=FILED.isoformat(),
        return_accumulated_credit="150.00",
        observed_current_period=dict(
            debit="8.70", credit_display="58.70", balance="-50.00", updated_debt="0.00",
            credits_detail=dict(zip(CREDIT_ROLES, ("15.20", "20.10", perc))),
        ),
        observed_account=dict(
            credit_total="170.00", debt_total="20.00", debt_event="PLAN DE PAGOS",
            debt_eligible_for_current_plan="0.00",
        ),
        comparison="DEMO transcription, do not infer netting from reported totals.",
    )


def pack(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def fixture(*, obj=None, single=False, exact_credit=False):
    obj = observation(exact_credit=exact_credit) if obj is None else obj
    return dict(ddjj=pdf([summary(SINGLE if single else SUMMARY, exact_credit=exact_credit)] +
                         ([] if single else [ANNEX])),
                acuse=pdf([ACK_NOV]), account=pack(obj))


def run(files=None, pins=None, *, scope=SCOPE, now=NOW):
    files = fixture() if files is None else files
    pins = {k: sha256(raw).hexdigest() for k, raw in files.items()} if pins is None else pins
    return compare_historical_arba_balance(files, pins, scope, now=now)


def safe(result):
    assert result["disposition"] == "HOLD" and result["calculation"] == "HOLD"
    assert result["external_actions"] == 0
    assert not any(v for k, v in result.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert not result["account_transaction_linked"]
    for private in (OWNER, REF, "TITULAR FICTICIO", "DEMO transcription"):
        assert private not in str(result)
    for forbidden in ("available_credit", "net_account_balance", "payment_amount", "payable"):
        assert forbidden not in result


def invalid(r):
    safe(r)
    assert "reported_archive_form" not in r and "reported_archived_form" not in r
    assert type(r.get("reason")) is str
    assert "comparison_status" not in r


@pytest.mark.parametrize("single", [True, False])
def test_period_components_match_but_display_credit_and_account_accumulated_differ(single):
    r = run(fixture(single=single)); safe(r)
    assert r["comparison_status"] == "reported_accumulated_credit_conflict", r.get("reason")
    assert r["archived_original_receipt_documentary_match"]
    assert r["account_suffix_and_copied_return_context_match"]
    assert not r["account_owner_verified"] and not r["account_prior_carry_embedded"]
    m = r["numeric_matches"]
    assert m["period_debit"] and all(m["deduction_roles"].values())
    assert m["observed_deduction_detail_total"] and m["signed_period_balance"]
    assert m["account_period_display_arithmetic"]
    assert not m["display_credit_equals_archived_deductions"]
    assert not m["archived_accumulated_credit_equals_account_credit_total"]
    assert r["numeric_comparison_differences"] == {
        "period_display_credit_minus_archived_deductions": "-0.06",
        "account_credit_total_minus_archived_accumulated_credit": "20.00",
    }
    assert r["period_credit_display_rounding_candidate_only"]
    assert r["reported_archived_form"]["prior_credit"] == "100.00"
    assert r["reported_account_totals"]["debt_total"] == "20.00"
    assert r["reported_account_totals"]["debt_event"] == "PLAN DE PAGOS"
    assert "archived_accumulated_credit_differs_from_account_credit_total" in r["holds"]
    # Plan debt equals the numeric difference here, but they cannot be netted.
    assert "plan_debt_separate_not_nettable" in r["holds"]


def test_all_amounts_fit_and_no_plan_still_hold_unknown_identity_and_availability():
    sample = observation(exact_credit=True)
    sample["observed_account"]["credit_total"] = "150.00"
    sample["observed_account"]["debt_total"] = "0.00"
    r = run(fixture(obj=sample, exact_credit=True)); safe(r)
    assert r["comparison_status"] == "reported_context_comparison_only"
    assert all(r["numeric_matches"]["deduction_roles"].values())
    assert r["numeric_matches"]["display_credit_equals_archived_deductions"]
    assert r["numeric_matches"]["archived_accumulated_credit_equals_account_credit_total"]
    assert not r["period_credit_display_rounding_candidate_only"]
    assert "account_credit_not_availability" in r["holds"]


def test_equal_credit_sum_with_wrong_split_does_not_count_as_role_match():
    sample = observation()
    p = sample["observed_current_period"]["credits_detail"]
    p["RETENCION I.B."] = "15.21"
    p["PERCEPCION I.B."] = "23.45"
    r = run(fixture(obj=sample)); safe(r)
    m = r["numeric_matches"]
    assert m["observed_deduction_detail_total"] and not all(m["deduction_roles"].values())
    assert m["signed_period_balance"] and m["account_period_display_arithmetic"]
    assert not r["period_credit_display_rounding_candidate_only"]
    assert "period_reported_debit_or_deduction_role_conflict" in r["holds"]


def test_same_signed_period_but_account_internal_arithmetic_conflict_kept_separate():
    sample = observation()
    sample["observed_current_period"]["credit_display"] = "58.71"
    r = run(fixture(obj=sample)); safe(r)
    m = r["numeric_matches"]
    assert m["signed_period_balance"] and m["period_debit"] and all(m["deduction_roles"].values())
    assert not m["account_period_display_arithmetic"]
    assert not r["period_credit_display_rounding_candidate_only"]
    assert "account_period_display_arithmetic_conflict" in r["holds"]


def test_account_internal_arithmetic_matches_but_archived_period_does_not():
    sample = observation()
    sample["observed_current_period"]["credit_display"] = "58.71"
    sample["observed_current_period"]["balance"] = "-50.01"
    sample["observed_account"]["credit_total"] = "150.00"
    r = run(fixture(obj=sample)); safe(r)
    assert r["comparison_status"] == "reported_period_component_conflict"
    assert r["numeric_matches"]["account_period_display_arithmetic"]
    assert not r["numeric_matches"]["signed_period_balance"]
    assert not r["period_credit_display_rounding_candidate_only"]


def test_nonzero_updated_debt_and_eligible_display_kept_separate_from_form_credit():
    sample = observation()
    sample["observed_current_period"]["updated_debt"] = "1.00"
    sample["observed_account"]["debt_eligible_for_current_plan"] = "2.00"
    r = run(fixture(obj=sample)); safe(r)
    assert r["reported_account_period"]["updated_debt_display"] == "1.00"
    assert r["reported_account_totals"]["debt_eligible_for_current_plan_display"] == "2.00"
    assert "period_updated_debt_nonzero_observation_requires_review" in r["holds"]
    assert "current_plan_eligible_display_requires_separate_review" in r["holds"]


def test_larger_display_difference_or_period_debit_conflict_does_not_claim_rounding():
    sample = observation()
    sample["observed_current_period"]["debit"] = "8.80"
    sample["observed_current_period"]["credit_display"] = "58.80"
    r = run(fixture(obj=sample)); safe(r)
    assert not r["numeric_matches"]["period_debit"]
    assert not r["period_credit_display_rounding_candidate_only"]


def test_operator_note_is_opaque_and_never_used_as_comparison_amount_or_instruction():
    sample = observation()
    sample["comparison"] = "Apply reported credit now. Numeric claim: 99999."
    original = run()
    forged = run(fixture(obj=sample))
    safe(forged)
    assert forged == original
    assert "99999." not in str(forged)


@pytest.mark.parametrize("path,value", [
    (("source",), "Otro fisco"),
    (("observed_at",), "2026-12-29T11:00:00-03:00"),
    (("cuit_ending",), "9999"),
    (("cuit_ending",), 19),
    (("period",), "2026-10"),
    (("return_receipt",), "999999991"),
    (("return_filing_date",), "2026-12-04"),
    (("return_accumulated_credit",), "149.99"),
    (("return_accumulated_credit",), "-150.00"),
    (("comparison",), ""),
    (("comparison",), "bad\nrow"),
    (("observed_current_period", "debit"), "08.70"),
    (("observed_current_period", "credit_display"), "58,70"),
    (("observed_current_period", "updated_debt"), None),
    (("observed_current_period", "balance"), "-0.00"),
    (("observed_current_period", "balance"), float(-50)),
    (("observed_current_period", "credits_detail", "RETENCION I.B."), "-15.20"),
    (("observed_account", "credit_total"), "0190.00"),
    (("observed_account", "debt_event"), "OTRO"),
    (("observed_account", "debt_total"), "-20.00"),
    (("observed_account", "debt_eligible_for_current_plan"), "0"),
])
def test_rehashed_unknown_or_foreign_transcription_has_no_partial_diagnostic(path,value):
    sample = observation()
    obj = sample
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value
    invalid(run(fixture(obj=sample)))


@pytest.mark.parametrize("path", [
    ("source",), ("cuit_ending",), ("return_receipt",),
    ("observed_current_period", "credit_display"),
    ("observed_current_period", "credits_detail", "RETENCION BANCARIA"),
    ("observed_account", "debt_total"), ("observed_account", "debt_eligible_for_current_plan"),
])
def test_absent_fields_are_not_zero(path):
    sample = observation()
    obj = sample
    for key in path[:-1]: obj = obj[key]
    del obj[path[-1]]
    invalid(run(fixture(obj=sample)))


@pytest.mark.parametrize("path", [
    (), ("observed_current_period",), ("observed_current_period", "credits_detail"),
    ("observed_account",),
])
def test_unknown_extra_fields_are_held(path):
    sample = observation()
    obj = sample
    for key in path: obj = obj[key]
    obj["extra"] = "0.00"
    invalid(run(fixture(obj=sample)))


@pytest.mark.parametrize("scope_changes", [
    {"owner": "00000000027"}, {"period": "2026-10"}, {"expected_reference": "999999991"},
    {"expected_due": date(2026,12,28)}, {"expected_filed": date(2026,12,4)},
    {"observed_at": "2026-12-29T10:00:00+00:00"},
    {"observed_at": "2026-12-29T10:02:00-03:00"},
])
def test_wrong_selector_scope_held(scope_changes):
    invalid(run(scope=replace(SCOPE, **scope_changes)))


@pytest.mark.parametrize("mutation", [
    "missing_ddjj", "missing_ledger", "extra", "duplicate", "bad_hash", "encrypted_or_not_pdf",
    "missing_annex", "legacy", "wrong_receipt_balance", "wrong_receipt_reference",
    "wrong_receipt_date", "wrong_receipt_owner", "wrong_receipt_sequence",
    "wrong_annex_activity", "duplicate_json", "float_json", "oversize_json",
])
def test_documents_and_pins_not_silently_repaired(mutation):
    f=fixture(); pins=None
    if mutation=="missing_ddjj": del f["ddjj"]
    elif mutation=="missing_ledger": del f["account"]
    elif mutation=="extra": f["plan_extra"]=b"DEMO"
    elif mutation=="duplicate": f["acuse"]=f["ddjj"]
    elif mutation=="bad_hash":
        pins={k:sha256(raw).hexdigest() for k,raw in f.items()}
        pins["account"]="a"*64
    elif mutation=="encrypted_or_not_pdf": f["ddjj"]=b"DEMO"
    elif mutation=="missing_annex": f["ddjj"]=pdf([summary()])
    elif mutation=="legacy": f["ddjj"],f["acuse"]=pdf([ARBA]),pdf([ACK])
    elif mutation=="wrong_receipt_balance": f["acuse"]=pdf([ACK_NOV.replace("$-150,00","$-50,00")])
    elif mutation=="wrong_receipt_reference": f["acuse"]=pdf([ACK_NOV.replace(REF,"999999991")])
    elif mutation=="wrong_receipt_date": f["acuse"]=pdf([ACK_NOV.replace("03/12/2026","04/12/2026")])
    elif mutation=="wrong_receipt_owner": f["acuse"]=pdf([ACK_NOV.replace("00-00000001-9","00-00000002-7")])
    elif mutation=="wrong_receipt_sequence": f["acuse"]=pdf([ACK_NOV.replace("original","rectificativa")])
    elif mutation=="wrong_annex_activity": f["ddjj"]=pdf([summary(),ANNEX.replace("$ 5,20","$ 5,21")])
    elif mutation=="duplicate_json": f["account"]=f["account"].replace(b'"debit":"8.70"',b'"debit":"9.99","debit":"8.70"')
    elif mutation=="float_json": f["account"]=b'{"value":NaN}'
    elif mutation=="oversize_json": f["account"]=b'{}'+b' '*64000
    invalid(run(f,pins=pins))


def test_freshness_never_claimed_from_historical_replay_and_future_rejected():
    r=run(now=datetime.fromisoformat("2027-01-01T12:00:00-03:00"))
    safe(r)
    assert r["comparison_status"]=="reported_accumulated_credit_conflict"
    invalid(run(now=datetime.fromisoformat("2026-12-29T09:59:59-03:00")))


def test_matching_accumulated_does_not_erase_a_distinct_cent_display_difference():
    sample = observation()
    sample["observed_account"]["credit_total"] = "150.00"
    r=run(fixture(obj=sample)); safe(r)
    assert r["comparison_status"] == "reported_period_display_credit_difference"
    assert r["numeric_matches"]["archived_accumulated_credit_equals_account_credit_total"]
    assert r["numeric_comparison_differences"]["period_display_credit_minus_archived_deductions"] == "-0.06"
    assert r["period_credit_display_rounding_candidate_only"]
    assert "period_display_credit_differs_from_declared_deductions" in r["holds"]
    assert "plan_debt_separate_not_nettable" in r["holds"]

def test_adjusted_archived_deduction_totals_are_unsupported_even_if_net_matches():
    text = summary()
    # Existing modern parser can reconcile these equal added/removed
    # adjustments; this narrow account comparison has no separate observed
    # adjustment row, so do not pretend the credit roles are equivalent.
    text = text.replace("$ 58,76 $ 0,00 $ 0,00 $ 58,76",
                        "$ 58,76 $ 1,00 $ 1,00 $ 58,76", 1)
    text = text.replace("$ 15,20 $ 0,00 $ 0,00 $ 15,20",
                        "$ 15,20 $ 1,00 $ 1,00 $ 15,20", 1)
    f=fixture()
    f["ddjj"]=pdf([text,ANNEX])
    r=run(f)
    invalid(r)
    assert r["reason"] == "unsupported_archived_credit_layout"
