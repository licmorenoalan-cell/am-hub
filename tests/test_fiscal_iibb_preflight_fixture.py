from copy import deepcopy
from datetime import date
from decimal import Decimal

import pytest

from am_hub_fiscal_iibb_preflight_fixture import estimate_fixture, pin, COVERAGE

OWNER="00000000019"; AGENT="00000000027"; BANK="00000000035"; DAY=date(2027,1,4); PERIOD="2026-12"


def fixture(route="CM_ART2"):
    loc=route=="ARBA_LOCAL";js=["902"] if loc else ["901","902"];acts=["000001","000002"]
    scope=dict(cuit=OWNER,period=PERIOD,route=route,observed_on=DAY.isoformat())
    def source(name,key,value):return dict(scope,source=name,**{key:value})
    registration=dict(status="already_enrolled_no_changes",sequence="original",jurisdictions=js,activities=acts,
                      treatment="all_gravada_ordinary_no_minimum_effect_reviewed")
    bases={"000001":dict(income_before_exclusions="1200.00",documented_exclusions="200.00",taxable_base="1000.00",
                         basis="ordinary_accrued_documented_exclusions_reviewed"),
           "000002":dict(income_before_exclusions="600.00",documented_exclusions="100.00",taxable_base="500.00",
                         basis="ordinary_accrued_documented_exclusions_reviewed")}
    def rates(j):return {a:dict(period=PERIOD,treatment="gravada",percent=rate) for a,rate in zip(acts,
            ("3.0000","4.0000") if j=="902" else ("2.0000","5.0000"))}
    coeff=dict(mode="not_applicable_local") if loc else dict(mode="art2_exact_cm05_no_article14",valid_year="2026",annual_exercise="2025",by_jurisdiction={"901":"0.4000","902":"0.6000"})
    def deduction(kind,j,agent,reference,amount):return dict(kind=kind,source="DEMO_SIRCREB_ALLOCATED" if kind=="B" else ("DEMO_ARBA_" if loc else "DEMO_SIFERE_")+kind,
                         jurisdiction=j,date="2026-12-12",agent=agent,reference=reference,amount=amount)
    rows=[deduction("R","902",AGENT,"1","5.00"),deduction("P","902",AGENT,"2","3.00"),deduction("B","902",BANK,"3","2.00")]
    if not loc:rows += [deduction("R","901",AGENT,"4","8.00"),deduction("P","901",AGENT,"5","3.00"),deduction("B","901",BANK,"3","4.00")]
    def carry(j):return dict(jurisdiction=j,previous_period="2026-11",prior_favor="20.00" if j=="901" else "7.00",
                         used="2.00" if j=="901" else "1.00",other_debits="0.00",other_credits="0.00",minimum_tax="0.00",prior_payment="0.00")
    control={"902":dict(base="1500.00" if loc else "900.00",determinado="50.00" if loc else "30.00",
                        retenciones="5.00",percepciones="3.00",bancarias="2.00",saldo_anterior="6.00",
                        saldo_pagar="34.00" if loc else "14.00",saldo_favor="0.00")}
    if not loc:control["901"]=dict(base="600.00",determinado="18.00",retenciones="8.00",percepciones="3.00",bancarias="4.00",
                                       saldo_anterior="18.00",saldo_pagar="0.00",saldo_favor="15.00")
    evidence=dict(registration=source("DEMO_PADRON_AND_TREATMENT_REVIEW","registration",registration),
                  bases=source("DEMO_ACCRUAL_LEDGER_BASES_REVIEW","by_activity",bases),
                  rates=source("DEMO_PERIOD_RATE_REVIEW","by_jurisdiction",{j:rates(j) for j in js}),
                  coefficients=source("DEMO_CM05_COEFFICIENT_REVIEW","coefficients",coeff),
                  deductions=source("DEMO_INDEPENDENT_DEDUCTION_DETAIL_REVIEW","rows",rows),
                  carry=source("DEMO_PRIOR_DDJJ_AND_CURRENT_USES_REVIEW","by_jurisdiction",{j:carry(j) for j in js}),
                  control=source("DEMO_INDEPENDENT_PERIOD_TOTALS_REVIEW","controls",dict(by_jurisdiction=control,
                                bank_source_totals={f"{BANK}:3":"2.00" if loc else "6.00"},deduction_records=len(rows))))
    manifest=dict(mode="SOLO_FIXTURES",profile="DEMO-FICHA",cuit=OWNER,period=PERIOD,route=route,coverage=COVERAGE)
    repin(manifest,evidence);return manifest,evidence


def repin(manifest,evidence):manifest["hashes"]={k:pin(v) for k,v in evidence.items()}
def run(case):return estimate_fixture(*case,observed_on=DAY)


def test_arba_multiple_activities_deductions_only_once():
    result=run(fixture("ARBA_LOCAL"));r=result["by_jurisdiction"]["902"]
    assert r["determinado"]==Decimal("50.00") and r["saldo_pagar"]==Decimal("34.00") and r["saldo_favor"]==0
    assert r["allocated"]=={"000001":Decimal("1000.00"),"000002":Decimal("500.00")}
    assert not any(result[k] for k in ("import_allowed","presentacion_allowed","vep_allowed","payment_allowed","draft_allowed","external_actions"))


def test_cm_all_activities_distributed_and_credit_never_offsets_other_jurisdiction():
    result=run(fixture());rows=result["by_jurisdiction"]
    assert rows["901"]["allocated"]=={"000001":Decimal("400.00"),"000002":Decimal("200.00")}
    assert rows["902"]["allocated"]=={"000001":Decimal("600.00"),"000002":Decimal("300.00")}
    assert rows["901"]["saldo_favor"]==Decimal("15.00") and rows["902"]["saldo_pagar"]==Decimal("14.00")
    assert result["total_pagar"]==Decimal("14.00") and result["total_favor"]==Decimal("15.00")


@pytest.mark.parametrize("route",["ARBA_LOCAL","CM_ART2"])
def test_explicit_zero_bases_and_deductions_not_absent(route):
    manifest,evidence=fixture(route)
    for row in evidence["bases"]["by_activity"].values():
        row.update(income_before_exclusions="0.00",documented_exclusions="0.00",taxable_base="0.00")
    evidence["deductions"]["rows"]=[]
    for row in evidence["carry"]["by_jurisdiction"].values():row.update(prior_favor="0.00",used="0.00")
    ctrl=evidence["control"]["controls"];ctrl.update(bank_source_totals={},deduction_records=0)
    for row in ctrl["by_jurisdiction"].values():
        for field in row:row[field]="0.00"
    repin(manifest,evidence);result=run((manifest,evidence));assert result["total_pagar"]==result["total_favor"]==0
    del ctrl["by_jurisdiction"]["902"]["retenciones"];repin(manifest,evidence)
    with pytest.raises(ValueError):run((manifest,evidence))


@pytest.mark.parametrize("mode",["wrong_activity","duplicate_activity","unknown_jurisdiction","duplicate_jurisdiction","missing_jurisdiction",
    "wrong_owner","wrong_date","missing_rate","zero_rate","bad_rate","old_rate","exempt","wrong_basis","bad_base","exclusions",
    "special","minimum","prior_payment","prior_other_credit","wrong_carry_period","wrong_carry_jurisdiction","carry_excess",
    "coef_total","coef_zero","coef_year","coef_missing","coef_article14","coef_annual_exercise","rounding_residual","wrong_regime"])
def test_repinned_invalid_or_out_of_scope_inputs_hold(mode):
    manifest,e=fixture();reg=e["registration"]["registration"];bases=e["bases"]["by_activity"];rates=e["rates"]["by_jurisdiction"]
    coeff=e["coefficients"]["coefficients"];carry=e["carry"]["by_jurisdiction"]
    if mode=="wrong_activity":reg["activities"][0]="000003"
    elif mode=="duplicate_activity":reg["activities"].append("000001")
    elif mode=="unknown_jurisdiction":reg["jurisdictions"].append("999")
    elif mode=="duplicate_jurisdiction":reg["jurisdictions"].append("902")
    elif mode=="missing_jurisdiction":reg["jurisdictions"].remove("901")
    elif mode=="wrong_owner":e["bases"]["cuit"]=AGENT
    elif mode=="wrong_date":e["carry"]["observed_on"]="2027-01-03"
    elif mode=="missing_rate":del rates["902"]["000001"]
    elif mode=="zero_rate":rates["902"]["000001"]["percent"]="0.0000"
    elif mode=="bad_rate":rates["902"]["000001"]["percent"]="3,00"
    elif mode=="old_rate":rates["902"]["000001"]["period"]="2026-11"
    elif mode=="exempt":rates["902"]["000001"]["treatment"]="exenta"
    elif mode=="wrong_basis":bases["000001"]["basis"]="IVA_TOTAL"
    elif mode=="bad_base":bases["000001"]["taxable_base"]="?"
    elif mode=="exclusions":bases["000001"]["documented_exclusions"]="199.99"
    elif mode=="special":reg["treatment"]="special"
    elif mode=="minimum":carry["902"]["minimum_tax"]="2.00"
    elif mode=="prior_payment":carry["902"]["prior_payment"]="1.00"
    elif mode=="prior_other_credit":carry["902"]["other_credits"]="3.00"
    elif mode=="wrong_carry_period":carry["902"]["previous_period"]="2026-10"
    elif mode=="wrong_carry_jurisdiction":carry["902"]["jurisdiction"]="901"
    elif mode=="carry_excess":carry["902"]["used"]="8.00"
    elif mode=="coef_total":coeff["by_jurisdiction"]["901"]="0.3999"
    elif mode=="coef_zero":coeff["by_jurisdiction"]={"901":"0.0000","902":"1.0000"}
    elif mode=="coef_year":coeff["valid_year"]="2025"
    elif mode=="coef_missing":del coeff["by_jurisdiction"]["902"]
    elif mode=="coef_article14":coeff["mode"]="art14"
    elif mode=="coef_annual_exercise":coeff["annual_exercise"]="2024"
    elif mode=="rounding_residual":
        coeff["by_jurisdiction"]={"901":"0.5000","902":"0.5000"}
        bases["000001"].update(income_before_exclusions="1200.01",taxable_base="1000.01")
    else:reg["sequence"]="rectificativa"
    repin(manifest,e)
    with pytest.raises(ValueError):run((manifest,e))


@pytest.mark.parametrize("mode",["duplicate","alias","foreign_juris","old_date","wrong_source","negative","bank_duplicate","bank_total","bank_lost_juris","wrong_total","zero_silent"])
def test_deductions_never_duplicate_redistribute_or_assume_zero(mode):
    manifest,e=fixture();rows=e["deductions"]["rows"];control=e["control"]["controls"]
    if mode=="duplicate":rows.append(rows[0].copy())
    elif mode=="alias":rows.append(dict(rows[0],reference="0001",jurisdiction="901"))
    elif mode=="foreign_juris":rows[0]["jurisdiction"]="903"
    elif mode=="old_date":rows[0]["date"]="2026-11-01"
    elif mode=="wrong_source":rows[0]["source"]="DEMO_ARBA_R"
    elif mode=="negative":rows[0]["amount"]="-1.00"
    elif mode=="bank_duplicate":rows.append(rows[2].copy())
    elif mode=="bank_total":control["bank_source_totals"][f"{BANK}:3"]="5.00"
    elif mode=="bank_lost_juris":rows.pop()
    elif mode=="wrong_total":control["by_jurisdiction"]["902"]["retenciones"]="0.00"
    else:del control["by_jurisdiction"]["902"]["percepciones"]
    control["deduction_records"]=len(rows);repin(manifest,e)
    with pytest.raises(ValueError):run((manifest,e))


def test_cm_transition_and_wrong_local_jurisdiction_hold():
    manifest,e=fixture();manifest["period"]="2027-01"
    for role in e:e[role]["period"]="2027-01";e[role]["observed_on"]="2027-02-01"
    for j,rows in e["rates"]["by_jurisdiction"].items():
        for r in rows.values():r["period"]="2027-01"
    repin(manifest,e)
    with pytest.raises(ValueError,match="enero–abril"):estimate_fixture(manifest,e,observed_on=date(2027,2,1))
    manifest,e=fixture("ARBA_LOCAL");e["registration"]["registration"]["jurisdictions"]=["901"];repin(manifest,e)
    with pytest.raises(ValueError,match="ARBA local"):run((manifest,e))


def test_changed_reviewed_file_hash_stops_before_calculation():
    manifest,e=fixture();initial=run((manifest,e))["input_revision"]
    e["carry"]["by_jurisdiction"]["902"]["used"]="2.00"
    with pytest.raises(ValueError,match="cambió"):run((manifest,e))
    e["control"]["controls"]["by_jurisdiction"]["902"].update(saldo_anterior="5.00",saldo_pagar="15.00")
    repin(manifest,e);assert run((manifest,e))["input_revision"]!=initial


@pytest.mark.parametrize("mode",["cross_kind","bank_date"])
def test_ambiguous_deduction_identity_across_kinds_or_bank_dates_held(mode):
    manifest,e=fixture();rows=e["deductions"]["rows"]
    if mode=="cross_kind": rows[1]["reference"]=rows[0]["reference"]
    else: rows[-1]["date"]="2026-12-13"
    repin(manifest,e)
    with pytest.raises(ValueError,match="ambigu"):run((manifest,e))


def test_bank_group_with_alternative_raw_zero_padded_reference_is_held():
    manifest,e=fixture();e["deductions"]["rows"][-1]["reference"]="0003"
    repin(manifest,e)
    with pytest.raises(ValueError,match="alias ambiguo"):run((manifest,e))
