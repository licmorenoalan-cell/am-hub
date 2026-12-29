"""Current CM Art.10 preparation, strictly fictional reviewed inputs."""
from copy import deepcopy
from datetime import date
from decimal import Decimal
import pytest

from am_hub_fiscal_iibb_preflight_fixture import (
    ART10_COVERAGE, ART10_ROLES, ART10_ASSIGNMENT_SOURCE, ART10_BASE_SOURCE, ART10_RATE_SOURCE,
    estimate_fixture, prepare_art10_fixture, pin,
)

OWNER="00000000019";AGENT="00000000027";BANK="00000000035"
DAY=date(2027,1,4);PERIOD="2026-12";ACT="000101"


def fixture():
    scope=dict(cuit=OWNER,period=PERIOD,route="CM_ART10",observed_on=DAY.isoformat())
    def source(name,key,value):return dict(scope,source=name,**{key:value})
    registration=dict(status="already_enrolled_no_changes",sequence="original",jurisdictions=["901","902"],
        activities=[ACT],treatment="art10_explicit_period_assignment_no_minimum_effect_reviewed")
    bases={ACT:dict(basis="art10_accrued_documented_exclusions_reviewed",income_before_exclusions="1500.00",
        documented_exclusions="50.00",taxable_base="1450.00",records=[
            dict(reference="401",date="2026-12-10",income_before_exclusions="1000.00",documented_exclusions="0.00",taxable_base="1000.00"),
            dict(reference="402",date="2026-12-15",income_before_exclusions="500.00",documented_exclusions="50.00",taxable_base="450.00")])}
    assignment=dict(mode="explicit_art10_assignment_reviewed_no_unified_coefficient",records=[
        dict(activity=ACT,reference="401",date="2026-12-10",jurisdiction_bases={"901":"800.00","902":"200.00"}),
        dict(activity=ACT,reference="402",date="2026-12-15",jurisdiction_bases={"901":"100.00","902":"350.00"})])
    def rate(treatment,percent):return dict(period=PERIOD,treatment=treatment,percent=percent,
        basis="independent_period_activity_jurisdiction_treatment_fixture")
    rates={"901":{ACT:rate("explicit_taxable_zero_rate_reviewed","0.0000")},
           "902":{ACT:rate("gravada","3.0000")}}
    def deduction(kind,j,agent,reference,amount):
        return dict(kind=kind,source="DEMO_SIRCREB_ALLOCATED" if kind=="B" else "DEMO_SIFERE_"+kind,
                    jurisdiction=j,date="2026-12-12",agent=agent,reference=reference,amount=amount)
    deductions=[deduction("R","901",AGENT,"91","2.00"),deduction("P","902",AGENT,"92","3.00"),
        deduction("B","901",BANK,"93","1.00"),deduction("B","902",BANK,"93","2.00")]
    def carry(j,favor,used):return dict(jurisdiction=j,previous_period="2026-11",prior_favor=favor,used=used,
        other_debits="0.00",other_credits="0.00",minimum_tax="0.00",prior_payment="0.00")
    # Independently stipulated synthetic control, not generated from assignment.
    control=dict(by_jurisdiction={
        "901":dict(base="900.00",determinado="0.00",retenciones="2.00",percepciones="0.00",
                   bancarias="1.00",saldo_anterior="4.00",saldo_pagar="0.00",saldo_favor="7.00"),
        "902":dict(base="550.00",determinado="16.50",retenciones="0.00",percepciones="3.00",
                   bancarias="2.00",saldo_anterior="0.00",saldo_pagar="11.50",saldo_favor="0.00")},
        bank_source_totals={f"{BANK}:93":"3.00"},deduction_records=4,
        assignment_by_document={f"{ACT}:401":{"901":"800.00","902":"200.00"},
                                f"{ACT}:402":{"901":"100.00","902":"350.00"}},
        by_activity_jurisdiction={"901":{ACT:dict(base="900.00",determinado="0.00")},
                                  "902":{ACT:dict(base="550.00",determinado="16.50")}})
    evidence=dict(registration=source("DEMO_PADRON_ART10_CURRENT_TREATMENT_REVIEW","registration",registration),
        bases=source(ART10_BASE_SOURCE,"by_activity",bases),assignment=source(ART10_ASSIGNMENT_SOURCE,"assignment",assignment),
        rates=source(ART10_RATE_SOURCE,"by_jurisdiction",rates),
        deductions=source("DEMO_INDEPENDENT_DEDUCTION_DETAIL_REVIEW","rows",deductions),
        carry=source("DEMO_PRIOR_DDJJ_AND_CURRENT_USES_REVIEW","by_jurisdiction",
                     {"901":carry("901","5.00","1.00"),"902":carry("902","0.00","0.00")}),
        control=source("DEMO_INDEPENDENT_PERIOD_TOTALS_REVIEW","controls",control))
    manifest=dict(mode="SOLO_FIXTURES",profile="DEMO-FICHA",cuit=OWNER,period=PERIOD,route="CM_ART10",coverage=ART10_COVERAGE)
    repin(manifest,evidence);return manifest,evidence


def repin(manifest,evidence):manifest["hashes"]={k:pin(v) for k,v in evidence.items()}


def run(f,day=DAY):return prepare_art10_fixture(*f,observed_on=day)


def safe(r):
    assert r["calculation"]=="HOLD" and r["external_actions"]==0 and not r["writer_enabled"]
    assert not any(v for k,v in r.items() if k.endswith(("_allowed","_verified")))
    assert not any(v in str(r) for v in (OWNER,AGENT,BANK,"DEMO-FICHA"))


def test_current_art10_direct_assignment_zero_rate_mixed_saldos_never_netted():
    f=fixture();before=deepcopy(f);r=run(f);safe(r)
    assert r["disposition"]=="synthetic_art10_proposal_for_review_only",r
    assert r["proposal"]["901"]["allocated"]=={ACT:Decimal("900.00")}
    assert r["proposal"]["901"]["determinado"]==0 and r["proposal"]["901"]["saldo_favor"]==Decimal("7.00")
    assert r["proposal"]["901"]["activity_review"][ACT]==dict(article="10",base=Decimal("900.00"),
        reviewed_treatment="explicit_taxable_zero_rate_reviewed",reviewed_rate=Decimal("0.0000"),determinado=Decimal("0.00"))
    assert r["proposal"]["902"]["saldo_pagar"]==Decimal("11.50")
    assert r["total_pagar"]==Decimal("11.50") and r["total_favor"]==Decimal("7.00")
    assert f==before and run(f)==r
    assert estimate_fixture(*f,observed_on=DAY)["by_jurisdiction"]==r["proposal"]


@pytest.mark.parametrize("role",sorted(ART10_ROLES))
def test_missing_role_never_infers_zero_or_proposal(role):
    f=fixture();del f[1][role];r=run(f);safe(r)
    assert r["stage"]=="evidence" and r["missing_roles"]==[role] and "proposal" not in r


@pytest.mark.parametrize("mutation,stage",[
    ("history_rate","rates"),("historical_assignment","assignment"),("art2_coeff","evidence"),
    ("ambiguous_zero","rates"),("exempt","rates"),("missing_rate","rates"),
    ("wrong_activity","bases"),("duplicate_invoice","bases"),("old_date","bases"),("excluded","bases"),
    ("wrong_invoice","assignment"),("other_jurisdiction","assignment"),("missing_zero_jurisdiction","assignment"),
    ("wrong_allocation","assignment"),("same_aggregate_swapped_docs","control"),("control_activity","control"),
    ("retention_duplicate","deductions"),("bank_total","control"),("carry_old","carry"),("minimum","carry"),
    ("prior_usage","carry"),("wrong_owner","registration"),("stale","registration"),("wrong_period","rates"),
    ("other_treatment","registration"),("changed_pin","evidence"),("open_period","scope"),("real_owner","scope"),
])
def test_current_art10_fail_closed_no_inference(mutation,stage):
    f=fixture();m,e=f;records=e["bases"]["by_activity"][ACT]["records"]
    a=e["assignment"]["assignment"];rates=e["rates"]["by_jurisdiction"];c=e["control"]["controls"]
    if mutation=="history_rate":rates["901"][ACT]["period"]="2026-11"
    elif mutation=="historical_assignment":e["assignment"]["period"]="2026-11"
    elif mutation=="art2_coeff":e["coefficients"]=e.pop("assignment")
    elif mutation=="ambiguous_zero":rates["901"][ACT]["treatment"]="gravada"
    elif mutation=="exempt":rates["901"][ACT]["treatment"]="exenta"
    elif mutation=="missing_rate":del rates["902"][ACT]
    elif mutation=="wrong_activity":e["bases"]["by_activity"]["000102"]=e["bases"]["by_activity"].pop(ACT)
    elif mutation=="duplicate_invoice":records[1]["reference"]="0401"
    elif mutation=="old_date":records[0]["date"]="2026-11-10"
    elif mutation=="excluded":records[1]["documented_exclusions"]="49.99"
    elif mutation=="wrong_invoice":a["records"][0]["reference"]="999"
    elif mutation=="other_jurisdiction":a["records"][0]["jurisdiction_bases"]["903"]="0.00"
    elif mutation=="missing_zero_jurisdiction":del a["records"][0]["jurisdiction_bases"]["902"]
    elif mutation=="wrong_allocation":a["records"][0]["jurisdiction_bases"]["902"]="199.99"
    elif mutation=="same_aggregate_swapped_docs":
        a["records"][0]["jurisdiction_bases"]={"901":"799.00","902":"201.00"}
        a["records"][1]["jurisdiction_bases"]={"901":"101.00","902":"349.00"}
    elif mutation=="control_activity":c["by_activity_jurisdiction"]["902"][ACT]["determinado"]="16.49"
    elif mutation=="retention_duplicate":e["deductions"]["rows"].append(deepcopy(e["deductions"]["rows"][0]))
    elif mutation=="bank_total":c["bank_source_totals"][f"{BANK}:93"]="2.99"
    elif mutation=="carry_old":e["carry"]["by_jurisdiction"]["902"]["previous_period"]="2026-10"
    elif mutation=="minimum":e["carry"]["by_jurisdiction"]["902"]["minimum_tax"]="1.00"
    elif mutation=="prior_usage":e["carry"]["by_jurisdiction"]["901"]["used"]="5.01"
    elif mutation=="wrong_owner":e["registration"]["cuit"]=AGENT
    elif mutation=="stale":e["registration"]["observed_on"]="2027-01-03"
    elif mutation=="wrong_period":e["rates"]["period"]="2026-11"
    elif mutation=="other_treatment":e["registration"]["registration"]["treatment"]="ordinary_art2"
    elif mutation=="changed_pin":e["rates"]["by_jurisdiction"]["902"][ACT]["percent"]="3.0100"
    elif mutation=="real_owner":m["cuit"]="NOT-A-FIXTURE"
    if mutation!="changed_pin":repin(m,e)
    r=run(f,date(2026,12,28) if mutation=="open_period" else DAY);safe(r)
    assert r["stage"]==stage and "proposal" not in r and "total_pagar" not in r,r


def test_explicit_empty_current_documents_do_not_erase_prior_independent_carry():
    f=fixture();m,e=f
    basis=e["bases"]["by_activity"][ACT]
    basis.update(records=[],income_before_exclusions="0.00",documented_exclusions="0.00",taxable_base="0.00")
    e["assignment"]["assignment"]["records"]=[]
    e["deductions"]["rows"]=[]
    c=e["control"]["controls"];c.update(bank_source_totals={},deduction_records=0,assignment_by_document={})
    for j,row in c["by_jurisdiction"].items():
        for k in row:row[k]="0.00"
        c["by_activity_jurisdiction"][j][ACT]=dict(base="0.00",determinado="0.00")
    c["by_jurisdiction"]["901"].update(saldo_anterior="4.00",saldo_favor="4.00")
    repin(m,e);r=run(f);safe(r)
    assert r["disposition"]=="synthetic_art10_proposal_for_review_only"
    assert r["total_favor"]==Decimal("4.00") and r["total_pagar"]==0
    del e["assignment"]["assignment"]["records"];repin(m,e)
    r=run(f);safe(r)
    assert r["stage"]=="assignment" and "proposal" not in r


def test_missing_independent_assignment_control_even_with_complete_sources_holds():
    f=fixture();del f[1]["control"]["controls"]["assignment_by_document"];repin(*f)
    r=run(f);safe(r);assert r["stage"]=="control" and "proposal" not in r
