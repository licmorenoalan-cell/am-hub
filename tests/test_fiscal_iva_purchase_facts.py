from datetime import date
from decimal import Decimal
from copy import deepcopy
from io import BytesIO,TextIOWrapper
import json
import sys

import pytest

from am_hub_fiscal_iva_purchase_facts import (
    FORMAT,DOCUMENTS,POLICY,APPROVAL,build_purchase_facts,combine_facts,
)
from am_hub_fiscal_iva_recurrence import (
    PacketFiles,read_profile,raw_inventory,read_facts,pattern,canonical_hash,
    FORMAT as RECUR_FORMAT,RULE,propose_recurrence,
)
from am_hub_fiscal_iva_sale_facts import build_sale_facts
from test_fiscal_iva_recurrence import save,profile,make_sources,change,TODAY,CURRENT,ACTIVITY,CLIENT,FICHA,OWNER,OTHER
from test_fiscal_iva_sale_facts import render,CTX,setup as setup_sale


def create_policy(d,s,prof,norm,rev,*,modify=None):
    rule={"activity":ACTIVITY,"operation":"purchase_services","business_link":"business",
          "concept_templates":["Servicio de mantenimiento {month_year}"],"supplier_mode":"listed_supplier_cuit",
          "suppliers":[OTHER],"allowed_rates":["21.00"],"amount_mode":"explicit_variable_same_structure",
          "min_total":None,"max_total":None,"treatment_context_sha256":CTX}
    policy={"format":POLICY,"subject":{k:s[k] for k in ("client","profile","owner")},
            "profile_revision":rev,"approved_on":"2026-11-01","valid_from":"2026-11","valid_through":"2027-02",
            "verification":"explicit_purchase_operation_and_business_scope_reviewed","approval_evidence":None,
            "criteria":[rule]}
    if modify:modify(policy)
    approved={"format":APPROVAL,**{k:policy[k] for k in ("subject","profile_revision","approved_on","valid_from","valid_through")},
              "criteria_sha256":canonical_hash(policy["criteria"]),"verification":"explicit_standing_scope_reviewed",
              "source_evidence":save(d,"purchase-approval.txt",b"synthetic explicit purchase business-use scope")}
    policy["approval_evidence"]=save(d,"purchase-approved-scope.json",approved)
    return save(d,"purchase-policy.json",policy)


def setup(d,*,docs=None,modify=None,acts=(ACTIVITY,),shared_sale=None):
    if shared_sale is None:
        d.mkdir(mode=0o700);norm=save(d,"norm.txt",b"synthetic current purchase registration")
        s={"client":CLIENT,"profile":FICHA,"owner":OWNER,"period":CURRENT}
        prof=profile(d,s,TODAY,norm,acts)
        sources=make_sources(d,CURRENT,TODAY,numbers=(20,21,22),amounts=(150,275,60))
    else:
        s=shared_sale["scope"];prof=shared_sale["profile"];sources=shared_sale["sources"];norm=None
    _,rev=read_profile(PacketFiles(d),prof,s,TODAY)
    pol=create_policy(d,s,prof,norm,rev,modify=modify)
    if docs is None:
        docs=[{"number":21,"net":275,"issuer":OTHER,"receiver":OWNER,"concept":"Servicio de mantenimiento diciembre 2026"}]
    snapshot=save(d,"purchase-snapshot.json",{"format":DOCUMENTS,"scope":s,"observed_on":TODAY.isoformat(),
                  "coverage":"complete","documents":[{"file":save(d,"purchase-invoice.pdf",render(docs)),
                  "mime":"application/pdf"}] if docs else []})
    return {"format":FORMAT,"role":"admin_general","scope":s,"observed_on":TODAY.isoformat(),"profile":prof,
            "sources":sources,"document_snapshot":snapshot,"policy":pol}


def run(d,p,private=False):
    out=build_purchase_facts(d,json.dumps(p).encode(),today=TODAY,include_private_facts=private)
    assert out["calculation"]=="HOLD"
    assert not any(out[k] for k in ("presentacion_allowed","import_allowed","vep_allowed","draft_allowed","payment_allowed",
                                    "authority_verified","eligibility_verified","external_actions"))
    assert "classifications" not in out and "derived_standing_rules" not in out
    if not private:
        assert all(x not in json.dumps(out) for x in (OWNER,OTHER,CLIENT,FICHA,"Servicio de mantenimiento"))
    return out


def test_native_purchase_builds_operation_facts_without_credit_decision(tmp_path):
    d=tmp_path/"private";p=setup(d)
    result=run(d,p,True)
    assert result["verified_document_facts"]==1 and result["exception_rows"]==1,result
    assert result["classification_decisions"]==0 and result["purchase_credit_eligibility"].startswith("HOLD")
    f=result["facts_document"]["entries"][0]
    assert f["identity"]["owner"]==OWNER and f["identity"]["party"]==OTHER
    assert f["operation"]=="purchase_services" and f["business_link"]=="business"
    assert result["fact_lineage"][0]["treatment"]=="not_decided_requires_independent_recurrence"
    fs=save(d,"built-purchase-facts.json",result["facts_document"])
    recurrence={"format":RECUR_FORMAT,"role":"admin_general","scope":p["scope"],"observed_on":TODAY.isoformat(),
                "profile":p["profile"],"sources":p["sources"],"facts":fs,"history":[],"rules":[]}
    pending=propose_recurrence(d,json.dumps(recurrence).encode(),today=TODAY)
    assert pending["proposed_rows"]==0 and pending["exception_rows"]==3,pending
    # Separately supplied exact approved fiscal treatment, not inferred by
    # the purchase builder, may then close its own ordinary recurrence.
    reader=PacketFiles(d);acts,rev=read_profile(reader,p["profile"],p["scope"],TODAY)
    native,_=raw_inventory(reader,p["sources"],p["scope"],TODAY);facts=read_facts(reader,fs,p["scope"],TODAY,acts,native)
    pin=f["row_pin"];rule={"format":RULE,"subject":{k:p["scope"][k] for k in ("owner","client","profile")},
        "profile_revision":rev,"approved_on":"2026-11-01","valid_from":"2026-11","valid_through":"2027-02",
        "verification":"explicit_standing_criterion_verified","pattern":pattern(native[pin],facts[pin]),
        "treatment":"purchase_candidate_cf","reason":"business_purchase_candidate",
        "amount_mode":"explicit_variable_same_structure","min_total":None,"max_total":None,
        "approval_evidence":save(d,"independent-tax-criterion.txt",b"synthetic independent verified tax treatment")}
    recurrence["rules"]=[save(d,"purchase-treatment-rule.json",rule)]
    decided=propose_recurrence(d,json.dumps(recurrence).encode(),today=TODAY)
    assert decided["proposed_rows"]==1 and decided["proposals"][0]["classification"]["candidate_ars"]=="57.75"
    assert not decided["presentacion_allowed"] and not decided["eligibility_verified"]


@pytest.mark.parametrize("variant",["issuer","receiver","amount","concept","rate","cae","other","credit_note","wrong_date"])
def test_wrong_purchase_document_not_default_to_credit(tmp_path,variant):
    d=tmp_path/"private";o={"number":21,"net":275,"issuer":OTHER,"receiver":OWNER,
                            "concept":"Servicio de mantenimiento diciembre 2026"}
    if variant=="issuer":o["issuer"]="00000000035"
    if variant=="receiver":o["receiver"]="00000000035"
    if variant=="amount":o["net"]=274
    if variant=="concept":o["concept"]="otra compra"
    if variant=="rate":o["rate"]=10.5
    if variant=="cae":o["cae"]="10000000000001"
    if variant=="other":o["other"]=1
    if variant=="credit_note":o["kind"]=3
    if variant=="wrong_date":o["date"]="10/11/2026"
    p=setup(d,docs=[o]);out=run(d,p)
    assert out.get("verified_document_facts",0)==0,out


@pytest.mark.parametrize("case",["supplier_not_covered","no_business_link","expired","wrong_activity","changed_profile",
                                 "unknown_rate","range","ambiguous_criterion","wrong_approval"])
def test_operation_scope_requires_exact_approved_business_rule(tmp_path,case):
    d=tmp_path/"private"
    def mod(p):
        c=p["criteria"][0]
        if case=="supplier_not_covered":c["suppliers"]=["00000000035"]
        if case=="no_business_link":c["business_link"]="unknown"
        if case=="expired":p["valid_through"]="2026-11"
        if case=="wrong_activity":c["activity"]="654321"
        if case=="changed_profile":p["profile_revision"]="f"*64
        if case=="unknown_rate":c["allowed_rates"]=["10.50"]
        if case=="range":c.update(amount_mode="explicit_total_range",min_total="0.00",max_total="300.00")
        if case=="ambiguous_criterion":p["criteria"].append(dict(c,operation="purchase_goods"))
        if case=="wrong_approval":p["verification"]="not_approved"
    p=setup(d,modify=mod);out=run(d,p)
    assert out.get("verified_document_facts",0)==0,out


def test_purchase_nonbusiness_fact_never_auto_excludes(tmp_path):
    d=tmp_path/"private"
    p=setup(d,modify=lambda q:q["criteria"][0].update(operation="non_business_expense",business_link="non_business"))
    r=run(d,p,True)
    assert r["verified_document_facts"]==1 and r["classification_decisions"]==0
    assert r["facts_document"]["entries"][0]["business_link"]=="non_business"


def test_combining_same_scope_sales_and_purchases_does_not_mint_purchase_credit(tmp_path):
    d=tmp_path/"private";sales=setup_sale(d);purchases=setup(d,shared_sale=sales)
    a=build_sale_facts(d,json.dumps(sales).encode(),today=TODAY,include_private_facts=True)
    b=run(d,purchases,True)
    merged=combine_facts(a["facts_document"],b["facts_document"])
    assert len(merged["entries"])==2 and len({x["row_pin"] for x in merged["entries"]})==2
    sources=save(d,"combined-facts.json",merged)
    rules=[save(d,f"sales-rule-{i}.json",v) for i,v in enumerate(a["derived_standing_rules"])]
    rec={"format":RECUR_FORMAT,"role":"admin_general","scope":sales["scope"],"observed_on":TODAY.isoformat(),
         "profile":sales["profile"],"sources":sales["sources"],"facts":sources,"history":[],"rules":rules}
    result=propose_recurrence(d,json.dumps(rec).encode(),today=TODAY)
    assert result["proposed_rows"]==1 and result["proposals"][0]["classification"]["role"]=="ventas_raw"
    assert result["exception_rows"]==2
    wrong=deepcopy(b["facts_document"]);wrong["scope"]["owner"]=OTHER
    with pytest.raises(Exception):combine_facts(a["facts_document"],wrong)
    with pytest.raises(Exception):combine_facts(a["facts_document"],a["facts_document"])


def test_purchase_doc_only_not_add_to_raw_and_duplicates_once(tmp_path):
    d=tmp_path/"private"
    doc={"number":21,"net":275,"issuer":OTHER,"receiver":OWNER,"concept":"Servicio de mantenimiento diciembre 2026"}
    p=setup(d,docs=[doc,doc,dict(doc,number=29)])
    r=run(d,p)
    assert r["verified_document_facts"]==1 and r["identical_document_copies_ignored"]==1,r
    assert any(x["exception"]=="native_purchase_not_in_official_inventory" for x in r["document_exceptions"])


def test_purchase_cli_default_and_private_fact_mode(monkeypatch,capsys):
    from scripts import fiscal_purchase_facts as cli
    calls=[]
    def fake(path,raw,*,include_private_facts):
        calls.append((str(path),raw,include_private_facts));return {"mode":"IVA_PURCHASE_DOCUMENT_FACTS_ONLY"}
    monkeypatch.setattr(cli,"build_purchase_facts",fake)
    for flag in (False,True):
        monkeypatch.setattr(sys,"argv",["fiscal_purchase_facts","--private-dir","/case"]+(["--emit-private-facts"] if flag else []))
        monkeypatch.setattr(sys,"stdin",TextIOWrapper(BytesIO(b"{}")));cli.main()
        assert json.loads(capsys.readouterr().out)["mode"]=="IVA_PURCHASE_DOCUMENT_FACTS_ONLY"
    assert calls==[("/case",b"{}",False),("/case",b"{}",True)]


def test_combined_builder_requires_same_pinned_sources_not_only_same_client(tmp_path):
    from am_hub_fiscal_iva_purchase_facts import build_combined_facts
    d=tmp_path/"private";a=setup_sale(d);b=setup(d,shared_sale=a)
    result=build_combined_facts(d,json.dumps(a).encode(),json.dumps(b).encode(),today=TODAY)
    assert result["disposition"]=="combined_private_facts_only" and len(result["facts_document"]["entries"])==2
    assert result["purchase_classification_decisions"]==0 and len(result["derived_standing_rules"])==1
    b["sources"]["ventas_raw"]["sha256"]="f"*64
    held=build_combined_facts(d,json.dumps(a).encode(),json.dumps(b).encode(),today=TODAY)
    assert held["disposition"]=="held_combined_facts" and "facts_document" not in held


def test_combined_cli_private_output_is_explicit(monkeypatch,capsys):
    from scripts import fiscal_purchase_facts as cli
    called=[]
    monkeypatch.setattr(cli,"read_private",lambda path,name,limit:b"sale")
    monkeypatch.setattr(cli,"build_combined_facts",lambda path,a,b:called.append((str(path),a,b)) or {"mode":"combined"})
    monkeypatch.setattr(sys,"argv",["fiscal_purchase_facts","--private-dir","/case","--combine-sales-packet","sale.json"])
    monkeypatch.setattr(sys,"stdin",TextIOWrapper(BytesIO(b"purchase")))
    with pytest.raises(SystemExit):cli.main()
    assert not called
    monkeypatch.setattr(sys,"argv",["fiscal_purchase_facts","--private-dir","/case","--combine-sales-packet","sale.json","--emit-private-facts"])
    monkeypatch.setattr(sys,"stdin",TextIOWrapper(BytesIO(b"purchase")))
    cli.main();assert json.loads(capsys.readouterr().out)["mode"]=="combined"
    assert called==[("/case",b"sale",b"purchase")]
