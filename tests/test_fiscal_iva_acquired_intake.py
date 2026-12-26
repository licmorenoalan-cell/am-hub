from copy import deepcopy
from datetime import date
from hashlib import sha256
import io
import json
import sys
from types import SimpleNamespace

import pytest

from am_hub_fiscal_iva_acquired_intake import FORMAT,review_acquired_intake,_encode
from am_hub_fiscal_iva_acquisition_plan import FORMAT as PLAN_FORMAT
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from am_hub_fiscal_iva_prepare import encode
from am_hub_fiscal_drive_purchases import POLICY_NAME
from test_fiscal_iva_readiness_rehearsal import setup as setup_prepared
from test_fiscal_iva_recurrence import save,TODAY,CURRENT,OWNER,OTHER,CLIENT,FICHA
from test_fiscal_iva_deduction_replay import xlsx,row
from test_fiscal_iva_prior_history import packet as prior_packet


def setup(tmp_path,monkeypatch,*,policy="official_only",rule=True):
    f=setup_prepared(tmp_path,monkeypatch,policy=policy,rule=rule)
    # Exact production reader with explicit fixture-only scope substitution,
    # already used by the existing preparation tests. No flag or runtime
    # bypass is present in the intake.
    for module in ("am_hub_fiscal_iva_acquisition_plan","am_hub_fiscal_iva_acquired_intake"):
        monkeypatch.setattr(module+".decode_prefiling_scope",lambda raw:decode_prefiling_scope(raw,fixture=True))
    case=f["case"];src=f["sources"];pol=f["policy"]
    plan=dict(format=PLAN_FORMAT,scope_sha256=f["m"]["scope_sha256"],
              policy_sha256=sha256((pol/POLICY_NAME).read_bytes()).hexdigest())
    sale=json.loads((src/f["q"]["sale_packet"]["name"]).read_bytes())
    def review(name):
        return save(src,name+"-review.txt",("synthetic observed scope "+name).encode())
    dates={"Fecha Ret./Perc.":"01/12/2026","Fecha Comprobante":"01/12/2026","Fecha Ingreso":"02/12/2026"}
    deduct=dict(source_ret=dict(coverage="complete",file=save(src,"ret.xlsx",
                       xlsx([row("0000000001",10.25,kind="ret",**dates)])),review=review("ret")),
                source_perc=dict(coverage="complete",file=save(src,"perc.xlsx",
                       xlsx([row("1",20.25,**dates)])),review=review("perc")))
    f["capture"]=dict(format=FORMAT,plan=save(case,"reviewed-plan.json",plan),scope_sha256=plan["scope_sha256"],
        period=CURRENT,observed_on=TODAY.isoformat(),
        unfiled=dict(status="unfiled_observed",review=save(case,"unfiled-review.txt",b"synthetic exact unfiled observation")),
        profile=sale["profile"],sources={k:dict(coverage="complete",file=v,review=review(k)) for k,v in sale["sources"].items()},
        deductions=deduct,prior_history=None,current_balances=save(src,"sct-review.txt",b"synthetic balance document, no verified availability"),
        prepare_request=save(src,"prepare-request.json",f["q"]))
    return f


def run(f,**kw):
    kw.setdefault("today",TODAY)
    return review_acquired_intake(f["case"],f["sources"],f["policy"],encode(f["capture"]),**kw)


def safe(r):
    assert r["calculation"]=="HOLD" and r["external_actions"]==0
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified"))
    s=json.dumps(r,default=str)
    assert not any(x in s for x in (OWNER,OTHER,CLIENT,FICHA,"synthetic balance document","prepare-request.json"))


def test_acquired_originals_build_existing_manifest_and_prepare_without_writes(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    def snapshots():
        return {str(p.relative_to(tmp_path)):sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*") if p.is_file()}
    before=snapshots()
    r=run(f,include_private_audit=True)
    assert r["disposition"]=="acquired_documentary_review_only",r
    assert r["prefiling_state"]=="pending_explicit_classifications" and r["initial_missing_classifications"]==2
    assert r["preparation_state"]=="prepared_classifications_only" and r["preparation_exceptions"]==0,r
    assert r["purchase_source_gate"]=="official_only_explicit"
    assert r["deduction_source_rows"]=={"source_ret":1,"source_perc":1}
    assert r["source_states"]["current_balances"].endswith("independent_availability_unverified")
    assert r["source_states"]["prior_history"]=="missing"
    a=r["private_audit"];assert r["private_audit_sha256"]==sha256(_encode(a)).hexdigest()
    assert a["prefiling_manifest"]["classifications"]==[]
    assert a["prepared_private_lineage"]["prefiling_patch"]["structural_prefiling_review"]["classification_review_state"]=="structural_review_only"
    assert snapshots()==before and r==run(f,include_private_audit=True)
    normal=run(f);safe(normal);assert "private_audit" not in normal


def test_no_prepare_request_returns_existing_prefiling_manifest_no_classification(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch);f["capture"]["prepare_request"]=None
    r=run(f,include_private_audit=True)
    assert r["preparation_state"]=="not_requested" and r["initial_missing_classifications"]==2
    assert r["private_audit"]["prefiling_manifest"]["classifications"]==[]
    assert r["private_audit"]["prepared_private_lineage"] is None


@pytest.mark.parametrize("status",["already_filed","uncertain"])
def test_first_gate_stops_even_with_other_missing_or_bad_files(tmp_path,monkeypatch,status):
    f=setup(tmp_path,monkeypatch);f["capture"]["unfiled"]["status"]=status
    (f["sources"]/f["capture"]["sources"]["ventas_raw"]["file"]["name"]).unlink()
    r=run(f);safe(r)
    assert r["stage"]=="unfiled_gate" and r["reported_status"]==status
    assert "source_states" not in r


@pytest.mark.parametrize("bad,stage",[
    ("open_period","capture_manifest"),("wrong_scope","plan_scope"),("stale_observation","capture_manifest"),
    ("bad_source_pin","current_sources"),("renamed_other_layout","prefiling_review"),
    ("reused_review","current_sources"),("wrong_prior_owner","prior_history")])
def test_mismatched_inputs_hold_no_partial_amount_or_audit(tmp_path,monkeypatch,bad,stage):
    f=setup(tmp_path,monkeypatch)
    if bad=="open_period":kw={"today":date(2026,12,26)}
    else:kw={}
    if bad=="wrong_scope":f["capture"]["scope_sha256"]="a"*64
    elif bad=="stale_observation":f["capture"]["observed_on"]="2026-12-25"
    elif bad=="bad_source_pin":f["capture"]["sources"]["ventas_raw"]["file"]["sha256"]="f"*64
    elif bad=="renamed_other_layout":
        f["capture"]["sources"]["ventas_raw"]["file"]=save(f["sources"],"misleading.zip",b"synthetic not original ZIP")
    elif bad=="reused_review":f["capture"]["sources"]["ventas_raw"]["review"]=f["capture"]["unfiled"]["review"]
    elif bad=="wrong_prior_owner":
        h=tmp_path/"history";h.mkdir(mode=0o700);f["capture"]["prior_history"]=save(h,"prior.json",
              dict(owner_cuit=OTHER,target_period=CURRENT));kw["history_dir"]=h
    r=run(f,**kw);safe(r)
    assert r["disposition"]=="HOLD" and r["stage"]==stage,r
    assert "private_audit" not in r and "candidate_totals_ars" not in r


def test_partial_capture_and_no_rows_never_default_to_zero(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch);f["capture"]["sources"]["ventas_raw"]=None
    f["capture"]["deductions"]["source_perc"].update(coverage="no_rows_observed",file=None)
    r=run(f);safe(r)
    assert r["prefiling_state"]=="awaiting_exact_current_sources"
    assert r["preparation_state"]=="awaiting_complete_current_sources"
    assert r["source_states"]["source_perc"]=="no_rows_not_zero"
    assert "source_perc" not in r["deduction_source_rows"]


def test_missing_drive_and_invalid_deduction_do_not_move_action_flags(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch,policy="drive")
    f["capture"]["deductions"]["source_ret"]["file"]=save(f["sources"],"unknown_ret.xlsx",b"synthetic unknown layout")
    r=run(f);safe(r)
    assert r["purchase_source_gate"]=="HOLD_purchase_source_exceptions"
    assert r["source_states"]["source_ret"]=="unsupported_or_unverified_inventory"
    assert r["preparation_state"]=="prepared_with_exceptions"


def test_prior_history_existing_reader_and_current_availability_still_separate(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    h=tmp_path/"history";h.mkdir(mode=0o700)
    _,m=prior_packet(h);f["capture"]["prior_history"]=save(h,"prior.json",m)
    r=run(f,history_dir=h,include_private_audit=True)
    assert r["disposition"]=="acquired_documentary_review_only",r
    prior=r["private_audit"]["prior_history_documentary_review"]
    assert not prior["future_deductions_ready"] and prior["disposition"]!="source_or_scope_unverified"
    assert not r["prior_applied_usage_verified"] and not r["independent_availability_verified"]


def test_cli_default_aggregate_no_private_manifest(tmp_path,monkeypatch,capsys):
    f=setup(tmp_path,monkeypatch)
    from scripts.fiscal_review_iva_acquired import main
    # CLI normally derives the actual Argentina date. Inject the closed
    # synthetic cut into only this test, not the production CLI.
    from am_hub_fiscal_iva_acquired_intake import review_acquired_intake as real
    monkeypatch.setattr("scripts.fiscal_review_iva_acquired.review_acquired_intake",
                        lambda *a,**kw:real(*a,today=TODAY,**kw))
    monkeypatch.setattr(sys,"argv",["fiscal_review_iva_acquired","--private-case-dir",str(f["case"]),
       "--source-dir",str(f["sources"]),"--drive-policy-dir",str(f["policy"])])
    monkeypatch.setattr(sys,"stdin",SimpleNamespace(buffer=io.BytesIO(encode(f["capture"]))))
    assert main()==0
    r=json.loads(capsys.readouterr().out);safe(r);assert "private_audit" not in r


def test_open_month_with_same_observation_date_stops_before_sources(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch);f["capture"]["observed_on"]="2026-12-26"
    r=run(f,today=date(2026,12,26));safe(r)
    assert r["stage"]=="plan_scope" and r["plan_state"]=="period_open"


def test_mutation_after_prepare_never_emits_audit(tmp_path,monkeypatch):
    import am_hub_fiscal_iva_acquired_intake as module
    f=setup(tmp_path,monkeypatch);original=module.prepare_iva
    def prepare_then_change(*args,**kwargs):
        out=original(*args,**kwargs)
        assert out["disposition"]=="prepared_classifications_only"
        (f["sources"]/f["capture"]["sources"]["ventas_raw"]["file"]["name"]).write_bytes(b"SYNTHETIC MUTATED")
        return out
    monkeypatch.setattr(module,"prepare_iva",prepare_then_change)
    r=run(f,include_private_audit=True);safe(r)
    assert r["stage"]=="final_scope_and_policy" and r["disposition"]=="HOLD"
    assert "private_audit" not in r
