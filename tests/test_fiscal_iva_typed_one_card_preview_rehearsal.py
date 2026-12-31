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


def setup_positive(tmp_path,monkeypatch):
    """Three independent synthetic inputs: native exports, review, fixture CSV."""
    from am_hub_fiscal_iva_readiness_rehearsal import POSITIVE_REVIEW
    from am_hub_fiscal_iva_current_deduction_query import QUERY
    from am_hub_fiscal_iva_input_fixture import fixture_pin
    from test_fiscal_iva_deduction_replay import xlsx,row
    f=setup(tmp_path,monkeypatch)
    case,src,pol,cap,rec=f["case"],f["src"],f["policy"],f["capture"],f["recurrence"]
    # Independently specified source workbook rows. Neither source workbook
    # nor its CSV is generated from the independent identity review below.
    dates={"CUIT Agente Ret./Perc.":OTHER,"Fecha Ret./Perc.":"10/12/2026",
           "Fecha Comprobante":"10/12/2026","Fecha Ingreso":"11/12/2026"}
    ret=row("0000000088",5.50,kind="ret",**dict(dates,**{"Numero Comprobante":"0000000001000020"}))
    perc=row("899",3.40,**dict(dates,**{"Numero Comprobante":"0000000001000021"}))
    scope=dict(owner=OWNER,period=CURRENT,observed_on=TODAY.isoformat(),scope_sha256=cap["scope_sha256"])
    for role,raw in (("source_ret",xlsx([ret])),("source_perc",xlsx([perc]))):
        spec=save(src,role+"-positive.xlsx",raw)
        review=dict(format=QUERY,scope=scope,role=role,coverage="complete_exact_filter_reviewed",row_count=1,
            file_sha256=spec["sha256"],query_evidence=save(src,role+"-positive.txt",("SYNTHETIC current positive "+role).encode()))
        cap["deductions"][role]=dict(coverage="complete",file=spec,
            review=save(src,role+"-positive.json",review))
    names((case,src,pol,cap,rec),monkeypatch)
    f["files"].update(retenciones=f"767;214;{OTHER};;2026-12-10;1;00001-00000020;0000000088;5,50\r\n".encode(),
        percepciones=f"493;{OTHER};;2026-12-10;1;00001-00000021;3,40\r\n".encode())
    f["reviewed"].control["amounts"].update(retenciones="5.50",percepciones="3.40")
    f["reviewed"].control["regimes"]=["214","493"]
    # Explicit independent review binds both full document identities and
    # the stipulated fictional cross-layout relation. Not a production rule.
    f["positive_review"]=dict(format=POSITIVE_REVIEW,scope=dict(client=CLIENT,profile=FICHA,
        owner=OWNER,period=CURRENT,card=f["scope"].card,observed_on=TODAY.isoformat()),
        rows=dict(source_ret=[dict(tax="767",regime="214",agent=OTHER,when="2026-12-10",
            document="0000000001000020",certificate="0000000088",document_type="FACTURA",
            amount="5.50",preview_document="00001-00000020")],
            source_perc=[dict(tax="767",regime="493",agent=OTHER,when="2026-12-10",
            document="0000000001000021",certificate="899",document_type="FACTURA",
            amount="3.40",preview_document="00001-00000021")]))
    f["reviewed"].source_proofs["deductions_owner_period"]["sha256"]=fixture_pin(f["positive_review"])
    repin(f)
    return f


def run_positive(f):
    return rehearse_typed_one_card_preview_fixture(f["case"],f["src"],NAME,REC_NAME,
        f["files"],f["scope"],f["reviewed"],observed_at=NOW,
        drive_policy_dir=f["policy"],history_dir=f["history"],positive_deduction_review=f["positive_review"])


def test_positive_independent_ret_perc_inventory_no_calculation(tmp_path,monkeypatch):
    f=setup_positive(tmp_path,monkeypatch)
    # Positive inventory never reaches the preview estimator.
    monkeypatch.setattr("am_hub_fiscal_iva_readiness_rehearsal.preview_calculation_fixture",
                        lambda *a,**kw:pytest.fail("positive inventory may not calculate"))
    before=snapshot(tmp_path);r=run_positive(f);safe(r)
    assert r["disposition"]=="typed_fixture_positive_deduction_inventory_matched_no_fiscal_authority",r
    assert r["positive_inventory_rows"]==dict(source_ret=1,source_perc=1)
    assert r["one_card_documentary_matched"] and r["independent_fixed_width_inventory_matched"]
    assert "audit_packet" not in r and snapshot(tmp_path)==before
    # No implicit positive fixture mode.
    r=run(f);safe(r);assert r["stage"]=="independent_empty_queries" and "audit_packet" not in r


@pytest.mark.parametrize("role",["source_ret","source_perc"])
@pytest.mark.parametrize("field,value",[("certificate","0000000099"),("document","0000000001000099"),
    ("when","2026-12-11"),("regime","602"),("amount","5.51"),("agent","00000000019")])
def test_positive_identity_mismatch_even_with_repin(tmp_path,monkeypatch,role,field,value):
    from am_hub_fiscal_iva_input_fixture import fixture_pin
    f=setup_positive(tmp_path,monkeypatch)
    f["positive_review"]["rows"][role][0][field]=value
    f["reviewed"].source_proofs["deductions_owner_period"]["sha256"]=fixture_pin(f["positive_review"])
    repin(f)
    before=snapshot(tmp_path)
    r=run_positive(f);safe(r)
    assert r["stage"]=="independent_positive_queries" and "positive_inventory_rows" not in r,r
    assert "audit_packet" not in r and snapshot(tmp_path)==before


def edit_positive_source(f,monkeypatch,role,edit):
    from openpyxl import load_workbook
    from test_fiscal_iva_deduction_replay import xlsx
    src=f["src"];item=f["capture"]["deductions"][role]
    wb=load_workbook(BytesIO((src/item["file"]["name"]).read_bytes()))
    rows=[list(r) for r in wb.active.values][1:];wb.close()
    edit(rows)
    item["file"]=save(src,item["file"]["name"],xlsx(rows))
    review=json.loads((src/item["review"]["name"]).read_bytes())
    review.update(file_sha256=item["file"]["sha256"],row_count=len(rows))
    item["review"]=save(src,item["review"]["name"],review)
    names((f["case"],src,f["policy"],f["capture"],f["recurrence"]),monkeypatch)


@pytest.mark.parametrize("case",["duplicate_certificate","duplicate_document","prior_collision","reversal","source_alias"])
def test_positive_source_duplicates_history_reversals_fail_closed(tmp_path,monkeypatch,case):
    f=setup_positive(tmp_path,monkeypatch)
    role="source_ret" if case in ("duplicate_certificate","prior_collision") else "source_perc"
    def edit(rows):
        # Existing physical workbook fixture columns, not a guess at a live layout.
        from am_hub_fiscal_iva_deduction_replay import HEADER
        key=lambda name:HEADER.index(name)
        if case=="duplicate_certificate":rows.append(list(rows[0]))
        elif case=="duplicate_document":
            rows.append(list(rows[0]));rows[-1][key("Numero Certificado")]="900"
        elif case=="prior_collision":
            rows[0][key("CUIT Agente Ret./Perc.")]="00000000000"
            rows[0][key("Numero Certificado")]="0000000001"
            rows[0][key("Numero Comprobante")]="0000000000000001"
        elif case=="reversal":
            rows[0][key("Importe Ret./Perc.")]=-3.40
            rows[0][key("Descripcion Comprobante")]="NOTA DE CREDITO"
        else:rows[0][key("Numero Certificado")]="0899"
    edit_positive_source(f,monkeypatch,role,edit)
    before=snapshot(tmp_path);r=run_positive(f);safe(r)
    assert r["stage"] in ("one_card_documentary","independent_positive_queries") and "positive_inventory_rows" not in r,r
    assert "audit_packet" not in r and snapshot(tmp_path)==before


@pytest.mark.parametrize("case",["certificate_alias","duplicate_csv","missing_perception_csv","csv_wrong_document",
    "independent_link_wrong_invoice","review_wrong_pin","wrong_count","wrong_control"])
def test_independent_positive_fixture_must_match_full_csv_and_document(tmp_path,monkeypatch,case):
    from am_hub_fiscal_iva_input_fixture import fixture_pin
    f=setup_positive(tmp_path,monkeypatch)
    if case=="certificate_alias":
        f["files"]["retenciones"]=f["files"]["retenciones"].replace(b";0000000088;",b";88;")
    elif case=="duplicate_csv":f["files"]["percepciones"]*=2
    elif case=="missing_perception_csv":f["files"]["percepciones"]=b""
    elif case=="csv_wrong_document":f["files"]["percepciones"]=f["files"]["percepciones"].replace(b"00000021",b"00000022")
    elif case=="independent_link_wrong_invoice":
        f["positive_review"]["rows"]["source_perc"][0]["preview_document"]="00001-00000022"
        f["files"]["percepciones"]=f["files"]["percepciones"].replace(b"00000021",b"00000022")
        f["reviewed"].source_proofs["deductions_owner_period"]["sha256"]=fixture_pin(f["positive_review"])
    elif case=="review_wrong_pin":f["positive_review"]["rows"]["source_perc"][0]["certificate"]="900"
    elif case=="wrong_control":f["reviewed"].control["amounts"]["percepciones"]="3.41"
    repin(f)
    if case=="wrong_count":
        f["reviewed"].manifest["files"]["retenciones"]["records"]=2
        f["scope"]=replace(f["scope"],source_review_rev=f["reviewed"].revision())
    before=snapshot(tmp_path);r=run_positive(f);safe(r)
    expected="positive_inventory_invoice_links" if case=="independent_link_wrong_invoice" else "independent_positive_queries"
    assert r["stage"]==expected and "positive_inventory_rows" not in r,r
    assert "audit_packet" not in r and snapshot(tmp_path)==before


def test_positive_proof_changed_after_final_one_card_read(tmp_path,monkeypatch):
    from scripts import fiscal_review_iva_one_card as cli
    f=setup_positive(tmp_path,monkeypatch)
    original=cli.review_one_card;calls=0
    def mutate(*args,**kwargs):
        nonlocal calls
        calls+=1
        result=original(*args,**kwargs)
        if calls==2:(f["src"]/"source_perc-positive.txt").write_bytes(b"SYNTHETIC altered final proof")
        return result
    monkeypatch.setattr(cli,"review_one_card",mutate)
    r=run_positive(f);safe(r)
    assert calls==2 and r["stage"]=="final_recheck" and "positive_inventory_rows" not in r,r
