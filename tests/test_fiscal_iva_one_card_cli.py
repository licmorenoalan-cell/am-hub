"""Synthetic one-card operator CLI, exact existing validators; no customer records."""
from pathlib import Path
from copy import deepcopy
from datetime import date,datetime
import json
import subprocess
import sys

import pytest
from scripts import fiscal_review_iva_one_card as cli
from test_fiscal_iva_documentary_lifecycle import fixture,archive
from test_fiscal_iva_typed_technical import encode,pin,TODAY,OWNER,OTHER,CLIENT,FICHA,save
from test_fiscal_recovered_subset import REF


def packet(f,*,arc=None,recurrence=True):
    case,src,_,cap,rec=f
    payload=dict(format=cli.FORMAT,scope_sha256=cap["scope_sha256"],
        capture=save(case,"capture-v2.json",encode(cap)),
        recurrence=save(src,"recurrence.json",encode(rec)) if recurrence else None,
        drive=None,archive=save(case,"archive-index.json",encode(arc[1])) if arc else None)
    save(case,cli.NAME,encode(payload))
    return payload


def run(f,*,arc=None,today=TODAY,source=True,history=None):
    return cli.review_one_card(f[0],policy_dir=f[2],source_dir=f[1] if source else None,
        archive_dir=arc[0] if arc else None,today=today,history_dir=history)


def safe(out):
    assert out["disposition"]=="HOLD" and out["external_actions"]==0
    assert not any(v for k,v in out.items() if k.endswith("_allowed") or k.endswith("_authorized") or k.endswith("_verified"))
    raw=json.dumps(out,ensure_ascii=False)
    assert not any(v in raw for v in (OWNER,OTHER,CLIENT,FICHA,REF,"SYNTHETIC","31.50","57.75",
                                    "capture-v2.json","recurrence.json","@example.test","sha256","/private/"))


def test_cli_end_to_end_technical_private_folder_no_amounts(tmp_path,monkeypatch,capsys):
    f=fixture(tmp_path,monkeypatch);packet(f)
    original=cli.review_one_card
    monkeypatch.setattr(cli,"review_one_card",lambda *a,**kw:original(*a,**kw,today=TODAY))
    before={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}
    assert cli.main(["--private-case-dir",str(f[0]),"--source-dir",str(f[1]),"--drive-policy-dir",str(f[2])])==2
    output=capsys.readouterr();r=json.loads(output.out);safe(r)
    assert r["checkpoint"]=="technical_complete" and r["technical_candidates_documentary_only"]
    assert r["inventory_rows"]==3 and set(r["missing_documentary_roles"])=={"source_ret","source_perc","prior_history","current_balances"}
    assert before=={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}


def test_already_filed_does_not_read_disappeared_sources(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);arc=archive(f,mail="sent")
    f[3]["unfiled"]["status"]="already_filed";packet(f,arc=arc)
    # Prior preparation reference remains in outer index but is not read.
    for p in f[1].iterdir():
        if p.is_file():p.unlink()
    f[1].rmdir()
    r=run(f,arc=arc);safe(r)
    assert r["checkpoint"]=="archived_documentary_only" and r["do_not_repeat_filing"]
    assert r["preparation_refs_ignored_for_already_filed"] and r["archived_original_pair_matched"]
    assert r["archived_payment_receipt_matched"] and r["prior_notice_attachment_observed"]
    assert "source_checklist" not in r and r==run(f,arc=arc,source=False)


def test_missing_required_and_optional_inputs(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);packet(f,recurrence=False)
    r=run(f);safe(r);assert r["checkpoint"]=="technical_missing"
    assert run(f,source=False)["checkpoint"]=="source_dir"
    f[3]["sources"]["compras_raw"]=None;packet(f)
    r=run(f);safe(r);assert "compras_raw" in r["missing_documentary_roles"] and not r["technical_candidates_documentary_only"]
    f[3]["unfiled"]["status"]="already_filed";packet(f,recurrence=False)
    r=run(f,source=False);safe(r);assert r["checkpoint"]=="archive_missing" and r["do_not_repeat_filing"]


@pytest.mark.parametrize("bad",["scope","stale","reused_outer_ref","reused_capture_evidence","changed_capture","changed_recurrence",
                               "other_owner","conflicting_archive","private_permissions","duplicate_keys","missing_observation"])
def test_invalid_inputs_hold_without_private_output(tmp_path,monkeypatch,bad):
    f=fixture(tmp_path,monkeypatch);arc=None
    if bad=="other_owner":f[4]["scope"]["owner"]=OTHER
    if bad=="conflicting_archive":arc=archive(f)
    obj=packet(f,arc=arc)
    if bad=="scope":obj["scope_sha256"]="a"*64
    elif bad=="reused_outer_ref":obj["recurrence"]=obj["capture"]
    elif bad=="reused_capture_evidence":obj["recurrence"]=f[3]["unfiled"]["review"]
    if bad in ("scope","reused_outer_ref","reused_capture_evidence"):save(f[0],cli.NAME,encode(obj))
    if bad=="changed_capture":(f[0]/obj["capture"]["name"]).write_bytes(b"SYNTHETIC altered")
    elif bad=="changed_recurrence":(f[1]/obj["recurrence"]["name"]).write_bytes(b"SYNTHETIC altered")
    elif bad=="private_permissions":(f[0]/cli.NAME).chmod(0o644)
    elif bad=="duplicate_keys":save(f[0],cli.NAME,b'{"format":"A","format":"B"}')
    elif bad=="missing_observation":(f[0]/f[3]["unfiled"]["review"]["name"]).unlink()
    r=run(f,arc=arc,today=date(2027,1,5) if bad=="stale" else TODAY);safe(r)
    assert r["checkpoint"]!="technical_complete" and not r.get("technical_candidates_documentary_only")
    assert not r.get("archived_original_pair_matched")


def test_uncertain_never_reads_preparation(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="uncertain";p=packet(f)
    (f[1]/p["recurrence"]["name"]).unlink()
    r=run(f);safe(r);assert r["checkpoint"]=="uncertain" and r["filing_observation"]=="uncertain"


def test_archive_mismatch_retains_duplicate_signal(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);arc=archive(f);f[3]["unfiled"]["status"]="already_filed"
    p=packet(f,arc=arc);(f[0]/p["archive"]["name"]).write_bytes(b"SYNTHETIC altered")
    r=run(f,arc=arc);safe(r);assert r["checkpoint"]=="archive" and r["do_not_repeat_filing"]


def test_cli_real_process_invalid_packet_no_traceback(tmp_path):
    folder=tmp_path.resolve();folder.chmod(0o700)
    save(folder,cli.NAME,b'{"format":"unverified"}')
    p=subprocess.run([sys.executable,"-m","scripts.fiscal_review_iva_one_card","--private-case-dir",str(folder),
                      "--drive-policy-dir",str(folder)],cwd=Path(__file__).resolve().parents[1],text=True,capture_output=True)
    assert p.returncode==2 and "Traceback" not in p.stderr
    r=json.loads(p.stdout);safe(r);assert r["checkpoint"]=="packet" and str(folder) not in p.stdout


def test_cli_suppresses_dependency_diagnostics(tmp_path,monkeypatch,capsys):
    import logging
    original=cli.review_one_card
    f=fixture(tmp_path,monkeypatch);packet(f)
    def noisy(*args,**kw):
        print("SYNTHETIC PRIVATE amount diagnostic")
        print("SYNTHETIC PRIVATE malformed document",file=sys.stderr)
        logging.error("SYNTHETIC PRIVATE log")
        return original(*args,**kw,today=TODAY)
    monkeypatch.setattr(cli,"review_one_card",noisy)
    previous=logging.root.manager.disable
    assert cli.main(["--private-case-dir",str(f[0]),"--source-dir",str(f[1]),"--drive-policy-dir",str(f[2])])==2
    out=capsys.readouterr();assert not out.err and "SYNTHETIC PRIVATE" not in out.out and logging.root.manager.disable==previous
    r=json.loads(out.out);safe(r);assert r["checkpoint"]=="technical_complete"

def triage_fixture(tmp_path,monkeypatch):
    from test_fiscal_iva_current_triage import setup
    from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
    monkeypatch.setattr("am_hub_fiscal_iva_documentary_lifecycle.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    return setup(tmp_path,monkeypatch)


def test_current_triage_runs_automatically_exact_same_evidence(tmp_path,monkeypatch,capsys):
    f,h,_=triage_fixture(tmp_path,monkeypatch);packet(f)
    before={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}
    original=cli.review_one_card
    monkeypatch.setattr(cli,"review_one_card",lambda *a,**kw:original(*a,**kw,today=TODAY))
    assert cli.main(["--private-case-dir",str(f[0]),"--source-dir",str(f[1]),"--drive-policy-dir",str(f[2]),"--history-dir",str(h)])==2
    output=capsys.readouterr();r=json.loads(output.out);safe(r)
    assert r["checkpoint"]=="technical_complete" and r["current_triage_checkpoint"]=="documentary_triage",r
    assert r["current_triage_documentary_only"] and r["technical_candidates_documentary_only"]
    assert r["current_prior_period_count"]==5
    a=r["current_deduction_exception_counts"]
    assert a["source_ret"]["candidate_prior_certificate_rows"]==1
    assert a["source_perc"]["reversal_rows"]==1
    assert r["current_sct_query_coverage"]["uses_query"]=="no_rows_observed"
    assert not any(v in output.out for v in ("14.50","50.25","48.00","66895.50","63.25","observed_documentary_amounts_only","previous_filing_reported_only"))
    assert before=={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}


@pytest.mark.parametrize("missing,expected",[
    ("prior_history","accepted_prior_history"),
    ("source_ret","current_deduction_queries"),
    ("source_perc","current_deduction_queries"),
    ("current_balances","current_sct_queries"),
])
def test_missing_triage_prerequisite_short_circuits_without_revalidation(tmp_path,monkeypatch,missing,expected):
    f,h,_=triage_fixture(tmp_path,monkeypatch)
    if missing in ("source_ret","source_perc"):f[3]["deductions"][missing]=None
    else:f[3][missing]=None
    packet(f)
    monkeypatch.setattr(cli,"review_current_triage",lambda *a,**kw:pytest.fail("unnecessary expensive triage"))
    r=run(f,history=h);safe(r)
    assert r["checkpoint"]=="technical_complete" and r["current_triage_checkpoint"]==expected
    assert not r["current_triage_documentary_only"] and "current_deduction_exception_counts" not in r


@pytest.mark.parametrize("status",["already_filed","uncertain","technical_incomplete"])
def test_triage_not_called_for_other_lifecycle_routes(tmp_path,monkeypatch,status):
    f,h,_=triage_fixture(tmp_path,monkeypatch)
    if status=="technical_incomplete":packet(f,recurrence=False)
    else:
        f[3]["unfiled"]["status"]=status
        packet(f)
    monkeypatch.setattr(cli,"review_current_triage",lambda *a,**kw:pytest.fail("triage not allowed"))
    r=run(f,history=h);safe(r)
    assert "current_triage_checkpoint" not in r


def test_changed_outer_packet_during_triage_clears_positive_report(tmp_path,monkeypatch):
    f,h,_=triage_fixture(tmp_path,monkeypatch);packet(f)
    original=cli.review_current_triage
    def changed(*a,**kw):
        r=original(*a,**kw)
        assert r["stage"]=="documentary_triage"
        (f[0]/cli.NAME).write_bytes(b"SYNTHETIC altered")
        return r
    monkeypatch.setattr(cli,"review_current_triage",changed)
    r=run(f,history=h);safe(r);assert r["checkpoint"]=="input_recheck"
    assert "current_triage_checkpoint" not in r and not r.get("technical_candidates_documentary_only")


def test_changed_nested_query_during_triage_clears_positive_report(tmp_path,monkeypatch):
    import am_hub_fiscal_iva_current_triage as triage
    f,h,_=triage_fixture(tmp_path,monkeypatch);packet(f)
    original=triage.review_sct
    def changed(*args,**kw):
        r=original(*args,**kw)
        (f[1]/"uses-query.txt").write_bytes(b"SYNTHETIC altered")
        return r
    # Mutate specifically during the final triage read. Earlier intake
    # now verifies the same independent query and has its own recheck.
    monkeypatch.setattr(triage,"review_sct",changed)
    r=run(f,history=h);safe(r)
    assert r["checkpoint"]=="input_recheck" and "current_triage_checkpoint" not in r


def test_outer_reserved_pin_cannot_be_inner_evidence(tmp_path,monkeypatch):
    from am_hub_fiscal_iva_current_triage import review_current_triage
    from am_hub_fiscal_iva_typed_technical import FORMAT as TECH
    f,h,b=triage_fixture(tmp_path,monkeypatch)
    case,src,pol,c,p=f
    cb,rb=encode(c),encode(p)
    tech=encode(dict(format=TECH,capture_sha256=pin(cb),recurrence_sha256=pin(rb),drive_manifest_sha256=None))
    req=encode(dict(format=cli.TRIAGE,technical_request_sha256=pin(tech),capture_sha256=pin(cb),recurrence_sha256=pin(rb)))
    r=review_current_triage(case,src,pol,h,req,tech,cb,rb,today=TODAY,
          _reserved_outer_pins=(b["uses_query"]["evidence"]["sha256"],))
    assert r["stage"]!="documentary_triage" and "deduction_triage" not in r

@pytest.mark.parametrize("coverage",["partial","no_rows_observed"])
def test_partial_or_no_rows_is_not_complete_triage(tmp_path,monkeypatch,coverage):
    f,h,_=triage_fixture(tmp_path,monkeypatch)
    item=f[3]["deductions"]["source_perc"]
    item["coverage"]=coverage
    if coverage=="no_rows_observed":item["file"]=None
    packet(f)
    monkeypatch.setattr(cli,"review_current_triage",lambda *a,**kw:pytest.fail("incomplete source"))
    r=run(f,history=h);safe(r)
    assert r["current_triage_checkpoint"]=="current_deduction_queries"
    assert not r["current_triage_documentary_only"]


def test_unknown_triage_result_never_echoes_private_data():
    r=cli._triage_summary(dict(stage="SYNTHETIC raw secret",reason="SYNTHETIC amount"))
    assert r["current_triage_checkpoint"]=="request" and "SYNTHETIC" not in str(r)
    r=cli._triage_summary(dict(stage="documentary_triage",disposition_detail="review_current_exceptions_only",
        disposition="HOLD",calculation="HOLD",external_actions=0,eligibility_verified=True,
        deduction_triage={"source_ret":{"amount":"PRIVATE"}}))
    assert not r["current_triage_documentary_only"] and "PRIVATE" not in str(r)


def explicit_files(f,*,arc=None,recurrence=True):
    """Choose filenames without constructing a top-level manifest."""
    case,src,_,cap,rec=f
    save(case,"capture-selected.json",encode(cap))
    if recurrence:save(src,"recurrence-selected.json",encode(rec))
    if arc:save(case,"archive-selected.json",encode(arc[1]))
    return dict(capture_name="capture-selected.json",
                recurrence_name="recurrence-selected.json" if recurrence else None,
                archive_index_name="archive-selected.json" if arc else None)


def explicit_run(f,*,arc=None,source=True,history=None,today=TODAY,**selected):
    return cli.review_one_card(f[0],policy_dir=f[2],source_dir=f[1] if source else None,
        archive_dir=arc[0] if arc else None,history_dir=history,today=today,**selected)


def test_explicit_cli_same_complete_triage_without_index(tmp_path,monkeypatch,capsys):
    f,h,_=triage_fixture(tmp_path,monkeypatch)
    chosen=explicit_files(f)
    before={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}
    original=cli.review_one_card
    monkeypatch.setattr(cli,"review_one_card",lambda *a,**kw:original(*a,**kw,today=TODAY))
    assert cli.main(["--private-case-dir",str(f[0]),"--source-dir",str(f[1]),"--drive-policy-dir",str(f[2]),
        "--history-dir",str(h),"--capture-name",chosen["capture_name"],"--recurrence-name",chosen["recurrence_name"]])==2
    captured=capsys.readouterr();r=json.loads(captured.out);safe(r)
    assert r["current_triage_checkpoint"]=="documentary_triage" and r["technical_candidates_documentary_only"],r
    assert "capture-selected" not in captured.out and "recurrence-selected" not in captured.out
    assert not (f[0]/cli.NAME).exists()
    assert before=={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}
    monkeypatch.setattr(cli,"review_one_card",original)
    packet(f);assert r==run(f,history=h)


def test_explicit_does_not_overwrite_or_fallback_to_existing_index(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);selected=explicit_files(f)
    old=save(f[0],cli.NAME,b'{"format":"invalid old index"}')
    r=explicit_run(f,**selected);safe(r);assert r["checkpoint"]=="technical_complete"
    assert pin((f[0]/cli.NAME).read_bytes())==old["sha256"]
    selected["capture_name"]="nonexistent.json"
    r=explicit_run(f,**selected);safe(r);assert r["checkpoint"]=="capture"
    assert pin((f[0]/cli.NAME).read_bytes())==old["sha256"]


def test_explicit_already_filed_never_opens_preparation(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);arc=archive(f,mail="sent")
    f[3]["unfiled"]["status"]="already_filed"
    selected=explicit_files(f,arc=arc,recurrence=False)
    selected.update(recurrence_name="not-there.json",drive_manifest_name="not-there-drive.json")
    for p in f[1].iterdir():
        if p.is_file():p.unlink()
    f[1].rmdir()
    r=explicit_run(f,arc=arc,source=False,**selected);safe(r)
    assert r["checkpoint"]=="archived_documentary_only" and r["do_not_repeat_filing"]
    assert r["preparation_refs_ignored_for_already_filed"]
    assert r["archived_original_pair_matched"] and r["prior_notice_attachment_observed"]
    assert "current_triage_checkpoint" not in r and not (f[0]/cli.NAME).exists()


@pytest.mark.parametrize("kind",["uncertain","stale","open_period","wrong_scope","contradictory_archive"])
def test_explicit_branch_gate_before_any_optional_file_read(tmp_path,monkeypatch,kind):
    f=fixture(tmp_path,monkeypatch)
    if kind=="uncertain":f[3]["unfiled"]["status"]="uncertain"
    elif kind=="wrong_scope":f[3]["scope_sha256"]="f"*64
    selected=explicit_files(f,recurrence=False)
    selected.update(recurrence_name="missing-rec.json",drive_manifest_name="missing-drive.json")
    if kind=="contradictory_archive":selected["archive_index_name"]="missing-archive.json"
    before=cli._selected_json
    def only_capture(folder,name,**kw):
        assert name=="capture-selected.json"
        return before(folder,name,**kw)
    monkeypatch.setattr(cli,"_selected_json",only_capture)
    r=explicit_run(f,today=date(2027,1,5) if kind=="stale" else date(2026,12,28) if kind=="open_period" else TODAY,**selected)
    safe(r)
    expected={"uncertain":"uncertain","stale":"capture_manifest","open_period":"capture_manifest",
              "wrong_scope":"capture","contradictory_archive":"contradictory_archive"}
    assert r["checkpoint"]==expected[kind],r
    assert not (f[0]/cli.NAME).exists()


def test_explicit_recurrence_pin_changed_between_selection_and_existing_reader(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);selected=explicit_files(f)
    original=cli._selected_json
    def changed(folder,name,**kw):
        result=original(folder,name,**kw)
        if name==selected["recurrence_name"]:(Path(folder)/name).write_bytes(b"SYNTHETIC changed")
        return result
    monkeypatch.setattr(cli,"_selected_json",changed)
    r=explicit_run(f,**selected);safe(r)
    assert r["checkpoint"]=="recurrence" and not r.get("technical_candidates_documentary_only")
    assert not (f[0]/cli.NAME).exists()


@pytest.mark.parametrize("kind",["traversal","world_readable","reused_review_bytes","missing_capture","optional_without_capture"])
def test_explicit_selection_refuses_invalid_private_references(tmp_path,monkeypatch,kind):
    f=fixture(tmp_path,monkeypatch);selected=explicit_files(f)
    if kind=="traversal":selected["capture_name"]="../escape.json"
    elif kind=="world_readable":(f[0]/selected["capture_name"]).chmod(0o644)
    elif kind=="reused_review_bytes":
        raw=(f[0]/f[3]["unfiled"]["review"]["name"]).read_bytes()
        save(f[1],selected["recurrence_name"],raw)
    elif kind=="missing_capture":selected["capture_name"]="missing.json"
    else:selected["capture_name"]=None
    r=explicit_run(f,**selected);safe(r)
    assert r["checkpoint"]!="technical_complete" and not r.get("technical_candidates_documentary_only")
    assert not (f[0]/cli.NAME).exists()


def test_explicit_missing_required_recurrence_no_hashes_in_output(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);selected=explicit_files(f,recurrence=False)
    r=explicit_run(f,**selected);safe(r)
    assert r["checkpoint"]=="technical_missing" and not (f[0]/cli.NAME).exists()


def test_archived_sct_context_and_position_are_redacted(tmp_path,monkeypatch):
    from test_fiscal_iva_documentary_lifecycle import archive_credit_sct
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    a=archive_credit_sct(f);packet(f,arc=a,recurrence=False)
    r=run(f,arc=a,source=False);safe(r)
    assert r["archived_original_pair_matched"] and r["archived_sct_context_matched"]
    assert r["archived_declared_position"]=="reported_credit"
    assert "saldos vigentes" in r["archived_next_review"]
    assert not any(x in json.dumps(r) for x in ("9999999990","66895.50","63.25"))


@pytest.mark.parametrize("paid,zero,expected",[(True,False,"imputación vigente"),(False,False,"deuda"),(False,True,"saldos vigentes")])
def test_archive_next_review_distinguishes_position_receipt_and_zero(tmp_path,monkeypatch,paid,zero,expected):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    a=archive(f,paid=paid,zero=zero,vep=not zero)
    packet(f,arc=a,recurrence=False);r=run(f,arc=a,source=False);safe(r)
    assert expected in r["archived_next_review"],r
    assert r["archived_declared_position"]==("zero_final_payable" if zero else "positive_payable")


def test_legacy_observation_handoff_marks_exact_query_pending(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);packet(f,recurrence=False)
    r=run(f);safe(r);assert r["checkpoint"]=="technical_missing"
    h=r["operator_review_handoff"]
    assert h["requirements"][0]["role"]=="unfiled_observation"
    assert h["requirements"][0]["status"]=="legacy_observation" and "unfiled_observation" in h["pending_documentary_roles"]
    assert h["scope_state"]=="reviewed_local_projection_not_live_authority"
