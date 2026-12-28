from copy import deepcopy
from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import pytest
from openpyxl import Workbook
from am_hub_fiscal_iva_acquired_intake import FORMAT_TYPED
from am_hub_fiscal_iva_acquisition_plan import FORMAT as PLAN
from am_hub_fiscal_iva_accepted_book_replay import fresh_cols
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from am_hub_fiscal_iva_typed_sources import FORMAT as TYPED, ZIP, XLSX
from am_hub_fiscal_iva_typed_technical import FORMAT, review_typed_technical
from am_hub_fiscal_drive_purchases import POLICY_FORMAT, POLICY_NAME
from test_fiscal_iva_recurrence import (setup as recurring_setup, prefiling_packet, facts, save, TODAY, CURRENT,
    OWNER, OTHER, CLIENT, FICHA)


def encode(value):return json.dumps(value,sort_keys=True).encode()


def pin(raw):return sha256(raw).hexdigest()


def native_xlsx(role, *, empty=False):
    side=role.split('_')[0]; cols=fresh_cols(side);w=Workbook();s=w.active;s.title="Sheet1"
    s.append(["Mis Comprobantes "+("Recibidos" if side=="compras" else "Emitidos")+" - CUIT "+OWNER]);s.append(cols)
    if not empty:
        p="Emisor" if side=="compras" else "Receptor"; vals=dict.fromkeys(cols)
        n,number=(275,21) if side=="compras" else (150,20)
        vals.update({"Fecha":"10/12/2026","Tipo":"1 - Factura A","Punto de Venta":1,"Número Desde":number,"Número Hasta":number,
            "Cód. Autorización":10000000000000,"Tipo Doc. "+p:"CUIT","Nro. Doc. "+p:OTHER,"Denominación "+p:"SYNTHETIC",
            "Tipo Cambio":1,"Moneda":"$","Neto Grav. IVA 21%":n,"IVA 21%":n*21/100,"Neto Gravado Total":n,"Total IVA":n*21/100,
            "Imp. Total":n+n*21/100,"Neto No Gravado":0,"Op. Exentas":0,"Otros Tributos":0})
        if side=="compras":vals.update({"Tipo Doc. Receptor":"CUIT","Nro. Doc. Receptor":OWNER})
        s.append([vals[k] for k in cols])
    b=BytesIO();w.save(b);return b.getvalue()


def setup(tmp_path,monkeypatch,*,kind=ZIP,empty=False,policy="official_only",history=True,omit=()):
    for module in ("am_hub_fiscal_iva_acquisition_plan","am_hub_fiscal_iva_acquired_intake","am_hub_fiscal_iva_typed_technical"):
        monkeypatch.setattr(module+".decode_prefiling_scope",lambda raw:decode_prefiling_scope(raw,fixture=True))
    src=tmp_path/"sources";p,_=recurring_setup(src,history=history)
    case=tmp_path/"case";m=prefiling_packet(case,p)
    pol=tmp_path/"policy";pol.mkdir(mode=0o700)
    policy_ref=save(pol,POLICY_NAME,dict(format=POLICY_FORMAT,clients=[dict(client=CLIENT,profile=FICHA,cuit=OWNER,
        decision=policy,folder_id="fixture_root" if policy=="drive" else None,review_sha256="a"*64)]))
    plan=save(case,"technical-plan.json",dict(format=PLAN,scope_sha256=m["scope_sha256"],policy_sha256=policy_ref["sha256"]))
    current={}
    for role,spec in p["sources"].items():
        if kind==XLSX:spec=save(src,role+"-original.xlsx",native_xlsx(role,empty=empty))
        proof=save(src,role+"-query.txt",("SYNTHETIC query scope "+role).encode())
        count=0 if empty else (1 if role=="ventas_raw" or kind==XLSX else 2)
        rv=save(src,role+"-review.json",dict(format=TYPED,source_kind=kind,role=role,owner=OWNER,period=CURRENT,
            observed_on=TODAY.isoformat(),source_sha256=spec["sha256"],query_evidence_sha256=proof["sha256"],
            coverage="complete_exact_filter_reviewed",row_count=count))
        current[role]=dict(source_kind=kind,file=spec,review=rv,query_evidence=proof)
    p["sources"]={r:dict(v["file"],source_kind=kind,review=v["review"],query_evidence=v["query_evidence"]) for r,v in current.items()}
    p["facts"]=facts(src,p["scope"],TODAY,p["profile"],p["sources"],omit=omit)
    capture=dict(format=FORMAT_TYPED,plan=plan,scope_sha256=m["scope_sha256"],period=CURRENT,observed_on=TODAY.isoformat(),
        unfiled=dict(status="unfiled_observed",review=save(case,"unfiled.txt",b"SYNTHETIC scoped unfiled observation")),profile=p["profile"],
        sources=current,deductions=dict(source_ret=None,source_perc=None),prior_history=None,current_balances=None,prepare_request=None)
    return case,src,pol,capture,p


def run(f,*,today=TODAY,drive=None,request_transform=None):
    case,src,pol,capture,p=f;c=encode(capture);r=encode(p)
    req=dict(format=FORMAT,capture_sha256=pin(c),recurrence_sha256=pin(r),drive_manifest_sha256=None if drive is None else pin(drive))
    if request_transform:request_transform(req)
    return review_typed_technical(case,src,pol,encode(req),c,r,today=today,drive_manifest_bytes=drive)


def safe(r):
    assert r["calculation"]=="HOLD" and r["external_actions"]==0 and not r["writer_enabled"]
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert not any(v in str(r) for v in (OWNER,OTHER,CLIENT,FICHA,"SYNTHETIC",".zip",".xlsx"))
    assert "payable" not in r and "saldo_pagar" not in r and "technical_net" not in r


def test_actual_existing_typed_native_and_historical_recurrence_no_per_row_reapproval(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    before={str(p):pin(p.read_bytes()) for p in tmp_path.rglob('*') if p.is_file()}
    r=run(f);safe(r)
    assert r["disposition"]=="complete_technical_candidates_only",r
    assert r["technical_candidates_ars"]==dict(sale_debit="31.50",potential_purchase_credit="57.75")
    assert r["classification_counts"]==dict(sale_debit=1,purchase_candidate_cf=1,included_no_credit=1)
    assert r["source_counts"]==dict(ventas_raw=1,compras_raw=2)
    assert r==run(f) and before=={str(p):pin(p.read_bytes()) for p in tmp_path.rglob('*') if p.is_file()}


def test_native_xlsx_and_verified_history(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch,kind=XLSX)
    r=run(f);safe(r);assert r["disposition"]=="complete_technical_candidates_only",r
    assert r["technical_candidates_ars"]==dict(sale_debit="31.50",potential_purchase_credit="57.75")


def test_both_header_only_and_exact_query_evidence_zero_candidates_only(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch,kind=XLSX,empty=True,history=False)
    r=run(f);safe(r);assert r["disposition"]=="complete_technical_candidates_only",r
    assert r["technical_candidates_ars"]==dict(sale_debit="0.00",potential_purchase_credit="0.00")


@pytest.mark.parametrize('what', ['missing_source','scope','source_binding','wrong_pins','unfiled','open','policy_drive_xlsx','unknown_rule','missing_fact','stale_observation','wrong_profile','different_query_evidence'])
def test_documentary_holds_no_partial_amount(tmp_path,monkeypatch,what):
    f=setup(tmp_path,monkeypatch,kind=XLSX if what=="policy_drive_xlsx" else ZIP,
            policy="drive" if what=="policy_drive_xlsx" else "official_only",history=what!="unknown_rule",omit=(1,) if what=="missing_fact" else ())
    case,src,pol,c,p=f;kw={}
    if what=="missing_source":c["sources"]["compras_raw"]=None
    elif what=="scope":p["scope"]["owner"]=OTHER
    elif what=="source_binding":p["sources"]["compras_raw"]["sha256"]="f"*64
    elif what=="wrong_pins":kw["request_transform"]=lambda x:x.update(recurrence_sha256="f"*64)
    elif what=="unfiled":c["unfiled"]["status"]="already_filed"
    elif what=="open":kw["today"]=date(2026,12,26);c["observed_on"]=kw["today"].isoformat()
    elif what=="stale_observation":p["observed_on"]="2027-01-03"
    elif what=="wrong_profile":p["profile"]["sha256"]="9"*64
    elif what=="different_query_evidence":p["sources"]["ventas_raw"]["query_evidence"]=save(src,"counterfeit-query.txt",b"distinct synthetic query")
    r=run(f,**kw);safe(r);assert r["disposition"]=="HOLD" and "technical_candidates_ars" not in r,r


def test_drive_policy_requires_independent_matching_packet(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch,policy="drive")
    r=run(f);safe(r);assert r["reason"]=="drive_required_missing" and "technical_candidates_ars" not in r
    r=run(f,drive=b"{}")
    safe(r);assert r["disposition"]=="HOLD" and "technical_candidates_ars" not in r


def test_source_mutation_after_recurrence_fails_closed(tmp_path,monkeypatch):
    import am_hub_fiscal_iva_typed_technical as module
    f=setup(tmp_path,monkeypatch);original=module.propose_recurrence
    def change(*a,**kw):
        r=original(*a,**kw)
        assert r["disposition"]=="recurrence_proposals_complete",r
        (f[1]/f[4]["facts"]["name"]).write_bytes(b"SYNTHETIC changed")
        return r
    monkeypatch.setattr(module,"propose_recurrence",change)
    r=run(f);safe(r);assert r["stage"]=="final_evidence_recheck" and "technical_candidates_ars" not in r,r


def test_explicit_stable_rules_without_prior_history_and_without_current_bulk_reapproval(tmp_path,monkeypatch):
    from test_fiscal_iva_recurrence import add_rule
    f=setup(tmp_path,monkeypatch,kind=XLSX,history=False)
    p=f[4];src=f[1]
    add_rule(src,p,role="ventas_raw",treatment="sale_debit",reason="business_sale",name="sales-rule.json")
    add_rule(src,p,name="purchase-rule.json")
    r=run(f);safe(r);assert r["disposition"]=="complete_technical_candidates_only",r
    assert r["technical_candidates_ars"]==dict(sale_debit="31.50",potential_purchase_credit="57.75")


def drive_packet(f):
    from am_hub_fiscal_drive_purchases import FORMAT as DRIVE_FORMAT
    case,src,pol,c,p=f
    return dict(format=DRIVE_FORMAT,client=CLIENT,profile=FICHA,cuit=OWNER,period=CURRENT,
        policy_sha256=pin((pol/POLICY_NAME).read_bytes()),
        arca=dict(file=c["sources"]["compras_raw"]["file"],observed_on=TODAY.isoformat(),coverage="complete",
                  review_sha256=c["sources"]["compras_raw"]["review"]["sha256"],provenance="official_zip"),
        drive=dict(folder_id="month",parent_id="fixture_root",period=CURRENT,observed_on=TODAY.isoformat(),
                   coverage="complete",enumeration_sha256="c"*64,expected_count=0,folders=[],files=[]))


def test_arleo_class_policy_exact_independent_zip_crosscheck(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch,policy="drive");d=drive_packet(f)
    r=run(f,drive=encode(d));safe(r);assert r["disposition"]=="complete_technical_candidates_only",r
    assert r["purchase_source_gate"]=="drive_documentary_comparison_only"
    assert r["source_counts"]["compras_raw"]==2
    for transform in (lambda x:x["arca"].update(review_sha256="e"*64),lambda x:x["drive"].update(coverage="partial"),
                      lambda x:x["drive"].update(observed_on="2027-01-03"),lambda x:x.update(profile="DEMO-OTHER")):
        altered=deepcopy(d);transform(altered);out=run(f,drive=encode(altered));safe(out)
        assert out["disposition"]=="HOLD" and "technical_candidates_ars" not in out,out


def test_current_balance_evidence_cannot_be_reused_as_recurrence_facts(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    f[3]["current_balances"]=dict(f[4]["facts"])
    r=run(f);safe(r);assert r["stage"]=="recurrence_proposals" and not r.get("technical_candidates_ars"),r


def test_conflicting_standing_rule_holds_entire_candidate_not_partial_debit(tmp_path,monkeypatch):
    from test_fiscal_iva_recurrence import add_rule
    f=setup(tmp_path,monkeypatch,kind=XLSX)
    add_rule(f[1],f[4],treatment="included_no_credit",reason="business_purchase_no_credit",name="conflicting-rule.json")
    r=run(f);safe(r)
    assert r["disposition"]=="HOLD" and r["exception_counts"]["conflicting_item_or_standing_treatments"]==1,r
    assert "technical_candidates_ars" not in r


def test_rule_for_other_owner_or_changed_pattern_never_produces_totals(tmp_path,monkeypatch):
    from test_fiscal_iva_recurrence import add_rule
    f=setup(tmp_path,monkeypatch,kind=XLSX,history=False)
    src,p=f[1],f[4]
    add_rule(src,p,role="ventas_raw",treatment="sale_debit",reason="business_sale",name="sales-rule.json")
    add_rule(src,p,pattern_change=lambda d:d.update(activity="654321"),name="wrong-pattern-rule.json")
    r=run(f);safe(r);assert r["disposition"]=="HOLD" and "technical_candidates_ars" not in r,r
    path=src/p["rules"][1]["name"];rule=json.loads(path.read_bytes());rule["subject"]["owner"]=OTHER
    p["rules"][1]=save(src,path.name,rule)
    r=run(f);safe(r);assert r["disposition"]=="HOLD" and "technical_candidates_ars" not in r,r


@pytest.mark.parametrize('decision', ['pending','unknown','duplicate'])
def test_unverified_or_ambiguous_purchase_policy_holds_before_classification(tmp_path,monkeypatch,decision):
    f=setup(tmp_path,monkeypatch);case,_,pol,c,_=f;policy=json.loads((pol/POLICY_NAME).read_bytes())
    if decision=="pending":policy["clients"][0].update(decision="pending",review_sha256=None)
    elif decision=="unknown":policy["clients"]=[]
    else:policy["clients"].append(dict(policy["clients"][0]))
    ref=save(pol,POLICY_NAME,policy);plan=json.loads((case/c["plan"]["name"]).read_bytes());plan["policy_sha256"]=ref["sha256"]
    c["plan"]=save(case,c["plan"]["name"],plan)
    r=run(f);safe(r);assert r["disposition"]=="HOLD" and "technical_candidates_ars" not in r,r


def test_unfiled_observation_cannot_reuse_recurrence_packet(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch);case,_,_,capture,p=f
    capture["unfiled"]["review"]=save(case,"packet-masquerading-as-observation.txt",encode(p))
    r=run(f);safe(r);assert r["stage"]=="request" and not r.get("technical_candidates_ars"),r
