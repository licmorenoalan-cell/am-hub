"""Selection-mode end-to-end and gate regressions; all records are synthetic."""
from datetime import date
import json
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import fiscal_review_iva_one_card as cli
from am_hub_fiscal_iva_capture_selection import FORMAT, assemble_selected_capture
from am_hub_fiscal_iva_presentation_observation import FORMAT as OBSERVATION
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from am_hub_fiscal_iva_acquired_intake import review_acquired_intake
from test_fiscal_iva_documentary_lifecycle import fixture, archive
from test_fiscal_iva_typed_technical import setup, XLSX, encode, pin, TODAY, CURRENT, OWNER, OTHER, save
from test_fiscal_iva_one_card_cli import safe, triage_fixture

NAME = "synthetic-selection.json"
OBS_NAME = "synthetic-filing-review.json"
PROOF_NAME = "synthetic-filing-query.txt"
REC_NAME = "synthetic-recurrence.json"


def patch_scope(monkeypatch):
    monkeypatch.setattr("am_hub_fiscal_iva_capture_selection.decode_prefiling_scope",
                        lambda raw: decode_prefiling_scope(raw, fixture=True))


def names(f, monkeypatch, *, status="unfiled_observed", rec=True):
    patch_scope(monkeypatch)
    case, src, policy, cap, recurrence = f
    obs = dict(format=OBSERVATION, source="Portal IVA / DDJJ presentadas", owner=OWNER,
        period=CURRENT, scope_sha256=cap["scope_sha256"], observed_on=TODAY.isoformat(),
        status=status, query_evidence=save(case, PROOF_NAME, b"SYNTHETIC retained exact portal query"))
    save(case, OBS_NAME, obs)
    def name(ref):
        return None if ref is None else ref["name"]
    selection = dict(format=FORMAT, plan=name(cap["plan"]), unfiled_review=OBS_NAME,
        profile=name(cap["profile"]),
        sources={role: None if v is None else {k:name(v[k]) for k in ("file","review","query_evidence")}
                 for role,v in cap["sources"].items()},
        deductions={role: None if v is None else dict(coverage=v["coverage"],file=name(v["file"]),review=name(v["review"]))
                    for role,v in cap["deductions"].items()},
        prior_history=name(cap["prior_history"]), current_balances=name(cap["current_balances"]))
    save(case, NAME, selection)
    if rec:
        save(src, REC_NAME, recurrence)
    return selection, obs


def run(f, *, today=TODAY, source=True, history=None, recurrence=REC_NAME, archive_dir=None, archive_name=None, **kwargs):
    return cli.review_one_card(f[0], policy_dir=f[2], source_dir=f[1] if source else None,
        history_dir=history, today=today, capture_selection_name=NAME,
        recurrence_name=recurrence, archive_dir=archive_dir, archive_index_name=archive_name, **kwargs)


def snapshot(folder):
    return {str(p):pin(p.read_bytes()) for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("complete_triage",[False,True])
def test_actual_cli_assembles_and_reuses_existing_readers_without_writes(tmp_path,monkeypatch,capsys,complete_triage):
    if complete_triage:
        f,h,_=triage_fixture(tmp_path,monkeypatch)
    else:
        f=fixture(tmp_path,monkeypatch);h=None
    selection,obs=names(f,monkeypatch)
    # The selection contains names, not hashes or tax facts.
    assert "sha256" not in json.dumps(selection)
    # An old invalid index/capture must not be read, repaired, or replaced.
    save(f[0],cli.NAME,b"ignored old index")
    save(f[0],"capture-v2.json",b"ignored old capture")
    before=snapshot(tmp_path)
    original=cli.review_one_card
    monkeypatch.setattr(cli,"review_one_card",lambda *a,**kw:original(*a,**kw,today=TODAY))
    args=["--private-case-dir",str(f[0]),"--drive-policy-dir",str(f[2]),"--source-dir",str(f[1]),
          "--capture-selection-name",NAME,"--recurrence-name",REC_NAME]
    if h is not None:args+=["--history-dir",str(h)]
    assert cli.main(args)==2
    out=capsys.readouterr();r=json.loads(out.out);safe(r)
    assert not out.err and r["checkpoint"]=="technical_complete",r
    assert r["technical_candidates_documentary_only"] and r["inventory_rows"]==3
    assert r["current_triage_documentary_only"] == complete_triage
    if complete_triage:assert r["current_triage_checkpoint"]=="documentary_triage"
    assert snapshot(tmp_path)==before
    assert not any(s in out.out for s in (NAME,OBS_NAME,PROOF_NAME,REC_NAME,str(tmp_path),obs["query_evidence"]["sha256"]))
    assembled=assemble_selected_capture(f[0],f[1],f[2],NAME,today=TODAY,history_dir=h)
    packet=json.loads(assembled.capture_bytes)
    for role in f[3]["sources"]:
        assert packet["sources"][role]==f[3]["sources"][role]
    assert packet["unfiled"]["status"]==obs["status"]
    assert packet["unfiled"]["review"]["sha256"]==pin((f[0]/OBS_NAME).read_bytes())


@pytest.mark.parametrize("empty",[False,True])
def test_native_xlsx_source_kind_from_preexisting_review_not_filename(tmp_path,monkeypatch,empty):
    monkeypatch.setattr("am_hub_fiscal_iva_documentary_lifecycle.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    f=setup(tmp_path,monkeypatch,kind=XLSX,empty=empty,history=not empty)
    names(f,monkeypatch)
    r=run(f);safe(r)
    assert r["checkpoint"]=="technical_complete" and r["inventory_rows"]==(0 if empty else 2),r
    assert r["disposition"]=="HOLD" and not r["source_completeness_verified"]


def watch_reads(monkeypatch,f):
    """Record attempts even if a validator catches the thrown error."""
    import am_hub_fiscal_iva_capture_selection as selection
    import am_hub_fiscal_iva_acquired_intake as intake
    import am_hub_fiscal_iva_acquisition_plan as plan
    import am_hub_fiscal_iva_documentary_lifecycle as lifecycle
    import am_hub_fiscal_iva_typed_technical as technical
    import am_hub_fiscal_iva_current_triage as triage
    import am_hub_fiscal_iva_presentation_observation as observation
    modules=(selection,intake,plan,cli,lifecycle,technical,triage,observation)
    observed=[]
    for module in modules:
        original=module.read_private
        def observe(folder,name,*,_original=original,**kw):
            observed.append((Path(folder),name))
            return _original(folder,name,**kw)
        monkeypatch.setattr(module,"read_private",observe)
    return observed


@pytest.mark.parametrize("status",["already_filed","uncertain"])
def test_filing_gate_never_reads_optional_preparation_names(tmp_path,monkeypatch,status):
    f=fixture(tmp_path,monkeypatch);selection,_=names(f,monkeypatch,status=status,rec=False)
    # An invalid preparation path must not be followed in either stop state.
    selection.update(profile="../not-allowed.json",prior_history="missing.json",current_balances="missing.json")
    selection["sources"]={"old":"arbitrary retired selection"}
    save(f[0],NAME,selection)
    arc=archive(f,mail="sent") if status=="already_filed" else None
    if arc:save(f[0],"archive.json",arc[1])
    for p in f[1].iterdir():
        if p.is_file():p.unlink()
    f[1].rmdir()
    observed=watch_reads(monkeypatch,f)
    r=run(f,source=False,history=f[0]/"no-history",
        recurrence="does-not-exist.json",drive_dir=f[0]/"no-drive",drive_manifest_name="no-drive.json",
        archive_dir=arc[0] if arc else f[0]/"no-archive",
        archive_name="archive.json" if arc else "must-not-open.json")
    safe(r)
    assert r["checkpoint"]==("archived_documentary_only" if arc else "uncertain"),r
    if arc:
        assert r["do_not_repeat_filing"] and r["preparation_refs_ignored_for_already_filed"]
        assert r["archived_original_pair_matched"] and r["archived_payment_receipt_matched"]
    assert not any(folder in (f[1],f[0]/"no-history",f[0]/"no-drive",f[0]/"no-archive") or
                   name in ("must-not-open.json","does-not-exist.json","no-drive.json","../not-allowed.json") for folder,name in observed)
    assert "source_checklist" not in r


@pytest.mark.parametrize("bad,expected",[
    ("other_owner","unfiled_gate"),("other_period","unfiled_gate"),("old_day","unfiled_gate"),
    ("other_scope","unfiled_gate"),("wrong_source","unfiled_gate"),("invented_status","unfiled_gate"),
    ("no_structured_review","unfiled_gate"),("missing_proof","unfiled_gate"),("mutated_proof","unfiled_gate"),
    ("scope_changed","plan_scope"),("open_period","plan_scope"),("contradictory_archive","contradictory_archive"),
])
def test_invalid_gate_holds_before_any_current_file_read(tmp_path,monkeypatch,bad,expected):
    f=fixture(tmp_path,monkeypatch);selection,obs=names(f,monkeypatch)
    if bad=="other_owner":obs["owner"]=OTHER
    elif bad=="other_period":obs["period"]="2026-11"
    elif bad=="old_day":obs["observed_on"]="2027-01-03"
    elif bad=="other_scope":obs["scope_sha256"]="a"*64
    elif bad=="wrong_source":obs["source"]="SYNTHETIC wrong source"
    elif bad=="invented_status":obs["status"]=""
    if bad=="no_structured_review":save(f[0],OBS_NAME,b"SYNTHETIC unstructured review")
    else:save(f[0],OBS_NAME,obs)
    if bad=="missing_proof":(f[0]/PROOF_NAME).unlink()
    if bad=="mutated_proof":save(f[0],PROOF_NAME,b"SYNTHETIC changed")
    if bad=="scope_changed":save(f[0],"alcance-preliquidacion.json",b"changed")
    observed=watch_reads(monkeypatch,f)
    r=run(f,today=date(2026,12,28) if bad=="open_period" else TODAY,
          archive_name="must-not-open.json" if bad=="contradictory_archive" else None)
    safe(r);assert r["checkpoint"]==expected,r
    assert not any(folder==f[1] or name=="must-not-open.json" for folder,name in observed)
    assert not r.get("technical_candidates_documentary_only")
    assert "source_checklist" not in r


@pytest.mark.parametrize("bad",["source_file_wrong_hash","path_traversal","not_private","proof_reuse","no_rows_file","missing_source_review"])
def test_selection_refuses_changed_or_unreviewed_sources(tmp_path,monkeypatch,bad):
    f=fixture(tmp_path,monkeypatch);selection,obs=names(f,monkeypatch)
    item=selection["sources"]["ventas_raw"]
    if bad=="source_file_wrong_hash":save(f[1],item["file"],b"not the operator-reviewed original")
    elif bad=="path_traversal":item["file"]="../foreign.zip"
    elif bad=="not_private":(f[1]/item["file"]).chmod(0o644)
    elif bad=="proof_reuse":
        save(f[1],item["query_evidence"],(f[0]/PROOF_NAME).read_bytes())
        reviewed=json.loads((f[1]/item["review"]).read_bytes())
        reviewed["query_evidence_sha256"]=obs["query_evidence"]["sha256"]
        save(f[1],item["review"],reviewed)
    elif bad=="missing_source_review":(f[1]/item["review"]).unlink()
    else:
        selection["deductions"]["source_ret"]=dict(coverage="no_rows_observed",file="missing.xlsx",
            review=save(f[1],"ret-query.txt",b"SYNTHETIC no rows observation")["name"])
    save(f[0],NAME,selection)
    r=run(f);safe(r)
    assert r["checkpoint"]!="technical_complete" and not r.get("technical_candidates_documentary_only")


def test_explicit_absence_no_rows_and_missing_are_not_zero(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);selection,_=names(f,monkeypatch)
    selection["deductions"]["source_ret"]=dict(coverage="no_rows_observed",file=None,
        review=save(f[1],"ret-query.txt",b"SYNTHETIC no rows observation")["name"])
    selection["sources"]["compras_raw"]=None
    save(f[0],NAME,selection)
    r=run(f);safe(r)
    assert "compras_raw" in r["missing_documentary_roles"]
    assert "no equivale a cero" in r["source_checklist"]["source_ret"]
    assert not r.get("technical_candidates_documentary_only")


def test_strict_observation_is_revalidated_on_direct_intake_and_proof_cannot_be_reused(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);selection,_=names(f,monkeypatch)
    assembled=assemble_selected_capture(f[0],f[1],f[2],NAME,today=TODAY)
    assert review_acquired_intake(f[0],f[1],f[2],assembled.capture_bytes,today=TODAY)["disposition"]=="acquired_documentary_review_only"
    save(f[0],PROOF_NAME,b"changed after assembly")
    observed=watch_reads(monkeypatch,f)
    result=review_acquired_intake(f[0],f[1],f[2],assembled.capture_bytes,today=TODAY)
    assert result["stage"]=="unfiled_gate" and result["disposition"]=="HOLD"
    assert not any(folder==f[1] for folder,name in observed)
    with pytest.raises(ValueError):assembled.recheck()


def test_observation_proof_cannot_also_be_nested_current_sct_query(tmp_path,monkeypatch):
    f,h,_=triage_fixture(tmp_path,monkeypatch);selection,obs=names(f,monkeypatch)
    bundle=json.loads((f[1]/selection["current_balances"]).read_bytes())
    copied=save(f[1],"reused-observation.txt",(f[0]/PROOF_NAME).read_bytes())
    bundle["uses_query"]["evidence"]=copied
    save(f[1],selection["current_balances"],bundle)
    r=run(f,history=h);safe(r)
    assert r["checkpoint"]=="current_balances",r
    assert not r.get("technical_candidates_documentary_only") and "current_triage_checkpoint" not in r


def test_selection_itself_cannot_also_be_nested_registration_evidence(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);selection,_=names(f,monkeypatch)
    profile=json.loads((f[1]/selection["profile"]).read_bytes())
    profile["registration_evidence"]=save(f[1],"reused-selection.txt",(f[0]/NAME).read_bytes())
    save(f[1],selection["profile"],profile)
    r=run(f);safe(r)
    assert r["checkpoint"]=="current_sources" and not r.get("technical_candidates_documentary_only"),r


def test_private_selection_mutation_during_lifecycle_clears_any_positive_result(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);names(f,monkeypatch)
    original=cli.review_documentary_lifecycle
    def changed(*a,**kw):
        result=original(*a,**kw)
        save(f[0],NAME,b"changed during review")
        return result
    monkeypatch.setattr(cli,"review_documentary_lifecycle",changed)
    r=run(f);safe(r);assert r["checkpoint"]=="input_recheck" and not r.get("technical_candidates_documentary_only")


def test_real_process_invalid_selection_does_not_print_private_filename(tmp_path):
    folder=tmp_path.resolve();folder.chmod(0o700)
    name="SYNTHETIC-PRIVATE-NAME.json"
    save(folder,name,b'{ "format":"bad" }')
    p=subprocess.run([sys.executable,"-m","scripts.fiscal_review_iva_one_card","--private-case-dir",str(folder),
        "--drive-policy-dir",str(folder),"--capture-selection-name",name],cwd=Path(__file__).resolve().parents[1],
        text=True,capture_output=True)
    assert p.returncode==2 and p.stderr==""
    r=json.loads(p.stdout);safe(r)
    assert name not in p.stdout and str(folder) not in p.stdout



def test_selection_drive_policy_retained_and_nested_query_pin_cannot_be_recycled(tmp_path,monkeypatch):
    from test_fiscal_iva_typed_technical import drive_packet
    monkeypatch.setattr("am_hub_fiscal_iva_documentary_lifecycle.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    f=setup(tmp_path,monkeypatch,policy="drive")
    _,obs=names(f,monkeypatch)
    d=drive_packet(f)
    save(f[1],"drive-review.json",d)
    r=run(f,drive_dir=f[1],drive_manifest_name="drive-review.json")
    safe(r)
    assert r["checkpoint"]=="technical_complete",r
    # Every evidence role remains distinct, including the separately reviewed
    # enumeration digest when Drive contains no invoice files.
    d["drive"]["enumeration_sha256"]=obs["query_evidence"]["sha256"]
    save(f[1],"drive-review.json",d)
    r=run(f,drive_dir=f[1],drive_manifest_name="drive-review.json")
    safe(r)
    assert r["checkpoint"]=="purchase_source_gate",r
    assert not r["technical_candidates_documentary_only"]


def install_exact_native_zero_sales(f):
    """Shared synthetic fixture: original-shaped physical zero-row result."""
    from test_fiscal_iva_typed_technical import native_xlsx
    from test_fiscal_mc_capture_review import native_zero_row
    from test_fiscal_iva_recurrence import facts
    _,src,_,cap,recurrence=f
    sale=cap["sources"]["ventas_raw"]
    # One synthetic exact native zero-sale result, with genuine current
    # reviewed count zero and a distinct query proof; one purchase remains
    # independently classified (or explicitly unresolved without history).
    raw=native_zero_row(native_xlsx("ventas_raw",empty=True),"ventas")
    sale["file"]=save(src,sale["file"]["name"],raw)
    meta=json.loads((src/sale["review"]["name"]).read_bytes())
    meta.update(row_count=0,source_sha256=sale["file"]["sha256"])
    sale["review"]=save(src,sale["review"]["name"],meta)
    recurrence["sources"]["ventas_raw"]=dict(sale["file"],source_kind=XLSX,
                                               review=sale["review"],query_evidence=sale["query_evidence"])
    recurrence["facts"]=facts(src,recurrence["scope"],TODAY,recurrence["profile"],recurrence["sources"])


@pytest.mark.parametrize("history",[True,False])
def test_one_card_names_exact_native_zero_sales_and_nonempty_purchases(tmp_path,monkeypatch,capsys,history):
    monkeypatch.setattr("am_hub_fiscal_iva_documentary_lifecycle.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    f=setup(tmp_path,monkeypatch,kind=XLSX,history=history)
    case,src,pol,cap,recurrence=f
    install_exact_native_zero_sales(f)
    names(f,monkeypatch)
    before=snapshot(tmp_path)
    original=cli.review_one_card
    monkeypatch.setattr(cli,"review_one_card",lambda *a,**kw:original(*a,**kw,today=TODAY))
    args=["--private-case-dir",str(case),"--drive-policy-dir",str(pol),"--source-dir",str(src),
          "--capture-selection-name",NAME,"--recurrence-name",REC_NAME]
    assert cli.main(args)==2
    out=capsys.readouterr();r=json.loads(out.out);safe(r)
    assert not out.err and r["inventory_rows"]==1 and not r["source_completeness_verified"]
    assert "Exportación vacía" in r["source_checklist"]["ventas_raw"]
    if history:
        assert r["checkpoint"]=="technical_complete" and r["technical_candidates_documentary_only"]
        assert sorted(r["missing_documentary_roles"])==sorted(["source_ret","source_perc","prior_history","current_balances"])
        assert r["current_triage_checkpoint"]=="accepted_prior_history"
    else:
        assert r["checkpoint"]=="recurrence_proposals"
        assert not r["technical_candidates_documentary_only"]
        assert r["exception_categories"]=={"no_verified_recurring_pattern":1}
    assert snapshot(tmp_path)==before


def test_structured_current_sources_preflight_before_missing_history(tmp_path,monkeypatch):
    f,h,_=triage_fixture(tmp_path,monkeypatch)
    f[3]["prior_history"]=None
    names(f,monkeypatch)
    before=snapshot(tmp_path)
    r=run(f,history=None);safe(r)
    assert r["checkpoint"]=="technical_complete" and r["current_triage_checkpoint"]=="accepted_prior_history",r
    assert all("consulta exacta revisadas" in r["source_checklist"][role] for role in ("source_ret","source_perc"))
    assert r["current_sct_documentary_query_coverage"]==dict(balance_query="complete_reviewed",uses_query="no_rows_observed")
    assert not r["current_sct_verified"] and not r["current_triage_documentary_only"]
    assert snapshot(tmp_path)==before


@pytest.mark.parametrize("role",["source_ret","source_perc","balance_query","uses_query"])
@pytest.mark.parametrize("mutation",["missing","wrong_pin","reused_fact"])
def test_structured_nested_proof_preflight_no_prior_history(tmp_path,monkeypatch,role,mutation):
    f,h,_=triage_fixture(tmp_path,monkeypatch)
    case,src,_,capture,recurrence=f;capture["prior_history"]=None
    if role in ("source_ret","source_perc"):
        item=capture["deductions"][role];ref=item["review"]
        obj=json.loads((src/ref["name"]).read_bytes());proof=obj["query_evidence"]
    else:
        ref=capture["current_balances"]
        obj=json.loads((src/ref["name"]).read_bytes());proof=obj[role]["evidence"]
    if mutation=="missing":(src/proof["name"]).unlink()
    elif mutation=="wrong_pin":save(src,proof["name"],b"SYNTHETIC changed independently scoped proof")
    else:
        # The old candidate checked only top-level R/P and SCT refs. A copy
        # of a valid facts JSON could also masquerade as query evidence.
        copied=save(src,proof["name"],(src/recurrence["facts"]["name"]).read_bytes())
        proof.update(copied)
        edited=save(src,ref["name"],obj)
        if role in ("source_ret","source_perc"):item["review"]=edited
        else:capture["current_balances"]=edited
    names(f,monkeypatch)
    before=snapshot(tmp_path)
    r=run(f,history=None);safe(r)
    assert r["checkpoint"] in ("deduction_sources","current_balances","recurrence_proposals"),r
    assert not r.get("technical_candidates_documentary_only") and "current_deduction_exception_counts" not in r
    assert snapshot(tmp_path)==before


def test_partial_structured_sct_coverage_visible_but_not_promoted(tmp_path,monkeypatch):
    f,_,bundle=triage_fixture(tmp_path,monkeypatch)
    f[3]["prior_history"]=None
    bundle["balance_query"]["coverage"]="partial"
    f[3]["current_balances"]=save(f[1],"partial-sct.json",bundle)
    names(f,monkeypatch)
    r=run(f,history=None);safe(r)
    assert r["checkpoint"]=="technical_complete" and r["current_triage_checkpoint"]=="accepted_prior_history",r
    assert r["current_sct_documentary_query_coverage"]==dict(balance_query="partial",uses_query="no_rows_observed")
    assert not r["current_sct_verified"] and not r["current_triage_documentary_only"]


def test_operator_handoff_groups_current_and_historical_requirements(tmp_path,monkeypatch):
    f,_,bundle=triage_fixture(tmp_path,monkeypatch)
    case,src,_,cap,_=f
    cap["prior_history"]=None
    cap["deductions"]["source_ret"]["coverage"]="partial"
    cap["deductions"]["source_perc"]=dict(coverage="no_rows_observed",file=None,
        review=save(src,"perc-unavailable.txt",b"SYNTHETIC no rows without export"))
    bundle["balance_query"]["coverage"]="partial"
    cap["current_balances"]=save(src,"partial-sct.json",bundle)
    names(f,monkeypatch)
    before=snapshot(tmp_path);r=run(f,history=None);safe(r)
    h=r["operator_review_handoff"]
    assert r["checkpoint"]=="technical_complete" and r["current_triage_checkpoint"]=="accepted_prior_history",r
    assert h["period"]==CURRENT and h["observed_on"]==TODAY.isoformat()
    assert h["review_freshness"]=="same_local_day_capture_only_recheck_before_reuse"
    by_role={item["role"]:item for item in h["requirements"]}
    assert by_role["unfiled_observation"]["status"]=="documentary_review_only"
    assert by_role["registration_review"]["status"]=="documentary_review_only"
    assert by_role["source_ret"]["status"]=="partial" and by_role["source_perc"]["status"]=="no_rows_observed_without_original"
    assert by_role["prior_filed_pair"]["periods"]==["2026-11"]
    assert by_role["prior_deduction_use_history"]["periods"]==["2026-07","2026-08","2026-09","2026-10","2026-11"]
    assert by_role["current_balances_adjustments"]["query_coverage"]==dict(balance_query="partial",uses_query="no_rows_observed")
    assert by_role["native_document_facts"]["status"]=="candidate_classification_only"
    assert set(h["pending_documentary_roles"])=={"source_ret","source_perc","prior_filed_pair","prior_deduction_use_history","current_balances_adjustments"}
    assert h["calculation"]=="HOLD" and h["external_actions"]==0 and not any(v for k,v in h.items() if k.endswith("_authorized"))
    assert h["remaining_independent_controls"] and snapshot(tmp_path)==before
    assert r==run(f,history=None)


def test_operator_handoff_missing_recurrence_has_all_requirements(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);names(f,monkeypatch,rec=False)
    r=run(f,recurrence=None);safe(r)
    assert r["checkpoint"]=="technical_missing"
    h=r["operator_review_handoff"]
    assert "native_document_facts" in h["pending_documentary_roles"]
    by_role={item["role"]:item for item in h["requirements"]}
    assert by_role["native_document_facts"]["status"]=="missing"
    assert by_role["unfiled_observation"]["status"]=="documentary_review_only"


@pytest.mark.parametrize("missing_rec",[True,False])
def test_handoff_final_recheck_discards_changed_evidence(tmp_path,monkeypatch,missing_rec):
    f=fixture(tmp_path,monkeypatch);names(f,monkeypatch,rec=not missing_rec)
    original=cli._attach_operator_handoff
    def mutate(*a,**kw):
        result=original(*a,**kw)
        # Change an exact original after handoff construction but before return.
        (f[1]/f[3]["sources"]["ventas_raw"]["file"]["name"]).write_bytes(b"SYNTHETIC altered")
        return result
    monkeypatch.setattr(cli,"_attach_operator_handoff",mutate)
    r=run(f,recurrence=None if missing_rec else REC_NAME);safe(r)
    assert r["checkpoint"]=="input_recheck" and "operator_review_handoff" not in r and "source_checklist" not in r


@pytest.mark.parametrize("wrong",["period","stale","ambiguous_scope","uncertain","filed"])
def test_no_operator_handoff_when_gate_invalid_or_nonpreparation(tmp_path,monkeypatch,wrong):
    f=fixture(tmp_path,monkeypatch)
    _,obs=names(f,monkeypatch,status="uncertain" if wrong=="uncertain" else "already_filed" if wrong=="filed" else "unfiled_observed")
    if wrong=="period":
        obs["period"]="2026-11";save(f[0],OBS_NAME,obs)
    elif wrong=="ambiguous_scope":
        scope=json.loads((f[0]/"alcance-preliquidacion.json").read_bytes())
        scope["cards"].append(dict(scope["cards"][0]))
        ref=save(f[0],"alcance-preliquidacion.json",scope)
        plan_ref=f[3]["plan"]
        plan=json.loads((f[0]/plan_ref["name"]).read_bytes());plan["scope_sha256"]=ref["sha256"]
        save(f[0],plan_ref["name"],plan)
        obs["scope_sha256"]=ref["sha256"];save(f[0],OBS_NAME,obs)
    r=run(f,today=date(2027,1,5) if wrong=="stale" else TODAY);safe(r)
    assert r["checkpoint"]!="technical_complete" and "operator_review_handoff" not in r,r


def test_live_day_rollover_discards_handoff(tmp_path,monkeypatch):
    from datetime import datetime,timedelta
    f=fixture(tmp_path,monkeypatch);names(f,monkeypatch,rec=False)
    count=0
    class Clock:
        @staticmethod
        def now(tz):
            nonlocal count
            count+=1
            return datetime.combine(TODAY if count==1 else TODAY+timedelta(days=1),
                                    datetime.min.time(),tzinfo=tz)
    monkeypatch.setattr(cli,"datetime",Clock)
    r=cli.review_one_card(f[0],policy_dir=f[2],source_dir=f[1],capture_selection_name=NAME)
    safe(r)
    assert count>=2 and r["checkpoint"]=="input_recheck" and "operator_review_handoff" not in r


def test_handoff_preserves_classification_exception_categories(tmp_path,monkeypatch):
    from test_fiscal_iva_typed_technical import setup
    monkeypatch.setattr("am_hub_fiscal_iva_documentary_lifecycle.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    f=setup(tmp_path,monkeypatch,kind=XLSX,history=False)
    install_exact_native_zero_sales(f)
    names(f,monkeypatch)
    r=run(f);safe(r)
    assert r["checkpoint"]=="recurrence_proposals"
    by_role={item["role"]:item for item in r["operator_review_handoff"]["requirements"]}
    assert by_role["native_document_facts"]["status"]=="classification_exceptions"
    assert by_role["native_document_facts"]["exception_categories"]=={"no_verified_recurring_pattern":1}
