"""Current-only genuine empty ordinary R/P export: purely synthetic evidence."""
from datetime import date
from io import BytesIO
import json

import pytest
from openpyxl import Workbook

from am_hub_fiscal_iva_acquired_intake import review_acquired_intake
from am_hub_fiscal_iva_current_deduction_query import EMPTY_COVERAGE, EMPTY_STATE, NONEMPTY_COVERAGE, QUERY
from am_hub_fiscal_iva_deduction_replay import HEADER, current_source_inventory, source, source_perception_inventory
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from scripts import fiscal_review_iva_one_card as cli
from test_fiscal_iva_current_triage import setup, run, safe
from test_fiscal_iva_capture_selection import names, NAME, REC_NAME
from test_fiscal_iva_typed_technical import TODAY, CURRENT, OWNER, OTHER, save, encode, pin
from test_fiscal_iva_one_card_cli import safe as cli_safe


def empty_export(role, *, edit=None):
    # Test-only fixture properties distinguish two synthetic source exports.
    # Never edit a real portal export to force a distinct digest.
    wb = Workbook()
    wb.properties.creator = "SYNTHETIC " + role
    ws = wb.active
    ws.title = "Hoja1"
    ws.append(HEADER)
    if edit is not None:
        edit(wb, ws)
    out = BytesIO()
    wb.save(out)
    wb.close()
    return out.getvalue()


def make_empty(f, role, *, raw=None, alter=None):
    _, src, _, cap, _ = f
    original = empty_export(role) if raw is None else raw
    spec = save(src, role+"-empty.xlsx", original)
    reviewed = dict(format=QUERY, scope=dict(owner=OWNER, period=CURRENT,
                    observed_on=TODAY.isoformat(),scope_sha256=cap["scope_sha256"]),
                    role=role,coverage=EMPTY_COVERAGE,file_sha256=spec["sha256"],row_count=0,
                    query_evidence=save(src,role+"-empty-query.txt",
                                        ("SYNTHETIC reviewed original query "+role).encode()))
    if alter is not None:
        alter(reviewed)
    cap["deductions"][role] = dict(coverage="complete", file=spec,
        review=save(src,role+"-empty-review.json",reviewed))
    return reviewed


def acquire(f,h):
    return review_acquired_intake(f[0],f[1],f[2],encode(f[3]),today=TODAY,history_dir=h)


def assert_no_actions(r):
    assert r["calculation"]=="HOLD" and r["external_actions"]==0
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified") or k=="writer_enabled")
    assert not any(k in r for k in ("payable","saldo_pagar","total_net","technical_net","allowable_deductions_ars"))


@pytest.mark.parametrize("roles",[("source_ret",),("source_perc",),("source_ret","source_perc")])
def test_exact_empty_current_source_intake_and_documentary_triage(tmp_path,monkeypatch,roles):
    f,h,_=setup(tmp_path,monkeypatch)
    for role in roles:make_empty(f,role)
    before={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}
    acquired=acquire(f,h);assert_no_actions(acquired)
    assert acquired["disposition"]=="acquired_documentary_review_only",acquired
    for role in roles:
        assert acquired["source_states"][role]==EMPTY_STATE
        assert acquired["deduction_source_rows"][role]==0
    r=run(f,h);safe(r);assert r["stage"]=="documentary_triage",r
    for role in roles:
        item=r["deduction_triage"][role]
        assert item["source_observation"]==EMPTY_STATE and item["rows"]==0
        assert item["observed_documentary_amounts_only"] is None
        assert all(value==0 for key,value in item.items()
                   if key.endswith("_rows") and type(value) is int)
    assert r["allowable_deductions"] is None and r["available_technical"] is None and r["available_free"] is None
    assert before=={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}


def test_actual_one_card_names_mode_exact_empty_no_plaintext_currency(tmp_path,monkeypatch,capsys):
    f,h,_=setup(tmp_path,monkeypatch)
    monkeypatch.setattr("am_hub_fiscal_iva_documentary_lifecycle.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    make_empty(f,"source_ret")
    make_empty(f,"source_perc")
    names(f,monkeypatch)
    original=cli.review_one_card
    monkeypatch.setattr(cli,"review_one_card",lambda *a,**kw:original(*a,**kw,today=TODAY))
    args=["--private-case-dir",str(f[0]),"--source-dir",str(f[1]),"--drive-policy-dir",str(f[2]),
          "--history-dir",str(h),"--capture-selection-name",NAME,"--recurrence-name",REC_NAME]
    before={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}
    assert cli.main(args)==2
    output=capsys.readouterr();r=json.loads(output.out);cli_safe(r)
    assert not output.err and r["checkpoint"]=="technical_complete",r
    assert r["current_triage_checkpoint"]=="documentary_triage" and r["current_triage_documentary_only"]
    for role in ("source_ret","source_perc"):
        assert r["current_deduction_exception_counts"][role]["rows"]==0
        assert "no acredita deducción cero" in r["source_checklist"][role]
        assert "no acredita deducción cero" in r["current_deduction_source_observation"][role]
    assert "observed_documentary_amounts_only" not in output.out and "0.00" not in output.out
    assert before=={str(p):pin(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}


@pytest.mark.parametrize("role,kind",[("source_ret","ret"),("source_perc","perc")])
def test_legacy_nonempty_parser_unchanged(role,kind):
    original=empty_export(role)
    assert current_source_inventory(original,kind,CURRENT,TODAY,expected_count=0)==[]
    with pytest.raises(ValueError):
        source(original,kind,CURRENT,TODAY)
    if kind=="perc":
        with pytest.raises(ValueError):
            source_perception_inventory(original,CURRENT,TODAY)
    with pytest.raises(ValueError):
        current_source_inventory(original,kind,CURRENT,TODAY,expected_count=1)


@pytest.mark.parametrize("edit",[
    lambda w,s:s.__setitem__("A1","wrong header"),
    lambda w,s:s.__setitem__("A1",'="CUIT Agente Ret./Perc."'),
    lambda w,s:s.__setitem__("A2","extra physical row"),
    lambda w,s:(s.__setitem__("A2","extra hidden row"),setattr(s.row_dimensions[2],"hidden",True)),
    lambda w,s:setattr(s,"title","other"),
    lambda w,s:w.create_sheet("extra"),
])
def test_not_exact_header_only_rejected(edit):
    with pytest.raises(ValueError):
        current_source_inventory(empty_export("source_ret",edit=edit),"ret",CURRENT,TODAY,expected_count=0)


@pytest.mark.parametrize("bad",[
    "other_owner","other_period","stale","wrong_scope","wrong_role","legacy_coverage",
    "nonzero_count","bool_count","extra_amount","wrong_original_hash","proof_reused_original",
    "missing_proof","mutated_proof","duplicate_empty_original","duplicate_empty_query",
    "nonempty_labeled_zero","legacy_review_extension","bare_no_rows","partial",
])
def test_no_false_empty_query_pass(tmp_path,monkeypatch,bad):
    f,h,_=setup(tmp_path,monkeypatch)
    case,src,pol,cap,rec=f
    old=cap["deductions"]["source_ret"]
    def alter(review):
        if bad=="other_owner":review["scope"]["owner"]=OTHER
        elif bad=="other_period":review["scope"]["period"]="2026-11"
        elif bad=="stale":review["scope"]["observed_on"]="2027-01-03"
        elif bad=="wrong_scope":review["scope"]["scope_sha256"]="a"*64
        elif bad=="wrong_role":review["role"]="source_perc"
        elif bad=="legacy_coverage":review["coverage"]=NONEMPTY_COVERAGE
        elif bad=="nonzero_count":review["row_count"]=1
        elif bad=="bool_count":review["row_count"]=False
        elif bad=="extra_amount":review["amount"]="0.00"
        elif bad=="wrong_original_hash":review["file_sha256"]="a"*64
        elif bad=="proof_reused_original":review["query_evidence"]=old["file"]
    reviewed=make_empty(f,"source_ret",raw=(src/old["file"]["name"]).read_bytes()
                        if bad=="nonempty_labeled_zero" else None,alter=alter)
    if bad=="proof_reused_original":
        # Use the current empty file as its own proof, not a removed prior ref.
        reviewed["query_evidence"]=cap["deductions"]["source_ret"]["file"]
        cap["deductions"]["source_ret"]["review"]=save(src,"self-proof.json",reviewed)
    elif bad=="missing_proof":(src/reviewed["query_evidence"]["name"]).unlink()
    elif bad=="mutated_proof":(src/reviewed["query_evidence"]["name"]).write_bytes(b"SYNTHETIC changed")
    elif bad=="duplicate_empty_original":
        make_empty(f,"source_perc",raw=(src/cap["deductions"]["source_ret"]["file"]["name"]).read_bytes())
    elif bad=="duplicate_empty_query":
        make_empty(f,"source_perc",alter=lambda r:r.update(query_evidence=reviewed["query_evidence"]))
    elif bad=="legacy_review_extension":
        cap["deductions"]["source_ret"]["review"]=save(src,"review.txt",reviewed)
    elif bad=="bare_no_rows":cap["deductions"]["source_ret"].update(coverage="no_rows_observed",file=None)
    elif bad=="partial":cap["deductions"]["source_ret"]["coverage"]="partial"
    a=acquire(f,h);assert_no_actions(a)
    if a["disposition"]=="acquired_documentary_review_only":
        assert a["source_states"]["source_ret"]!=EMPTY_STATE
    r=run(f,h);safe(r)
    assert r["stage"]!="documentary_triage" and "deduction_triage" not in r,r


def test_empty_proof_cannot_be_reused_as_recurrence_fact(tmp_path,monkeypatch):
    f,h,_=setup(tmp_path,monkeypatch)
    make_empty(f,"source_ret",alter=lambda review:review.update(query_evidence=f[4]["facts"]))
    # The opaque query proof is individually pinned, but the technical
    # bridge must reject a recurrence fact reused as that separate role.
    a=acquire(f,h);assert_no_actions(a)
    r=run(f,h);safe(r)
    assert r["stage"]=="technical_candidate" and "deduction_triage" not in r,r


def test_already_filed_and_uncertain_ignore_sources_before_any_empty_query(tmp_path,monkeypatch):
    f,h,_=setup(tmp_path,monkeypatch)
    make_empty(f,"source_ret")
    proof=f[1]/"source_ret-empty-query.txt"
    proof.unlink()
    for status in ("already_filed","uncertain"):
        f[3]["unfiled"]["status"]=status
        a=acquire(f,h);assert_no_actions(a)
        assert a["stage"]=="unfiled_gate" and a["reported_status"]==status
