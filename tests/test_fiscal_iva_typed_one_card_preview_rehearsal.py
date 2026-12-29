"""Executable synthetic V2 one-card -> independent fixed-width preview.

No customer data or production reader; the existing test-only DEMO projection
substitutions are deliberately confined to these fixtures.
"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import json

import pytest

from am_hub_fiscal_iva_readiness_rehearsal import rehearse_typed_one_card_preview_fixture
from am_hub_fiscal_iva_current_triage import BALANCES
from am_hub_fiscal_iva_operator_preview_fixture import ReviewedInput
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from test_fiscal_iva_typed_technical import setup as typed_setup, XLSX, TODAY, CURRENT, OWNER, OTHER, CLIENT, FICHA, save
from test_fiscal_iva_prior_history import packet as prior_packet
from test_fiscal_iva_capture_selection import names, NAME, REC_NAME, OBS_NAME, install_exact_native_zero_sales
from test_fiscal_iva_current_empty_deductions import make_empty
from test_fiscal_iva_operator_preview_fixture import setup_case, NOW
from test_fiscal_iva_input_fixture import sales,purchases,join,pin,pin_controls,CONTROL_FIELDS,BALANCE_FIELDS


def setup(tmp_path,monkeypatch,*,empty=False,payable=False,zero_sales=False):
    if payable:
        # A separate synthetic original-shaped workbook variant with a
        # positive payable after independently stipulated prior balances.
        # It is confined to this test, never a client-derived transformation.
        import test_fiscal_iva_typed_technical as typed_fixture
        from openpyxl import load_workbook
        original=typed_fixture.native_xlsx
        def positive_sale(role,*,empty=False):
            data=original(role,empty=empty)
            if role!="ventas_raw" or empty:return data
            wb=load_workbook(BytesIO(data));ws=wb.active
            cols={cell.value:cell.column for cell in ws[2] if cell.value}
            for name,value in (("Neto Grav. IVA 21%",400000),("IVA 21%",84000),
                               ("Neto Gravado Total",400000),("Total IVA",84000),("Imp. Total",484000)):
                ws.cell(row=3,column=cols[name],value=value)
            out=BytesIO();wb.save(out);wb.close()
            return out.getvalue()
        monkeypatch.setattr(typed_fixture,"native_xlsx",positive_sale)
    f=typed_setup(tmp_path,monkeypatch,kind=XLSX,empty=empty,history=not empty)
    if zero_sales:
        assert not empty and not payable
        install_exact_native_zero_sales(f)
    case,src,pol,cap,rec=f
    for module in ("am_hub_fiscal_iva_documentary_lifecycle","am_hub_fiscal_iva_current_triage"):
        monkeypatch.setattr(module+".decode_prefiling_scope",lambda raw:decode_prefiling_scope(raw,fixture=True))
    history=tmp_path/"history";history.mkdir(mode=0o700)
    _,prior=prior_packet(history)
    cap["prior_history"]=save(history,"prior.json",prior)
    scope=dict(owner=OWNER,period=CURRENT,observed_on=TODAY.isoformat(),scope_sha256=cap["scope_sha256"])
    cap["current_balances"]=save(src,"sct-scope.json",dict(format=BALANCES,scope=scope,
        origin_period_through="2026-11",
        balance_query=dict(coverage="complete_reviewed",tax="30",establishment=0,
            query_from="2025-01-01",query_through="2026-11-30",
            evidence=save(src,"balance-query.txt",b"SYNTHETIC scope-specific current balance query")),
        uses_query=dict(coverage="no_rows_observed",tax="30",establishment=0,
            query_from="2026-11-01",query_through=TODAY.isoformat(),
            evidence=save(src,"uses-query.txt",b"SYNTHETIC scope-specific current uses query"))))
    for role in ("source_ret","source_perc"):
        make_empty(f,role)
    names(f,monkeypatch)
    # These are independently supplied fixed-width SYNTHETIC inputs, not
    # generated from typed workbook rows, proofs or documentary counts.
    if empty:
        files={role:b"" for role in ("ventas_cbte","ventas_alicuotas","compras_cbte",
                                   "compras_alicuotas","retenciones","percepciones")}
    else:
        sh,sa=sales("001",20,"400000" if payable else "150","84000" if payable else "31.50",other=OTHER,pv=1)
        ph,pa=purchases("001",21,"275","57.75",other=OTHER,pv=1)
        ph=ph.replace(b"20261209",b"20261210",1)
        files=dict(ventas_cbte=b"" if zero_sales else join([sh]),ventas_alicuotas=b"" if zero_sales else join([sa]),
                   compras_cbte=join([ph]),compras_alicuotas=join([pa]),
                   retenciones=b"",percepciones=b"")
    _,reader=setup_case();rv=reader.reviewed
    control=deepcopy(rv.control);balances=deepcopy(rv.balances);manifest=deepcopy(rv.manifest)
    manifest["no_movement"]=empty
    control["amounts"]={k:"0.00" for k in CONTROL_FIELDS}
    if not empty:
        control["amounts"].update(ventas_operaciones_neto="0.00" if zero_sales else "400000.00" if payable else "150.00",
                                  ventas_operaciones_iva="0.00" if zero_sales else "84000.00" if payable else "31.50",
                                  compras_operaciones_neto="275.00",compras_operaciones_iva="57.75")
    # Independent explicit fictional controls. Historical documentary carry
    # is not current availability; no value is read or copied by the bridge.
    # The synthetic amounts below are independently stipulated, even for a
    # month with no current movements. Empty exports do not zero prior carry.
    balances["amounts"]={k:"0.00" for k in BALANCE_FIELDS}
    balances["amounts"].update(tecnico_anterior="66895.50",libre_anterior_bruto="63.25",
                               libre_ya_utilizado="0.00")
    pin(files,manifest);pin_controls(manifest,control,balances)
    reviewed=ReviewedInput(manifest,control,balances,rv.source_proofs)
    reviewed_scope=replace(reader.scope,source_review_rev=reviewed.revision())
    return dict(case=case,src=src,policy=pol,history=history,files=files,scope=reviewed_scope,
                reviewed=reviewed,capture=cap,recurrence=rec)


def run(f):
    return rehearse_typed_one_card_preview_fixture(f["case"],f["src"],NAME,REC_NAME,
        f["files"],f["scope"],f["reviewed"],observed_at=NOW,
        drive_policy_dir=f["policy"],history_dir=f["history"])


def safe(r):
    assert r["mode"]=="IVA_TYPED_ONE_CARD_PREVIEW_REHEARSAL_ONLY" and r["fixture_only"]
    assert r["calculation"]=="HOLD" and r["external_actions"]==0 and not r["writer_enabled"]
    assert not any(v for k,v in r.items() if k.endswith(("_allowed","_verified","_authorized")))
    assert r["draft_handoff"].startswith("HOLD")
    assert not any(v in json.dumps(r) for v in (OWNER,OTHER,CLIENT,FICHA,NAME,REC_NAME,OBS_NAME,
                                                "SYNTHETIC", "source_ret-empty.xlsx"))


def snapshot(folder):
    return {str(p.relative_to(folder)):sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("scenario",["ordinary_credit","empty","positive_payable","zero_sales_with_purchases"])
def test_exact_typed_one_card_to_independent_preview(tmp_path,monkeypatch,scenario):
    empty=scenario=="empty";payable=scenario=="positive_payable"
    zero_sales=scenario=="zero_sales_with_purchases"
    f=setup(tmp_path,monkeypatch,empty=empty,payable=payable,zero_sales=zero_sales)
    before=snapshot(tmp_path)
    r=run(f);safe(r)
    assert r["disposition"]=="typed_fixture_chain_matched_no_fiscal_authority",r
    assert r["one_card_documentary_matched"] and r["independent_fixed_width_inventory_matched"]
    assert r["current_empty_queries_documentary_only"]
    assert r["inventory_rows"]==(0 if empty else 1 if zero_sales else 2)
    expected=dict(debito="0.00" if empty else "31.50",
        credito="0.00" if empty else "57.75",
        tecnico_arca="0.00",tecnico_favor="66895.50" if empty else "66921.75",
        libre_previo_neto="63.25",deducciones_netas="0.00",
        saldo_pagar="0.00",libre_favor="63.25")
    if zero_sales:expected.update(debito="0.00",tecnico_favor="66953.25")
    if payable:expected.update(debito="84000.00",tecnico_arca="17046.75",
                              tecnico_favor="0.00",saldo_pagar="16983.50",libre_favor="0.00")
    assert r["audit_packet"]["preview_totals"]==expected
    assert before==snapshot(tmp_path)
    assert "separate_authorized_filing_and_official_accepted_pair" in r["handoff_requires"]


def repin(f):
    pin(f["files"],f["reviewed"].manifest)
    pin_controls(f["reviewed"].manifest,f["reviewed"].control,f["reviewed"].balances)
    f["scope"]=replace(f["scope"],source_review_rev=f["reviewed"].revision())


def test_equal_aggregate_different_invoice_cannot_match(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    head,aliq=sales("001",89,"150","31.50",other=OTHER,pv=1)
    f["files"].update(ventas_cbte=join([head]),ventas_alicuotas=join([aliq]))
    repin(f)
    r=run(f);safe(r)
    assert r["stage"]=="inventory_bridge" and "audit_packet" not in r,r


@pytest.mark.parametrize("mutation,stage",[
    ("missing_empty_proof","one_card_documentary"),
    ("partial_sct_query","one_card_documentary"),
    ("already_filed","capture_selection"),
    ("uncertain","capture_selection"),
    ("different_independent_retention","independent_empty_queries"),
    ("bad_reviewed_balance","independent_preview"),
])
def test_no_estimate_without_both_paths(tmp_path,monkeypatch,mutation,stage):
    f=setup(tmp_path,monkeypatch)
    if mutation=="missing_empty_proof":
        (f["src"]/"source_ret-empty-query.txt").unlink()
    elif mutation=="partial_sct_query":
        current=json.loads((f["src"]/"sct-scope.json").read_bytes())
        current["balance_query"]["coverage"]="partial"
        # The selection mode computes the new manifest pin from the explicit
        # named reviewed artifact, but cannot treat partial query as complete.
        save(f["src"],"sct-scope.json",current)
    elif mutation in ("already_filed","uncertain"):
        review=json.loads((f["case"]/OBS_NAME).read_bytes());review["status"]=mutation
        save(f["case"],OBS_NAME,review)
        # No recurrence should be accessed after the filed/uncertain gate.
        (f["src"]/REC_NAME).unlink()
    elif mutation=="different_independent_retention":
        f["files"]["retenciones"]=f"767;9999;{OTHER};;2026-12-10;1;00001-00000020;123;2,00\n".encode()
        f["reviewed"].control["amounts"]["retenciones"]="2.00"
        repin(f)
    elif mutation=="bad_reviewed_balance":
        f["reviewed"].balances["amounts"]["libre_ya_utilizado"]="64.25"
        repin(f)
    r=run(f);safe(r)
    assert r["stage"]==stage and "audit_packet" not in r,r


def test_real_scope_outside_fixture_gate_before_file_read(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    f["scope"]=replace(f["scope"],client="OTHER-PRIVATE",cuit="20123456786")
    def forbidden(*args,**kwargs):
        pytest.fail("Nonfixture scope must not read any path")
    monkeypatch.setattr("am_hub_fiscal_iva_readiness_rehearsal.read_private",forbidden)
    r=run(f);safe(r)
    assert r["stage"]=="fixture_scope" and "audit_packet" not in r


def test_mutation_between_independent_preview_and_final_recheck_holds(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    import am_hub_fiscal_iva_readiness_rehearsal as module
    original=module.preview_calculation_fixture
    def mutate(*args,**kwargs):
        result=original(*args,**kwargs)
        (f["src"]/f["recurrence"]["facts"]["name"]).write_bytes(b"SYNTHETIC changed facts")
        return result
    monkeypatch.setattr(module,"preview_calculation_fixture",mutate)
    r=run(f);safe(r);assert r["stage"]=="final_recheck" and "audit_packet" not in r,r



def test_equal_final_summary_cannot_mask_mutated_original_after_final_review(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    from scripts import fiscal_review_iva_one_card as cli
    original=cli.review_one_card
    calls=0
    def mutate(*args,**kwargs):
        nonlocal calls
        calls+=1
        result=original(*args,**kwargs)
        if calls==2:
            # The audit must bind the original exact bytes, not just an
            # unchanged aggregate from the final reviewer.
            (f["src"]/REC_NAME).write_bytes(b"SYNTHETIC changed after final review")
        return result
    monkeypatch.setattr(cli,"review_one_card",mutate)
    r=run(f);safe(r)
    assert calls==2 and r["stage"]=="final_recheck" and "audit_packet" not in r,r


@pytest.mark.parametrize("role",["source_ret","source_perc"])
@pytest.mark.parametrize("coverage",["missing","no_rows_observed"])
def test_zero_sales_does_not_establish_current_deduction_coverage(tmp_path,monkeypatch,role,coverage):
    f=setup(tmp_path,monkeypatch,zero_sales=True)
    # Independent DEMO inputs stipulate zero deductions. That is not a
    # substitute for the absent original current query/export on either role.
    selection=json.loads((f["case"]/NAME).read_bytes())
    selection["deductions"][role]=None if coverage=="missing" else dict(
        coverage="no_rows_observed",file=None,
        review=save(f["src"],role+"-no-rows.txt",b"SYNTHETIC visible no rows observation")["name"])
    save(f["case"],NAME,selection)
    before=snapshot(tmp_path)
    r=run(f);safe(r)
    assert r["stage"]=="one_card_documentary" and "audit_packet" not in r,r
    assert before==snapshot(tmp_path)


def test_zero_sales_does_not_zero_independent_carry_or_current_uses(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch,zero_sales=True)
    # Keep the entire native/current documentary chain intact while removing
    # an independent amount from the preview's required prior balance fields.
    del f["reviewed"].balances["amounts"]["libre_ya_utilizado"]
    repin(f)
    before=snapshot(tmp_path)
    r=run(f);safe(r)
    assert r["stage"]=="independent_preview" and "audit_packet" not in r,r
    assert before==snapshot(tmp_path)
