"""RG 1/2021 Art.10 80/20 multi-office arithmetic with synthetic evidence."""
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import pytest

from am_hub_fiscal_iibb_preflight_fixture import ART10_MULTI_COVERAGE, pin
from test_fiscal_cm_art10_preparation import fixture,repin,run,safe,ACT,PERIOD,OWNER,DAY


def proof(label):return sha256(("DEMO multi-office "+label).encode()).hexdigest()


def multi_fixture(*,first=True,first_activity=False,with_balance=False):
    m,e=fixture();m["coverage"]=ART10_MULTI_COVERAGE
    base=e["bases"]["by_activity"][ACT]
    base.update(income_before_exclusions="1000.00",documented_exclusions="0.00",taxable_base="1000.00")
    base["records"]=base["records"][:1]
    # Explicitly and independently supplied fictional current assignment.
    # No actual office or activity location is derived from registry data.
    a,b=("900.00","100.00") if first else ("920.00","80.00")
    assignment=e["assignment"]["assignment"]
    assignment.update(mode="art10_multi_office_80_20_reviewed_fixture",records=[
        dict(activity=ACT,reference="401",date="2026-12-10",jurisdiction_bases={"901":a,"902":b})])
    office_review=dict(year="2026",first_activity_year=first_activity,first_multi_office_year=first and not first_activity,
        situation_review_sha256=proof("situation"),office_jurisdictions={
            j:dict(period=PERIOD,qualification="qualifying_physical_office_reviewed_fixture",evidence_sha256=proof("office "+j))
            for j in ("901","902")},expense_review=None)
    if not first:
        office_review["expense_review"]=dict(
            basis="last_balance_closed_in_previous_calendar_year_reviewed_fixture" if with_balance else "no_balance_previous_calendar_year_reviewed_fixture",
            previous_calendar_year="2025",balance_closed_on="2025-08-31" if with_balance else None,
            period_from=None if with_balance else "2025-01-01",period_through=None if with_balance else "2025-12-31",
            coverage="all_computable_and_noncomputable_office_costs_actually_borne_reviewed_fixture",
            review_sha256=proof("expense inventory"),by_jurisdiction={
                "901":dict(computable="30.00",noncomputable="30.00",evidence_sha256=proof("expenses 901")),
                "902":dict(computable="30.00",noncomputable="10.00",evidence_sha256=proof("expenses 902"))})
    scope=dict(cuit=OWNER,period=PERIOD,route="CM_ART10",observed_on=DAY.isoformat())
    e["offices"]=dict(scope,source="DEMO_ART10_CURRENT_OFFICE_REVIEW",office_review=office_review)
    e["service_locations"]=dict(scope,source="DEMO_ART10_CURRENT_SERVICE_LOCATION_REVIEW",
        locations=dict(basis="one_actual_activity_jurisdiction_per_document_independently_reviewed_fixture",
                       by_document={f"{ACT}:401":dict(date="2026-12-10",jurisdiction="901",evidence_sha256=proof("activity 401"))}))
    e["deductions"]["rows"]=[]
    for row in e["carry"]["by_jurisdiction"].values():row.update(prior_favor="0.00",used="0.00")
    # Second independent fictional check, not derived from the estimator.
    c=e["control"]["controls"];c.update(bank_source_totals={},deduction_records=0)
    tax="3.00" if first else "2.40"
    for j,row in c["by_jurisdiction"].items():
        for k in row:row[k]="0.00"
    c["by_jurisdiction"]["901"].update(base=a)
    c["by_jurisdiction"]["902"].update(base=b,determinado=tax,saldo_pagar=tax)
    c["assignment_by_document"]={f"{ACT}:401":{"901":a,"902":b}}
    c["by_activity_jurisdiction"]={"901":{ACT:dict(base=a,determinado="0.00")},
                                    "902":{ACT:dict(base=b,determinado=tax)}}
    repin(m,e);return m,e


@pytest.mark.parametrize("first,first_activity,with_balance",[(True,False,False),(True,True,False),
    (False,False,False),(False,False,True)])
def test_multi_office_exact_80_20_synthetic_examples(first,first_activity,with_balance):
    f=multi_fixture(first=first,first_activity=first_activity,with_balance=with_balance)
    before=deepcopy(f);r=run(f);safe(r)
    assert r["disposition"]=="synthetic_art10_proposal_for_review_only",r
    assert r["proposal"]["901"]["allocated"][ACT]==Decimal("900.00" if first else "920.00")
    assert r["proposal"]["902"]["allocated"][ACT]==Decimal("100.00" if first else "80.00")
    assert r["proposal"]["901"]["determinado"]==0
    assert r["total_pagar"]==Decimal("3.00" if first else "2.40")
    assert r["allocation_review"]=="synthetic_multi_office_80_20_arithmetic_only"
    assert r["office_split_basis"]==("reviewed_first_year_equal" if first else "reviewed_prior_year_office_expenses")
    assert f==before


@pytest.mark.parametrize("role",["offices","service_locations"])
def test_missing_multi_office_evidence_not_inferred_from_padron(role):
    f=multi_fixture();del f[1][role]
    r=run(f);safe(r)
    assert r["stage"]=="evidence" and r["missing_roles"]==[role] and "proposal" not in r


@pytest.mark.parametrize("mutation,stage",[
    ("missing_office","offices"),("foreign_office","offices"),("unqualified","offices"),("prior_office","offices"),
    ("unknown_year","offices"),("unknown_first_year","offices"),("missing_situation_proof","offices"),
    ("wrong_expense_year","offices"),("missing_noncomputable","offices"),("zero_expenses","offices"),
    ("wrong_balance_date","offices"),("wrong_no_balance_period","offices"),("missing_expenses","offices"),
    ("incomplete_expenses","offices"),("first_year_expenses","offices"),("proof_reuse","offices"),
    ("location_missing","service_locations"),("location_old_date","service_locations"),("location_unknown","service_locations"),
    ("location_reuse","service_locations"),("wrong_distribution","assignment"),("activity_in_office_omitted","assignment"),
    ("fractional_cent","service_locations"),("nontrivial_exclusions","bases"),("art2_assignment","assignment"),("independent_control_wrong","control"),
])
def test_invalid_multi_office_reviews_fail_closed(mutation,stage):
    first=mutation in ("first_year_expenses","fractional_cent")
    f=multi_fixture(first=first,with_balance=mutation=="wrong_balance_date");m,e=f
    offices=e["offices"]["office_review"];expense=offices["expense_review"]
    loc=e["service_locations"]["locations"]["by_document"];a=e["assignment"]["assignment"]
    if mutation=="missing_office":del offices["office_jurisdictions"]["902"]
    elif mutation=="foreign_office":offices["office_jurisdictions"]["903"]=offices["office_jurisdictions"].pop("902")
    elif mutation=="unqualified":offices["office_jurisdictions"]["901"]["qualification"]="padron_address_only"
    elif mutation=="prior_office":offices["office_jurisdictions"]["901"]["period"]="2026-11"
    elif mutation=="unknown_year":offices["year"]="2025"
    elif mutation=="unknown_first_year":offices["first_multi_office_year"]=None
    elif mutation=="missing_situation_proof":offices["situation_review_sha256"]=""
    elif mutation=="wrong_expense_year":expense["previous_calendar_year"]="2026"
    elif mutation=="missing_noncomputable":del expense["by_jurisdiction"]["901"]["noncomputable"]
    elif mutation=="zero_expenses":
        for row in expense["by_jurisdiction"].values():row.update(computable="0.00",noncomputable="0.00")
    elif mutation=="wrong_balance_date":expense["balance_closed_on"]="2026-08-31"
    elif mutation=="wrong_no_balance_period":expense["period_from"]="2025-02-01"
    elif mutation=="missing_expenses":offices["expense_review"]=None
    elif mutation=="incomplete_expenses":del expense["by_jurisdiction"]["902"]
    elif mutation=="first_year_expenses":offices["expense_review"]=multi_fixture(first=False)[1]["offices"]["office_review"]["expense_review"]
    elif mutation=="proof_reuse":expense["review_sha256"]=offices["situation_review_sha256"]
    elif mutation=="location_missing":loc.clear()
    elif mutation=="location_old_date":loc[f"{ACT}:401"]["date"]="2026-11-10"
    elif mutation=="location_unknown":loc[f"{ACT}:401"]["jurisdiction"]="903"
    elif mutation=="location_reuse":loc[f"{ACT}:401"]["evidence_sha256"]=offices["situation_review_sha256"]
    elif mutation=="wrong_distribution":a["records"][0]["jurisdiction_bases"]={"901":"900.00","902":"100.00"}
    elif mutation=="activity_in_office_omitted":a["records"][0]["jurisdiction_bases"]={"901":"800.00","902":"200.00"}
    elif mutation=="fractional_cent":
        base=e["bases"]["by_activity"][ACT]
        for row in (base,base["records"][0]):row.update(income_before_exclusions="1000.01",taxable_base="1000.01")
    elif mutation=="nontrivial_exclusions":
        base=e["bases"]["by_activity"][ACT]
        for row in (base,base["records"][0]):row.update(documented_exclusions="10.00",taxable_base="990.00")
    elif mutation=="art2_assignment":a["mode"]="explicit_art10_assignment_reviewed_no_unified_coefficient"
    elif mutation=="independent_control_wrong":e["control"]["controls"]["assignment_by_document"][f"{ACT}:401"]={"901":"900.00","902":"100.00"}
    repin(m,e);r=run(f);safe(r)
    assert r["stage"]==stage and "proposal" not in r and "total_pagar" not in r,r
