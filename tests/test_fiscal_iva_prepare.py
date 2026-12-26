from copy import deepcopy
from hashlib import sha256
import json

import pytest

from am_hub_fiscal_iva_prepare import prepare_iva,REQUEST,encode
from am_hub_fiscal_iva_purchase_facts import build_purchase_facts
from am_hub_fiscal_iva_recurrence import PacketFiles,read_profile,raw_inventory,read_facts,pattern,RULE
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from am_hub_fiscal_drive_purchases import POLICY_FORMAT,POLICY_NAME,FORMAT as DRIVE_FORMAT
from test_fiscal_iva_recurrence import save, TODAY,CURRENT,CLIENT,FICHA,OWNER,OTHER,prefiling_packet
from test_fiscal_iva_sale_facts import setup as setup_sale
from test_fiscal_iva_purchase_facts import setup as setup_purchase


def fixture(tmp_path,monkeypatch,*,purchase_rule=True,decision="official_only",duplicates=False):
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    d=tmp_path/"sources";s=setup_sale(d,docs=[[{},{}]] if duplicates else None)
    p=setup_purchase(d,shared_sale=s)
    c=tmp_path/"case";m=prefiling_packet(c,s)
    pol=tmp_path/"policy";pol.mkdir(mode=0o700)
    ps=save(pol,POLICY_NAME,dict(format=POLICY_FORMAT,clients=[dict(client=CLIENT,profile=FICHA,cuit=OWNER,
                 decision=decision,folder_id="fixture_root" if decision=="drive" else None,
                 review_sha256=None if decision=="pending" else "a"*64)]))
    q=dict(format=REQUEST,sale_packet=save(d,"sale-packet.json",s),
           purchase_packet=save(d,"purchase-packet.json",p),history=[],rules=[])
    if purchase_rule:
        a=build_purchase_facts(d,encode(p),today=TODAY,include_private_facts=True)
        fs=save(d,"test-only-facts.json",a["facts_document"])
        rd=PacketFiles(d);acts,rev=read_profile(rd,p["profile"],p["scope"],TODAY)
        native,_=raw_inventory(rd,p["sources"],p["scope"],TODAY)
        facts=read_facts(rd,fs,p["scope"],TODAY,acts,native);pin=next(iter(facts))
        rule=dict(format=RULE,subject={k:p["scope"][k] for k in ("owner","client","profile")},
             profile_revision=rev,approved_on="2026-11-01",valid_from="2026-11",valid_through="2027-02",
             verification="explicit_standing_criterion_verified",pattern=pattern(native[pin],facts[pin]),
             treatment="purchase_candidate_cf",reason="business_purchase_candidate",
             amount_mode="explicit_variable_same_structure",min_total=None,max_total=None,
             approval_evidence=save(d,"tax-criterion.txt",b"synthetic independent reviewed fiscal treatment"))
        q["rules"]=[save(d,"tax-rule.json",rule)]
        (d/fs["name"]).unlink()  # runner must not need hand-built intermediate
    return d,c,m,pol,q,s,ps


def go(f,**kw):
    d,c,m,pol,q,_,_=f
    return prepare_iva(c,d,encode(q),encode(m),today=TODAY,drive_policy_dir=pol,**kw)


def test_unified_end_to_end_private_lineage_and_no_writes(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch,duplicates=True)
    def snapshot():
        return {str(p.relative_to(tmp_path)):sha256(p.read_bytes()).hexdigest()
                for p in tmp_path.rglob("*") if p.is_file()}
    before=snapshot();r=go(f,include_private_lineage=True)
    assert r["disposition"]=="prepared_with_exceptions",r
    assert r["new_proposals"]==2 and r["exception_rows"]==1 and r["inventory_rows"]==3,r
    assert r["purchase_source_gate"]=="official_only_explicit"
    a=r["private_lineage"];assert r["lineage_sha256"]==sha256(encode(a)).hexdigest()
    patch=a["prefiling_patch"];assert len({x["row_pin"] for x in patch["classifications"]})==3
    assert {(x["treatment"],x["candidate_ars"]) for x in patch["classifications"]}=={
      ("sale_debit","31.50"),("purchase_candidate_cf","57.75"),("hold","0.00")}
    assert len(a["generated_records"])==2
    assert snapshot()==before
    r2=go(f);assert r2["lineage_sha256"]==r["lineage_sha256"]
    assert "private_lineage" not in r2
    assert all(x not in json.dumps(r2) for x in (OWNER,OTHER,CLIENT,FICHA))
    assert r2["calculation"]=="HOLD" and not r2["presentacion_allowed"]


def test_purchase_only_fact_never_proposes_credit(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch,purchase_rule=False)
    r=go(f)
    assert r["new_proposals"]==1 and r["exception_rows"]==2,r
    assert r["exception_counts"]["no_verified_recurring_pattern"]==1


@pytest.mark.parametrize("decision",["drive","pending"])
def test_missing_required_capture_holds_source_gate(tmp_path,monkeypatch,decision):
    f=fixture(tmp_path,monkeypatch,decision=decision)
    r=go(f)
    assert r["purchase_source_gate"]=="HOLD_purchase_source_exceptions",r
    assert r["disposition"]=="prepared_with_exceptions"


def test_separate_drive_capture(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch,decision="drive")
    d,c,m,pol,q,s,ps=f
    cap=tmp_path/"capture";cap.mkdir(mode=0o700)
    raw=s["sources"]["compras_raw"]
    copied=save(cap,"captured.zip",(d/raw["name"]).read_bytes())
    manifest=dict(format=DRIVE_FORMAT,client=CLIENT,profile=FICHA,cuit=OWNER,period=CURRENT,
       policy_sha256=ps["sha256"],arca=dict(file=copied,observed_on=TODAY.isoformat(),coverage="complete",
       provenance="official_zip",review_sha256="b"*64),
       drive=dict(folder_id="fixture_month",parent_id="fixture_root",period=CURRENT,observed_on=TODAY.isoformat(),
       coverage="complete",enumeration_sha256="c"*64,expected_count=0,folders=[],files=[]))
    r=go(f,drive_manifest_bytes=encode(manifest),drive_source_dir=cap)
    assert r["purchase_source_gate"]=="documentary_compared_only",r
    assert r["new_proposals"]==2 and r["calculation"]=="HOLD"


def test_duplicate_external_rule_and_wrong_scope_hold(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch)
    f[4]["rules"]*=2
    assert go(f)["reason"]=="duplicate_rule"
    f[4]["rules"]=f[4]["rules"][:1]
    f[2]["profile_review_sha256"]="a"*64
    assert go(f)["disposition"]=="held_preparation"


def test_existing_explicit_hold_stays_exception(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch)
    a=go(f,include_private_lineage=True)["private_lineage"]
    e=deepcopy(next(c for c in a["prefiling_patch"]["classifications"] if c["role"]=="ventas_raw"))
    e.update(treatment="hold",reason="pending_business_review",candidate_ars="0.00",evidence_sha256=None)
    f[2]["classifications"]=[e]
    r=go(f)
    assert r["exception_counts"]["explicit_current_hold"]==1 and r["new_proposals"]==1


def test_policy_required_and_capture_requires_manifest(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch)
    d,c,m,pol,q,*_=f
    assert prepare_iva(c,d,encode(q),encode(m),today=TODAY)["reason"]=="purchase_source_policy_required"
    assert go(f,drive_source_dir=d)["reason"]=="purchase_source_policy_required"


def test_purchase_from_verified_prior_item_not_current_manual_rule(tmp_path,monkeypatch):
    from datetime import date
    from test_fiscal_iva_recurrence import make_period,accepted,PRIOR
    f=fixture(tmp_path,monkeypatch,purchase_rule=False)
    d,c,m,pol,q,s,_=f
    purchase_packet=json.loads((d/q["purchase_packet"]["name"]).read_bytes())
    now=build_purchase_facts(d,encode(purchase_packet),today=TODAY,include_private_facts=True)
    concept=now["facts_document"]["entries"][0]["concept_sha256"]
    profile_record=json.loads((d/s["profile"]["name"]).read_bytes())
    h=make_period(d,PRIOR,date(2026,12,2),profile_record["normative_evidence"],
                  numbers=(10,11,12),amounts=(100,200,50),concept=concept)
    accepted(d,h)
    q["history"]=[h]
    r=go(f,include_private_lineage=True)
    assert r["new_proposals"]==2,r
    p=next(i for i in r["private_lineage"]["prefiling_patch"]["proposal_lineage"]
           if i["classification"]["role"]=="compras_raw")
    assert p["classification"]["candidate_ars"]=="57.75"
    assert any(x["basis"]=="prior_item" for x in p["lineage"]["basis"])
    assert not r["presentacion_allowed"]


def test_cli_one_invocation_opaque_or_explicit_private(tmp_path,monkeypatch,capsys):
    import sys
    from io import BytesIO,TextIOWrapper
    from scripts import fiscal_prepare_iva as cli
    from am_hub_fiscal_iva_prepare import prepare_iva as real
    f=fixture(tmp_path,monkeypatch)
    d,c,m,pol,q,*_=f
    save(c,"prefiling.json",m)
    monkeypatch.setattr(cli,"prepare_iva",lambda *a,**kw:real(*a,today=TODAY,**kw))
    args=["fiscal_prepare_iva","--private-dir",str(d),"--prefiling-case-dir",str(c),
          "--prefiling-manifest","prefiling.json","--drive-policy-dir",str(pol)]
    for private in (False,True):
        monkeypatch.setattr(sys,"argv",args+(["--emit-private-lineage"] if private else []))
        monkeypatch.setattr(sys,"stdin",TextIOWrapper(BytesIO(encode(q))))
        assert cli.main()==0
        result=json.loads(capsys.readouterr().out)
        assert result["new_proposals"]==2 and result["exception_rows"]==1
        assert ("private_lineage" in result)==private

def test_cli_reads_manifest_in_separate_capture(tmp_path,monkeypatch,capsys):
    import sys
    from io import BytesIO,TextIOWrapper
    from scripts import fiscal_prepare_iva as cli
    from am_hub_fiscal_iva_prepare import prepare_iva as real
    from am_hub_fiscal_drive_purchases_ui import MANIFEST_NAME
    f=fixture(tmp_path,monkeypatch,decision="drive")
    d,c,m,pol,q,s,ps=f
    save(c,"prefiling.json",m)
    cap=tmp_path/"capture";cap.mkdir(mode=0o700)
    raw=s["sources"]["compras_raw"]
    copied=save(cap,"captured.zip",(d/raw["name"]).read_bytes())
    manifest=dict(format=DRIVE_FORMAT,client=CLIENT,profile=FICHA,cuit=OWNER,period=CURRENT,
       policy_sha256=ps["sha256"],arca=dict(file=copied,observed_on=TODAY.isoformat(),coverage="complete",
       provenance="official_zip",review_sha256="b"*64),
       drive=dict(folder_id="fixture_month",parent_id="fixture_root",period=CURRENT,observed_on=TODAY.isoformat(),
       coverage="complete",enumeration_sha256="c"*64,expected_count=0,folders=[],files=[]))
    save(cap,MANIFEST_NAME,manifest)
    assert not (c/MANIFEST_NAME).exists()
    monkeypatch.setattr(cli,"prepare_iva",lambda *a,**kw:real(*a,today=TODAY,**kw))
    monkeypatch.setattr(sys,"argv",["fiscal_prepare_iva","--private-dir",str(d),"--prefiling-case-dir",str(c),
          "--prefiling-manifest","prefiling.json","--drive-policy-dir",str(pol),"--drive-capture-dir",str(cap)])
    monkeypatch.setattr(sys,"stdin",TextIOWrapper(BytesIO(encode(q))))
    assert cli.main()==0
    result=json.loads(capsys.readouterr().out)
    assert result["purchase_source_gate"]=="documentary_compared_only"
    assert result["new_proposals"]==2 and result["calculation"]=="HOLD"
