from copy import deepcopy
from datetime import date

import pytest

from am_hub_fiscal_calendar_monthly_readiness import monthly_readiness
from am_hub_fiscal_calendar_comarb_capture import capture_annual_comarb
from am_hub_fiscal_calendar_arba_capture import capture_arba
from am_hub_tax_calendar import load_calendar
from fiscal_calendar_legacy_fixture import legacy_calendar
from test_fiscal_calendar_comarb_capture import synthetic_pdf, URL, DAY
from test_fiscal_calendar_arba_capture import fixture

ARBA=["IIBB","MENSUAL","BUENOS AIRES"]
COMARB=["IIBB","CM03","COMARB"]
IVA=["IVA","MENSUAL","NACIONAL"]


def route(result,period,key):
    return next(r for p in result["periods"] if p["fiscal_period"]==period for r in p["routes"] if r["route"]==key)


def test_existing_actual_catalog_jan_prior_period_and_old_arba():
    day=date(2027,1,2); catalog=load_calendar(); original=deepcopy(catalog)
    capture=capture_arba(fixture(),as_of=day)
    r=monthly_readiness(catalog,as_of=day,horizon_months=2,arba_capture=capture)
    assert r["disposition"]=="review_required" and catalog==original
    assert [p["fiscal_period"] for p in r["periods"]]==["2026-12","2027-01","2027-02","2027-03"]
    old=route(r,"2026-12",ARBA)
    assert old["source_observation"]["period_year"]=="2026"
    assert old["counts"]["matched"]+old["counts"]["new"]+old["counts"]["conflict"]==10
    assert all(g["observed_candidate_date"].startswith("2027-01") for g in old["digit_groups"])
    new=route(r,"2027-01",ARBA)
    assert new["source_state"]=="exact_fiscal_year_not_observed" and new["counts"]["unobserved"]==10
    assert all(g["observed_candidate_date"] is None for g in new["digit_groups"])
    iva=route(r,"2026-12",IVA)
    assert iva["source_state"]=="exact_due_month_not_requested" and iva["counts"]["baseline_known"]==10
    assert iva["counts"]["unobserved"]==10 and all(g["catalog_date"].startswith("2027-01") for g in iva["digit_groups"])
    assert not r["source_authority_verified"] and not r["revision_effect_verified"] and not r["writers_enabled"]


def test_actual_extractor_future_annual_no_previous_year_inference():
    capture=capture_annual_comarb(synthetic_pdf(),source_url=URL,as_of=DAY)
    r=monthly_readiness([],as_of=DAY,horizon_months=14,comarb_captures=[capture],comarb_observation_complete=True)
    assert route(r,"2027-12",COMARB)["source_state"]=="exact_fiscal_year_not_observed"
    jan=route(r,"2028-01",COMARB)
    assert jan["counts"]["new"]==10 and jan["source_observation"]["resolution"]=="99/2027"
    assert jan["source_observation"]["evidence_sha256"]==capture["evidence_sha256"]
    dec=route(r,"2028-12",COMARB)
    assert all(g["observed_candidate_date"].startswith("2029-01") for g in dec["digit_groups"])
    assert route(r,"2029-01",COMARB)["counts"]["unobserved"]==10
    assert all(row["route"][1]!="CM05" for period in r["periods"] for row in period["routes"])


def test_partial_catalog_match_new_conflict_by_digit():
    capture=capture_annual_comarb(synthetic_pdf(),source_url=URL,as_of=DAY)
    def catalog_row(digit,due):
        return dict(impuesto="IIBB",obligacion="CM03",jurisdiccion="COMARB",periodo="2028-01",terminaciones=[digit],
                    vencimiento=due,fuente=URL,norma="Synthetic review",verificado=True,verificado_el=DAY.isoformat())
    catalog=[catalog_row(0,"2028-02-03"),catalog_row(1,"2028-02-04")]
    r=monthly_readiness(catalog,as_of=DAY,horizon_months=2,comarb_captures=[capture])
    row=route(r,"2028-01",COMARB)
    assert row["counts"]==dict(baseline_known=2,baseline_unknown=8,matched=1,new=8,conflict=1,unobserved=0)
    assert any(g["terminations"]==[1] and g["catalog_date"]=="2028-02-04" and g["observed_candidate_date"]=="2028-02-03" for g in row["digit_groups"])


@pytest.mark.parametrize("mutation",["wrong_version","wrong_url","wrong_year","duplicate","missing","wrong_group","wrong_due","bad_digest"])
def test_malformed_capture_no_candidate_dates(mutation):
    capture=capture_annual_comarb(synthetic_pdf(),source_url=URL,as_of=DAY)
    captures=[capture]
    if mutation=="wrong_version":capture["resolution"]="98/2027"
    elif mutation=="wrong_url":capture["source_url"]=URL.replace("www.ca.gob.ar","evil.example")
    elif mutation=="wrong_year":capture["period_year"]="2027"
    elif mutation=="duplicate":captures.append(deepcopy(capture))
    elif mutation=="missing":capture["rows"].pop()
    elif mutation=="wrong_group":capture["rows"][0]["terminaciones"]=[0,1,3]
    elif mutation=="wrong_due":capture["rows"][0]["vencimiento"]="2028-03-01"
    else:capture["evidence_sha256"]="not-a-pin"
    r=monthly_readiness([],as_of=DAY,horizon_months=2,comarb_captures=captures)
    row=route(r,"2028-01",COMARB)
    assert row["source_state"]=="public_source_observation_unverified" and row["counts"]["unobserved"]==10
    assert all(g["observed_candidate_date"] is None for g in row["digit_groups"])


def test_unavailable_distinct_from_no_year_observed():
    r=monthly_readiness(load_calendar(),as_of=date(2027,1,2),horizon_months=1)
    assert route(r,"2026-12",ARBA)["source_state"]=="public_source_unavailable_or_unverified"
    assert route(r,"2027-01",COMARB)["source_state"]=="public_source_unavailable_or_unverified"
    assert route(r,"2027-01",COMARB)["counts"]["baseline_known"]==10


def test_existing_discovery_calls_same_sources_includes_matrix(monkeypatch):
    import am_hub_fiscal_calendar_discovery as d
    link=URL.replace("/send/","/download/")
    calls=[]
    monkeypatch.setattr(d,"fetch_index",lambda: b'<a href="'+link.encode()+b'">Resoluci\xc3\xb3n General N\xc2\xb0 99/2027</a>')
    monkeypatch.setattr(d,"fetch_annual_comarb",lambda url:calls.append(url) or synthetic_pdf())
    monkeypatch.setattr(d,"fetch_arba",lambda:calls.append("ARBA") or fixture())
    r=d.review_public_sources([],as_of=DAY,horizon_months=2)
    assert calls==[URL,"ARBA"]
    assert route(r["monthly_readiness"],"2028-01",COMARB)["counts"]["new"]==10
    # Old ARBA annual has no 2028 evidence.
    assert route(r["monthly_readiness"],"2028-01",ARBA)["counts"]["unobserved"]==10


def test_arca_two_explicit_due_months_expand_correct_fiscal_periods():
    from am_hub_fiscal_calendar_arca_capture import capture_arca
    from test_fiscal_calendar_arca_capture import JAN,FEB,DAY as ARCA_DAY
    # Both due months are in displayed horizon on the December observation.
    requested=["2027-01","2027-02"]
    captures={m:capture_arca(raw,due_month=m,as_of=ARCA_DAY) for m,raw in zip(requested,(JAN,FEB))}
    result=monthly_readiness(legacy_calendar(),as_of=ARCA_DAY,horizon_months=3,
                             arca_due_months=requested,arca_captures=captures)
    auto=["AUTONOMOS","MENSUAL","NACIONAL"];mono=["MONOTRIBUTO","MENSUAL","NACIONAL"]
    for key in (IVA,auto):
        dec=route(result,"2026-12",key)
        jan=route(result,"2027-01",key)
        assert dec["counts"]["matched"]==10 and dec["source_observation"]["due_month"]=="2027-01"
        assert jan["counts"]["new"]==10 and jan["source_observation"]["due_month"]=="2027-02"
        assert route(result,"2027-02",key)["source_state"]=="exact_due_month_not_requested"
    assert route(result,"2027-01",mono)["counts"]["matched"]==10
    assert route(result,"2027-02",mono)["counts"]["new"]==10
    agip=route(result,"2027-01",["IIBB","MENSUAL","CABA"])
    assert agip["source_state"]=="manual_exact_regime_and_revision_review_required"


@pytest.mark.parametrize("mutation",["unavailable","stale","wrong_month","wrong_shape","future_stamp"])
def test_failed_arca_month_preserves_other_month_and_baseline(mutation):
    from am_hub_fiscal_calendar_arca_capture import capture_arca
    from test_fiscal_calendar_arca_capture import JAN,FEB,DAY as ARCA_DAY
    requested=["2027-01","2027-02"]
    captures={m:capture_arca(raw,due_month=m,as_of=ARCA_DAY) for m,raw in zip(requested,(JAN,FEB))}
    if mutation=="unavailable":del captures["2027-01"]
    elif mutation=="stale":captures["2027-01"]["observed_on"]="2026-12-27"
    elif mutation=="wrong_month":captures["2027-01"]["due_month"]="2027-02"
    elif mutation=="wrong_shape":captures["2027-01"]["rows"].pop()
    else:captures["2027-01"]["agenda_updated_at_art"]="2026-12-29T00:00:00"
    result=monthly_readiness(legacy_calendar(),as_of=ARCA_DAY,horizon_months=3,
                             arca_due_months=requested,arca_captures=captures)
    dec=route(result,"2026-12",IVA)
    assert dec["source_state"]==("public_source_unavailable_or_unverified" if mutation=="unavailable" else "public_source_observation_unverified")
    assert dec["counts"]["baseline_known"]==10 and dec["counts"]["unobserved"]==10
    assert route(result,"2027-01",IVA)["counts"]["new"]==10


@pytest.mark.parametrize("months",[["2027-01"]*2,["2027-01","2027-02","2027-03"],["2026-11"],["2028-01"],["bad"]])
def test_invalid_arca_scope_holds_before_any_transport(monkeypatch,months):
    import am_hub_fiscal_calendar_discovery as d
    monkeypatch.setattr(d,"fetch_index",lambda:pytest.fail("no transport"))
    assert d.review_public_sources([],as_of=date(2026,12,28),horizon_months=3,arca_due_months=months)["disposition"]=="HOLD"


def test_discovery_requested_months_exact_once_and_failure(monkeypatch):
    import am_hub_fiscal_calendar_discovery as d
    from test_fiscal_calendar_arca_capture import JAN,DAY as ARCA_DAY
    calls=[]
    def arca(m):
        calls.append(m)
        if m=="2027-02":raise RuntimeError("private session should not leak")
        return JAN
    monkeypatch.setattr(d,"fetch_arca_month",arca)
    monkeypatch.setattr(d,"fetch_index",lambda:b"malformed")
    monkeypatch.setattr(d,"fetch_arba",lambda:fixture())
    result=d.review_public_sources(load_calendar(),as_of=ARCA_DAY,horizon_months=3,arca_due_months=["2027-02","2027-01"])
    assert calls==["2027-01","2027-02"] and not result["source_observation_complete"]
    assert result["arca_monthly_comparisons"][0]["comparison"]["counts"]["matched"]==30
    assert result["arca_monthly_comparisons"][1]["comparison"]["disposition"]=="HOLD"
    assert "private session" not in str(result)
    assert route(result["monthly_readiness"],"2026-12",IVA)["counts"]["matched"]==10
    assert route(result["monthly_readiness"],"2027-01",IVA)["counts"]["unobserved"]==10


def test_arca_cross_month_evidence_hash_reuse_holds():
    from am_hub_fiscal_calendar_arca_capture import capture_arca
    from test_fiscal_calendar_arca_capture import JAN,FEB,DAY as ARCA_DAY
    requested=["2027-01","2027-02"]
    captures={m:capture_arca(raw,due_month=m,as_of=ARCA_DAY) for m,raw in zip(requested,(JAN,FEB))}
    captures["2027-02"]["evidence_sha256"]=captures["2027-01"]["evidence_sha256"]
    r=monthly_readiness([],as_of=ARCA_DAY,horizon_months=3,arca_due_months=requested,arca_captures=captures)
    assert r["disposition"]=="HOLD" and "periods" not in r


def test_cli_explicit_current_next_and_default(monkeypatch,capsys):
    from datetime import datetime
    from scripts import fiscal_discover_public_calendar as cli
    class FixedDateTime:
        @staticmethod
        def now(tz):return datetime(2026,12,28,tzinfo=tz)
    monkeypatch.setattr(cli,"datetime",FixedDateTime)
    monkeypatch.setattr(cli,"load_calendar",lambda:[])
    calls=[]
    def review(catalog,**kw):
        calls.append(kw["arca_due_months"])
        return {"source_observation_complete":True}
    monkeypatch.setattr(cli,"review_public_sources",review)
    for args in ([],["--arca-current-next"],["--arca-due-month","2027-02"]):
        monkeypatch.setattr("sys.argv",["calendar",*args]);assert cli.main()==0
    assert calls==[[],["2026-12","2027-01"],["2027-02"]]
