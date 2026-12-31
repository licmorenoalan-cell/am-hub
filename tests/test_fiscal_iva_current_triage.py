from datetime import date
from pathlib import Path

import pytest

from am_hub_fiscal_iva_current_triage import FORMAT, QUERY, BALANCES, review_current_triage
from am_hub_fiscal_iva_typed_technical import FORMAT as TECHNICAL
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from test_fiscal_iva_typed_technical import setup as technical_setup, encode, pin, save, TODAY, CURRENT, OWNER, OTHER
from test_fiscal_iva_prior_history import packet as prior_packet
from test_fiscal_iva_deduction_replay import xlsx, row


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr("am_hub_fiscal_iva_current_triage.decode_prefiling_scope",
                        lambda raw: decode_prefiling_scope(raw, fixture=True))
    f = technical_setup(tmp_path, monkeypatch)
    case, src, pol, capture, recurrence = f
    history = tmp_path/"history"
    history.mkdir(mode=0o700)
    _, h = prior_packet(history)
    assert h["owner_cuit"] == OWNER
    capture["prior_history"] = save(history, "prior.json", h)
    scope = dict(owner=OWNER, period=CURRENT, observed_on=TODAY.isoformat(),
                 scope_sha256=capture["scope_sha256"])
    dates = {"Fecha Ret./Perc.": "01/12/2026", "Fecha Comprobante": "01/12/2026", "Fecha Ingreso": "02/12/2026"}
    raw_ret = xlsx([row("0000000001", 10.25, kind="ret", **dates),
                    row("0000000002", 4.25, kind="ret", **dict(dates, **{"Numero Comprobante":"0000000000000002"}))])
    raw_perc = xlsx([row("1", 20.25, **dates), row("002", 30, **dates),
                     row("999", -2.25, doc_type="NOTA DE CREDITO", **dates)])
    for role, raw, count in (("source_ret",raw_ret,2),("source_perc",raw_perc,3)):
        file = save(src, role+".xlsx", raw)
        review = dict(format=QUERY, scope=scope, role=role, coverage="complete_exact_filter_reviewed",
                      file_sha256=file["sha256"], row_count=count,
                      query_evidence=save(src,role+"-query.txt",("SYNTHETIC exact query "+role).encode()))
        capture["deductions"][role] = dict(coverage="complete",file=file,review=save(src,role+"-review.json",review))
    b = dict(format=BALANCES,scope=scope,origin_period_through="2026-11",
             balance_query=dict(coverage="complete_reviewed",tax="30",establishment=0,query_from="2025-01-01",query_through="2026-11-30",evidence=save(src,"balance-query.txt",b"SYNTHETIC balance query")),
             uses_query=dict(coverage="no_rows_observed",tax="30",establishment=0,query_from="2026-11-01",query_through=TODAY.isoformat(),evidence=save(src,"uses-query.txt",b"SYNTHETIC uses query")))
    capture["current_balances"] = save(src,"sct-scope.json",b)
    return f,history,b


def run(f, history, *, today=TODAY, alter=None):
    case, src, pol, c, p = f
    cb, rb = encode(c), encode(p)
    tech = encode(dict(format=TECHNICAL,capture_sha256=pin(cb),recurrence_sha256=pin(rb),drive_manifest_sha256=None))
    req = dict(format=FORMAT,technical_request_sha256=pin(tech),capture_sha256=pin(cb),recurrence_sha256=pin(rb))
    if alter:alter(req)
    return review_current_triage(case,src,pol,history,encode(req),tech,cb,rb,today=today)


def safe(r):
    assert r["disposition"] == "HOLD" and r["calculation"] == "HOLD" and r["external_actions"] == 0
    assert all(not v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified") or k=="writer_enabled")
    assert r["allowable_deductions"] is None and r["available_technical"] is None and r["available_free"] is None
    assert not any(k in r for k in ("payable","saldo_pagar","total_net","technical_net"))
    assert not any(v in str(r) for v in (OWNER,OTHER,"SYNTHETIC",".xlsx",".pdf","sha256"))


def test_actual_readers_signed_history_and_current_queries(tmp_path,monkeypatch):
    f,h,_=setup(tmp_path,monkeypatch)
    before={str(x):pin(x.read_bytes()) for x in tmp_path.rglob("*") if x.is_file()}
    r=run(f,h);safe(r)
    assert r["stage"]=="documentary_triage",r
    assert r["deduction_triage"]["source_ret"]["candidate_prior_certificate_rows"]==1
    assert r["deduction_triage"]["source_ret"]["observed_documentary_amounts_only"]==dict(gross="14.50",reversals="0.00",net="14.50")
    assert r["deduction_triage"]["source_perc"]["observed_documentary_amounts_only"]==dict(gross="50.25",reversals="2.25",net="48.00")
    assert r["deduction_triage"]["source_ret"]["no_prior_key_hit_rows"]==1
    assert r["deduction_triage"]["source_perc"]["reversal_rows"]==1
    assert r["deduction_triage"]["source_perc"]["candidate_prior_certificate_rows"]==1
    assert r["deduction_triage"]["source_perc"]["candidate_prior_document_rows"]==3
    assert r["deduction_triage"]["source_perc"]["candidate_prior_undated_payload_rows"]==3
    assert r["previous_filing_reported_only"]==dict(technical="66895.50",free="63.25")
    assert r["sct_query_coverage"]["uses_query"]=="no_rows_observed"
    assert r==run(f,h) and before=={str(x):pin(x.read_bytes()) for x in tmp_path.rglob("*") if x.is_file()}


@pytest.mark.parametrize("mutation",["missing","partial","no_rows","owner","period","stale","row_count","same_evidence","raw_as_observation","history_reuse","bad_source","wrong_query_role"])
def test_deduction_holds(tmp_path,monkeypatch,mutation):
    import json
    f,h,b=setup(tmp_path,monkeypatch);case,src,pol,c,p=f
    item=c["deductions"]["source_perc"];review=json.loads((src/item["review"]["name"]).read_bytes())
    if mutation=="missing":c["deductions"]["source_perc"]=None
    elif mutation=="partial":item["coverage"]="partial"
    elif mutation=="no_rows":item.update(coverage="no_rows_observed",file=None)
    elif mutation=="owner":review["scope"]["owner"]=OTHER
    elif mutation=="period":review["scope"]["period"]="2026-11"
    elif mutation=="stale":review["scope"]["observed_on"]="2027-01-03"
    elif mutation=="row_count":review["row_count"]=4
    elif mutation=="same_evidence":
        other=c["deductions"]["source_ret"]["review"];review["query_evidence"]=json.loads((src/other["name"]).read_bytes())["query_evidence"]
    elif mutation=="raw_as_observation":review["query_evidence"]=item["file"]
    elif mutation=="history_reuse":
        raw=(h/"2026-11"/"applied_ret.csv").read_bytes()
        review["query_evidence"]=save(src,"masquerading.txt",raw)
    elif mutation=="bad_source":
        item["file"]=save(src,"unsupported.xlsx",b"unsupported")
        review["file_sha256"]=item["file"]["sha256"]
    elif mutation=="wrong_query_role":review["role"]="source_ret"
    if c["deductions"]["source_perc"] is not None:
        item["review"]=save(src,"changed-review.json",review)
    r=run(f,h);safe(r);assert r["stage"]!="documentary_triage" and "deduction_triage" not in r,r


@pytest.mark.parametrize("mutation",["missing","same_evidence","owner","wrong_origin","amount_assertion","wrong_scope_pin","reuse_ret_query","wrong_tax","wrong_establishment","stale_uses","truncated_origin","truncated_end","truncated_uses"])
def test_balance_scope_does_not_infer_availability(tmp_path,monkeypatch,mutation):
    import json
    f,h,b=setup(tmp_path,monkeypatch);case,src,pol,c,p=f
    if mutation=="missing":c["current_balances"]=None
    elif mutation=="same_evidence":b["uses_query"]["evidence"]=b["balance_query"]["evidence"]
    elif mutation=="owner":b["scope"]["owner"]=OTHER
    elif mutation=="wrong_origin":b["origin_period_through"]=CURRENT
    elif mutation=="amount_assertion":b["amount"]="0.00"
    elif mutation=="wrong_scope_pin":b["scope"]["scope_sha256"]="f"*64
    elif mutation=="wrong_tax":b["balance_query"]["tax"]="11"
    elif mutation=="wrong_establishment":b["balance_query"]["establishment"]=False
    elif mutation=="stale_uses":b["uses_query"]["query_through"]="2027-01-03"
    elif mutation=="truncated_origin":b["balance_query"]["query_from"]="2026-11-01"
    elif mutation=="truncated_end":b["balance_query"]["query_through"]="2026-11-01"
    elif mutation=="truncated_uses":b["uses_query"]["query_from"]="2026-11-02"
    elif mutation=="reuse_ret_query":
        spec=c["deductions"]["source_ret"]["review"]
        b["uses_query"]["evidence"]=json.loads((src/spec["name"]).read_bytes())["query_evidence"]
    if c["current_balances"] is not None:c["current_balances"]=save(src,"changed-sct.json",b)
    r=run(f,h);safe(r);assert r["stage"]!="documentary_triage" and "previous_filing_reported_only" not in r,r


def test_history_missing_and_unfiled_gate(tmp_path,monkeypatch):
    f,h,b=setup(tmp_path,monkeypatch)
    f[3]["prior_history"]=None
    r=run(f,h);safe(r);assert r["stage"]=="accepted_prior_history"
    f[3]["unfiled"]["status"]="already_filed"
    r=run(f,h);safe(r);assert r["stage"]=="technical_candidate"


def test_request_and_open_month_hold(tmp_path,monkeypatch):
    f,h,b=setup(tmp_path,monkeypatch)
    r=run(f,h,alter=lambda req:req.update(technical_request_sha256="f"*64));safe(r);assert r["stage"]=="request"
    r=run(f,h,today=date(2026,12,28));safe(r);assert r["stage"]!="documentary_triage"


def test_mutation_after_nested_read_holds(tmp_path,monkeypatch):
    from am_hub_fiscal_iva_acquired_intake import _Pins
    f,h,b=setup(tmp_path,monkeypatch)
    read=_Pins.read
    def mutate(self,folder,spec,**kw):
        raw=read(self,folder,spec,**kw)
        if spec["name"]=="uses-query.txt":
            (Path(folder)/spec["name"]).write_bytes(b"changed")
        return raw
    monkeypatch.setattr(_Pins,"read",mutate)
    r=run(f,h);safe(r);assert r["stage"]=="technical_candidate" and "deduction_triage" not in r,r
    assert r["technical_stage"]=="acquired_current_sources"
