"""Synthetic closed December preparation, independent preview and audit bridge."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from decimal import Decimal
from datetime import timedelta
import json

import pytest

from am_hub_fiscal_iva_readiness_rehearsal import rehearse_preparation_preview_fixture
from am_hub_fiscal_iva_prepare import REQUEST,encode
from am_hub_fiscal_iva_purchase_facts import build_purchase_facts
from am_hub_fiscal_iva_recurrence import PacketFiles,read_profile,raw_inventory,read_facts,pattern,RULE
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from am_hub_fiscal_drive_purchases import POLICY_FORMAT,POLICY_NAME
from am_hub_fiscal_iva_operator_preview_fixture import ReviewedInput
from test_fiscal_iva_recurrence import save, TODAY, CURRENT, CLIENT, FICHA, OWNER, OTHER, prefiling_packet, month_raw
from test_fiscal_iva_sale_facts import setup as setup_sale
from test_fiscal_iva_purchase_facts import setup as setup_purchase
from test_fiscal_iva_operator_preview_fixture import setup_case, NOW
from test_fiscal_iva_input_fixture import sales,purchases,join,pin,pin_controls,CONTROL_FIELDS,BALANCE_FIELDS


def setup(tmp_path,monkeypatch,*,rule=True,policy="official_only"):
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    d=tmp_path/"sources";s=setup_sale(d)
    # A purely synthetic ordinary purchase, independent of a real client's
    # transactions. Remove the intentionally unsupported C test record from
    # this separate fixture; the negative test below retains other holds.
    s["sources"]["compras_raw"]=save(d,"ordinary-purchases.zip",
         month_raw("compras",[(1,21,"ARS",1,275,Decimal("57.75"))],CURRENT,TODAY))
    p=setup_purchase(d,shared_sale=s)
    case=tmp_path/"case";m=prefiling_packet(case,s)
    pol=tmp_path/"policy";pol.mkdir(mode=0o700)
    save(pol,POLICY_NAME,dict(format=POLICY_FORMAT,clients=[dict(client=CLIENT,profile=FICHA,cuit=OWNER,
        decision=policy,folder_id="fixture_root" if policy=="drive" else None,review_sha256="a"*64)]))
    q=dict(format=REQUEST,sale_packet=save(d,"sale-packet.json",s),
           purchase_packet=save(d,"purchase-packet.json",p),history=[],rules=[])
    if rule:
        f=build_purchase_facts(d,encode(p),today=TODAY,include_private_facts=True)
        sf=save(d,"synthetic-facts-for-rule.json",f["facts_document"])
        rd=PacketFiles(d);acts,rev=read_profile(rd,p["profile"],p["scope"],TODAY)
        native,_=raw_inventory(rd,p["sources"],p["scope"],TODAY)
        facts=read_facts(rd,sf,p["scope"],TODAY,acts,native);row_pin=next(iter(facts))
        current=dict(format=RULE,subject={k:p["scope"][k] for k in ("owner","client","profile")},
          profile_revision=rev,approved_on="2026-11-01",valid_from="2026-11",valid_through="2027-02",
          verification="explicit_standing_criterion_verified",pattern=pattern(native[row_pin],facts[row_pin]),
          treatment="purchase_candidate_cf",reason="business_purchase_candidate",
          amount_mode="explicit_variable_same_structure",min_total=None,max_total=None,
          approval_evidence=save(d,"independent-tax-treatment.txt",b"synthetic reviewed tax treatment"))
        q["rules"]=[save(d,"tax-rule.json",current)]
        (d/sf["name"]).unlink()
    # Independent hypothetical fixed-width ledger explicitly supplied by the
    # fixture, not generated from the native originals by the runner.
    sh,sa=sales("001",20,"150","31.50",other=OTHER,pv=1)
    ph,pa=purchases("001",21,"275","57.75",other=OTHER,pv=1)
    ph=ph.replace(b"20261209",b"20261210",1)
    files=dict(ventas_cbte=join([sh]),ventas_alicuotas=join([sa]),compras_cbte=join([ph]),compras_alicuotas=join([pa]),
        retenciones=f"767;9999;{OTHER};;2026-12-10;1;00001-00000020;123;2,00\n".encode(),
        percepciones=b"")
    _,reader=setup_case();rv=reader.reviewed
    control=deepcopy(rv.control);balances=deepcopy(rv.balances);manifest=deepcopy(rv.manifest)
    control["amounts"]={k:"0.00" for k in CONTROL_FIELDS};control["amounts"].update(
        ventas_operaciones_neto="150.00",ventas_operaciones_iva="31.50",compras_operaciones_neto="275.00",
        compras_operaciones_iva="57.75",retenciones="2.00")
    balances["amounts"]={k:"0.00" for k in BALANCE_FIELDS};balances["amounts"].update(
        libre_anterior_bruto="4.00",libre_ya_utilizado="1.00")
    pin(files,manifest);pin_controls(manifest,control,balances)
    review=ReviewedInput(manifest,control,balances,rv.source_proofs)
    scope=replace(reader.scope,source_review_rev=review.revision())
    return dict(case=case,sources=d,policy=pol,q=q,m=m,files=files,review=review,scope=scope)


def run(f,**extra):
    kw=dict(observed_at=NOW,drive_policy_dir=f["policy"]);kw.update(extra)
    return rehearse_preparation_preview_fixture(f["case"],f["sources"],encode(f["q"]),encode(f["m"]),
       f["files"],f["scope"],f["review"],**kw)


def safe(r):
    assert r["calculation"]=="HOLD" and r["external_actions"]==0
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert r["draft_handoff"].startswith("HOLD")
    for private in (OWNER,OTHER,CLIENT,FICHA,"tax-rule.json","SYNTHETIC PRIVATE"):
        assert private not in json.dumps(r)


def test_acquisitions_preview_audit_and_draft_boundary(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    def snapshot():
        return {str(p.relative_to(tmp_path)):sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*") if p.is_file()}
    before=snapshot()
    r=run(f);safe(r)
    assert r["disposition"]=="fixture_chain_matched_no_fiscal_authority",r
    assert r["inventory_rows"]==2 and r["audit_packet"]["preview_totals"]==dict(
        debito="31.50",credito="57.75",tecnico_arca="0.00",tecnico_favor="26.25",libre_previo_neto="3.00",
        deducciones_netas="2.00",saldo_pagar="0.00",libre_favor="5.00")
    assert r==run(f) and before==snapshot()
    assert "verified_original_ddjj_and_accepted_receipt" in r["handoff_requires"]


@pytest.mark.parametrize("what",["same_total_different_invoice","same_total_different_counterparty","same_total_different_date"])
def test_same_totals_do_not_bind_native_inventory(tmp_path,monkeypatch,what):
    f=setup(tmp_path,monkeypatch)
    if what=="same_total_different_invoice":
        h,a=sales("001",33,"150","31.50",other=OTHER,pv=1)
    elif what=="same_total_different_counterparty":
        h,a=sales("001",20,"150","31.50",other="00000000035",pv=1)
    else:
        h,a=sales("001",20,"150","31.50",other=OTHER,pv=1);h=h.replace(b"20261210",b"20261211",1)
    f["files"].update(ventas_cbte=join([h]),ventas_alicuotas=join([a]))
    # Remove retention only for changed identity so a separate deduction
    # failure cannot obscure the document-inventory gate under test.
    if what!="same_total_different_date":f["files"]["retenciones"]=b"";f["review"].control["amounts"]["retenciones"]="0.00"
    pin(f["files"],f["review"].manifest);pin_controls(f["review"].manifest,f["review"].control,f["review"].balances)
    f["scope"]=replace(f["scope"],source_review_rev=f["review"].revision())
    r=run(f);safe(r);assert r["stage"]=="inventory_bridge" and "audit_packet" not in r,r


@pytest.mark.parametrize("case",["no_purchase_criterion","missing_drive","wrong_scope","stale_deductions","bad_independent_balance","open_period"])
def test_incomplete_chain_never_generates_audit_or_notice(tmp_path,monkeypatch,case):
    f=setup(tmp_path,monkeypatch,rule=case!="no_purchase_criterion",policy="drive" if case=="missing_drive" else "official_only")
    kw={}
    if case=="wrong_scope":f["scope"]=replace(f["scope"],card="DEMO-OTHER")
    elif case=="stale_deductions":
        f["review"].source_proofs["deductions_owner_period"]["observed_on"]="2026-12-01"
        f["scope"]=replace(f["scope"],source_review_rev=f["review"].revision())
    elif case=="bad_independent_balance":
        f["review"].balances["amounts"]["libre_ya_utilizado"]="5.00"
        pin_controls(f["review"].manifest,f["review"].control,f["review"].balances)
        f["scope"]=replace(f["scope"],source_review_rev=f["review"].revision())
    elif case=="open_period":kw["observed_at"]=NOW-timedelta(days=7)
    r=run(f,**kw);safe(r);assert "audit_packet" not in r,r
    expected="preparation" if case in {"no_purchase_criterion","missing_drive"} else "independent_preview" if case=="bad_independent_balance" else "fixture_scope"
    assert r["stage"]==expected,r


def test_same_tax_and_total_but_different_rate_components_hold(tmp_path,monkeypatch):
    f=setup(tmp_path,monkeypatch)
    h,_=sales("001",20,"150","31.50",other=OTHER,pv=1)
    # Same net 150.00, IVA 31.50, and total, but two independently
    # invented rates: 95.45*27%=25.77, 54.55*10.5%=5.73.
    h=h[:241]+b"2"+h[242:]
    _,a=sales("001",20,"95.45","25.77",rate="0006",other=OTHER,pv=1)
    _,b=sales("001",20,"54.55","5.73",rate="0004",other=OTHER,pv=1)
    f["files"].update(ventas_cbte=join([h]),ventas_alicuotas=join([a,b]))
    pin(f["files"],f["review"].manifest);pin_controls(f["review"].manifest,f["review"].control,f["review"].balances)
    f["scope"]=replace(f["scope"],source_review_rev=f["review"].revision())
    r=run(f);safe(r);assert r["stage"]=="inventory_bridge" and "audit_packet" not in r,r


def test_native_source_mutation_between_preparation_and_preview_holds(tmp_path,monkeypatch):
    import am_hub_fiscal_iva_readiness_rehearsal as module
    f=setup(tmp_path,monkeypatch)
    original=module.prepare_iva
    def prepare_then_change(*args,**kwargs):
        r=original(*args,**kwargs)
        assert r["disposition"]=="prepared_classifications_only"
        spec=r["private_lineage"]["recurrence_packet"]["sources"]["ventas_raw"]
        (f["sources"]/spec["name"]).write_bytes(b"SYNTHETIC MUTATED BY TEST")
        return r
    monkeypatch.setattr(module,"prepare_iva",prepare_then_change)
    r=run(f);safe(r);assert r["stage"]=="inventory_bridge" and "audit_packet" not in r,r


def test_scope_hash_mismatch_blocks_before_any_preparation(tmp_path,monkeypatch):
    import am_hub_fiscal_iva_readiness_rehearsal as module
    f=setup(tmp_path,monkeypatch);f["m"]["scope_sha256"]="0"*64
    called=False
    def no(*args,**kwargs):
        nonlocal called
        called=True
        raise ValueError("SYNTHETIC PRIVATE")
    monkeypatch.setattr(module,"prepare_iva",no)
    r=run(f);safe(r);assert r["stage"]=="fixture_scope" and not called
