from datetime import date
from copy import deepcopy
from hashlib import sha256

import pytest

from am_hub_fiscal_cm_effective_coefficient import review_effective_coefficient

OWNER="00000000019"
OTHER="00000000027"


def pin(s):return sha256(s.encode()).hexdigest()


def accept(i,sequence=0):
    return dict(state="accepted_latest",reference=str(999990000+i),sequence=sequence,
                latest_sequence=sequence,evidence_pin=pin(f"accept-{i}"))


def fixture(month=1,available=True,year=2027,as_of=None):
    if as_of is None:
        as_of=date(year+(month==12),month%12+1,20)
    co=dict(owner=OWNER,scope_pin=pin("scope"))
    scope=dict(**co,target_period=f"{year}-{month:02d}",regime="ART2_ORDINARY",
               jurisdictions=["901","921"],activities=["123456","234567"],
               topology="unchanged_verified",reviewed_on=as_of.isoformat())
    prior=dict(**co,role="prior_accepted_cm05",exercise=str(year-2),effective_year=str(year-1),
               coefficients=[dict(jurisdiction="901",coefficient="0.6000"),dict(jurisdiction="921",coefficient="0.4000")],
               evidence_pin=pin("prior"),determined_on=f"{year-1}-01-31",acceptance=accept(1,2))
    new=dict(**co,role="new_determined_basis",exercise=str(year-1),effective_year=str(year),
             coefficients=[dict(jurisdiction="901",coefficient="0.4500"),dict(jurisdiction="921",coefficient="0.5500")],
             evidence_pin=pin("new"),determined_on=f"{year}-02-05" if available else f"{year}-04-15",acceptance=None)
    first=dict(**co,period=f"{year}-01",availability="available" if available else "unavailable",
               event_on=f"{year}-02-15",evidence_pin=pin("first"),acceptance=accept(2),
               coefficient_role="new_determined_basis" if available else "prior_accepted_cm05",
               basis_pin=pin("new" if available else "prior"))
    april=dict(**co,period=f"{year}-04",reviewed_on=f"{year}-05-20",evidence_pin=pin("april"),
               rows=[dict(jurisdiction=j,activity=a,signed_adjustment=v,evidence_pin=pin(f"{j}-{a}"))
                     for j,a,v in [("901","123456","-21.20"),("921","123456","21.20"),
                                   ("901","234567","0.00"),("921","234567","0.00")]],
               acceptance=accept(5),prior_basis_pin=pin("prior"),new_basis_pin=pin("new"),
               quarter=[dict(**co,period=f"{year}-{i:02d}",coefficient_role="prior_accepted_cm05",basis_pin=pin("prior"),acceptance=accept(i+1))
                        for i in range(1,4)])
    if not available and month<3:new=None
    if available or month<=3:april=None
    return dict(scope=scope,prior=prior,new=new,first=first,as_of=as_of,april_adjustments=april)


def run(f):
    before=deepcopy(f)
    r=review_effective_coefficient(**f)
    assert f==before
    assert all(r[k] is False for k in ("effective_coefficient_verified","storage_allowed",
        "calculation_allowed","presentacion_allowed","import_allowed","vep_allowed","draft_allowed","payment_allowed"))
    assert r["calculation"]=="HOLD" and r["external_actions"]==0
    assert OWNER not in str(r) and "0.6000" not in str(r) and "999990001" not in str(r)
    return r


@pytest.mark.parametrize("month",[1,2,3,4,6,12])
def test_available_first_advance_applies_new_basis_candidate(month):
    r=run(fixture(month))
    assert r["disposition"]=="documentary_candidate_only"
    assert r["candidate_role"]=="new_determined_basis"
    assert r["april_adjustment"]=="not_required_by_rg10_2019_fallback"


@pytest.mark.parametrize("month",[1,2,3])
def test_unavailable_first_advance_prior_only_jan_mar(month):
    f=fixture(month,False,as_of=date(2027,4,20) if month==3 else None)
    r=run(f)
    assert r["candidate_role"]=="prior_accepted_cm05"
    assert r["april_adjustment"]=="required_in_april"


@pytest.mark.parametrize("month",[4,5,12])
def test_april_adjustments_signed_by_jurisdiction_activity(month):
    r=run(fixture(month,False))
    assert r["candidate_role"]=="new_determined_basis"
    assert r["april_adjustment_rows"]==4
    assert not r["first_quarter_rectification_allowed"]
    assert r["april_current_base_must_exclude_adjustments"]


def test_december_filed_january_does_not_change_effective_year():
    f=fixture(12,True,year=2026,as_of=date(2027,1,20))
    assert run(f)["candidate_role"]=="new_determined_basis"
    f["new"]["effective_year"]="2027"
    assert run(f)["disposition"]=="HOLD"


def test_first_advance_prefiling_is_conditional():
    f=fixture()
    f["first"].update(acceptance=None,event_on=f["as_of"].isoformat())
    r=run(f)
    assert r["disposition"]=="conditional_january_review_only"
    assert not r["first_advance_accepted_evidence"]
    f["scope"]["target_period"]="2027-02";f["as_of"]=date(2027,3,20);f["scope"]["reviewed_on"]="2027-03-20"
    assert run(f)["disposition"]=="HOLD"


def test_april_proposal_may_be_reviewed_without_accepted_april():
    f=fixture(4,False)
    f["april_adjustments"]["acceptance"]=None
    assert run(f)["disposition"]=="documentary_candidate_only"
    f["scope"]["target_period"]="2027-05";f["as_of"]=date(2027,6,20);f["scope"]["reviewed_on"]="2027-06-20"
    assert run(f)["disposition"]=="HOLD"


@pytest.mark.parametrize("placement,key,value",[
    ("scope","regime","ART14"),
    ("scope","topology","new_jurisdiction"),
    ("scope","owner",OTHER),
    ("scope","reviewed_on","2027-02-19"),
    ("scope","target_period","2027-02"),
    ("scope","jurisdictions",["901","901"]),
    ("scope","scope_pin","bad"),
    ("prior","exercise","2026"),
    ("prior","role","new_determined_basis"),
    ("new","exercise","2025"),
    ("new","scope_pin",pin("other-scope")),
    ("new","determined_on","2027-02-16"),
    ("new","evidence_pin",pin("prior")),
    ("first","availability","unknown"),
    ("first","event_on","2027-01-31"),
    ("first","period","2026-01"),
    ("first","owner",OTHER),
])
def test_ordinary_scope_and_temporal_proof_hold(placement,key,value):
    f=fixture();f[placement][key]=value
    assert run(f)["disposition"]=="HOLD"


@pytest.mark.parametrize("field,value",[
    ("coefficient","0.6001"),("coefficient",0.6),("coefficient","0.60000"),
    ("coefficient","-0.1000"),("jurisdiction","921"),("jurisdiction","999"),
])
def test_bad_coefficient_rows_hold(field,value):
    f=fixture();f["prior"]["coefficients"][0][field]=value
    assert run(f)["disposition"]=="HOLD"


@pytest.mark.parametrize("key,value",[
    ("latest_sequence",3),("sequence",True),("state","pending"),
    ("reference",""),("evidence_pin","unknown"),
])
def test_prior_accepted_latest_required(key,value):
    f=fixture();f["prior"]["acceptance"][key]=value
    assert run(f)["disposition"]=="HOLD"


def test_new_optional_cm05_acceptance_cannot_be_stale():
    f=fixture();f["new"]["acceptance"]=accept(6,1)
    assert run(f)["disposition"]=="documentary_candidate_only"
    f["new"]["acceptance"]["latest_sequence"]=2
    assert run(f)["disposition"]=="HOLD"


def test_same_coefficients_are_not_evidence_reuse():
    f=fixture();f["new"]["coefficients"]=deepcopy(f["prior"]["coefficients"])
    assert run(f)["disposition"]=="documentary_candidate_only"


def test_unavailable_cannot_have_new_determined_earlier():
    f=fixture(3,False,as_of=date(2027,4,20));f["new"]["determined_on"]="2027-02-01"
    assert run(f)["disposition"]=="HOLD"


def test_missing_adjustments_and_missing_new_basis_hold():
    f=fixture(4,False);f["april_adjustments"]=None
    assert run(f)["disposition"]=="HOLD"
    f=fixture(4,False);f["new"]=None
    assert run(f)["disposition"]=="HOLD"


@pytest.mark.parametrize("mode",["missing","duplicate","unreviewed_amount","bad_sign","wrong_activity","missing_quarter","stale_march","wrong_jan","wrong_role","wrong_period"])
def test_april_evidence_cannot_be_inferred(mode):
    f=fixture(4,False);a=f["april_adjustments"]
    if mode=="missing":a["rows"].pop()
    elif mode=="duplicate":a["rows"][1]=deepcopy(a["rows"][0])
    elif mode=="unreviewed_amount":a["rows"][1]["signed_adjustment"]=None
    elif mode=="bad_sign":a["rows"][1]["signed_adjustment"]="-0.00"
    elif mode=="wrong_activity":a["rows"][1]["activity"]="345678"
    elif mode=="missing_quarter":a["quarter"].pop()
    elif mode=="stale_march":a["quarter"][2]["acceptance"]["latest_sequence"]=1
    elif mode=="wrong_jan":a["quarter"][0]["acceptance"]=accept(9)
    elif mode=="wrong_role":a["quarter"][1]["coefficient_role"]="new_determined_basis"
    elif mode=="wrong_period":a["period"]="2027-03"
    assert run(f)["disposition"]=="HOLD"


def test_accepted_reference_reuse_holds_even_new_pin():
    f=fixture();f["first"]["acceptance"]["reference"]=f["prior"]["acceptance"]["reference"]
    assert run(f)["disposition"]=="HOLD"

def test_april_row_evidence_can_share_schedule_but_not_other_roles():
    f=fixture(4,False);rows=f["april_adjustments"]["rows"]
    for row in rows:row["evidence_pin"]=pin("reviewed-detail-schedule")
    assert run(f)["candidate_role"]=="new_determined_basis"
    rows[0]["evidence_pin"]=f["prior"]["evidence_pin"]
    assert run(f)["disposition"]=="HOLD"

@pytest.mark.parametrize("available",[True,False])
@pytest.mark.parametrize("field",["coefficient_role","basis_pin"])
def test_first_advance_exact_applied_basis_required(available,field):
    f=fixture(1,available)
    f["first"][field]="unknown"
    assert run(f)["disposition"]=="HOLD"


@pytest.mark.parametrize("field",["prior_basis_pin","new_basis_pin"])
def test_april_exact_basis_pair_required(field):
    f=fixture(4,False)
    f["april_adjustments"][field]=pin("different")
    assert run(f)["disposition"]=="HOLD"


def test_each_quarter_advance_must_link_prior_basis():
    f=fixture(4,False)
    f["april_adjustments"]["quarter"][1]["basis_pin"]=pin("new")
    assert run(f)["disposition"]=="HOLD"
