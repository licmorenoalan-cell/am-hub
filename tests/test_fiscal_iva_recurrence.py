"""Synthetic recurrence packet, real raw/PDF parsers, no customer data."""
from copy import deepcopy
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import zipfile

import pytest

from am_hub_fiscal_iva_recurrence import (
    FORMAT, PROFILE, FACTS, APPLIED, RULE, PacketFiles, read_profile, read_facts,
    raw_inventory, pattern, canonical_hash, propose_recurrence, fill_prefiling_classifications,
)
from am_hub_fiscal_iva_raw_classification import ReviewedEntry, ReviewManifest, review_manifest
from am_hub_fiscal_iva_prefiling_readiness import (
    FORMAT as PREFILING_FORMAT, SCOPE_NAME, decode_prefiling_scope,
)
from am_hub_fiscal_operator_scope import card_revision
from test_fiscal_iva_documentary_replay import raw, OWNER, OTHER
from test_fiscal_iva_historical_replay import pdf, projection
from test_fiscal_iva_local_check import DDJJ, ACK

TODAY=date(2027,1,4)
CURRENT="2026-12"
PRIOR="2026-11"
CONCEPT="a"*64
CONTEXT="b"*64
CLIENT="DEMO-ACCOUNT";FICHA="DEMO-FICHA"
CUID="00000000035" # Synthetic different counterpart.
ACTIVITY="123456"


def save(directory,name,raw_value):
    data=raw_value if type(raw_value) is bytes else json.dumps(raw_value,ensure_ascii=False).encode()
    path=directory/name;path.write_bytes(data);path.chmod(0o600)
    return {"name":name,"sha256":sha256(data).hexdigest()}


def read(directory,spec):
    return json.loads((directory/spec["name"]).read_bytes())


def change(directory,container,key,transform):
    spec=container[key]
    value=read(directory,spec);transform(value);container[key]=save(directory,spec["name"],value)


def month_raw(side,rows,period,day,modify=None):
    base=raw(side,rows,modify=modify)
    out=BytesIO()
    with zipfile.ZipFile(BytesIO(base)) as original,zipfile.ZipFile(out,"w") as archive:
        f=original.infolist()[0]
        contents=original.read(f).replace(b"2026-12-10",f"{period}-10".encode())
        archive.writestr(f.filename.replace("20270104",day.strftime("%Y%m%d")),contents)
    return out.getvalue()


def make_sources(directory,period,day,*,numbers=(10,11,12),amounts=(100,200,50),modify=None):
    sales=[(1,numbers[0],"ARS",1,amounts[0],Decimal(str(amounts[0]))*Decimal(".21"))]
    purchases=[(1,numbers[1],"ARS",1,amounts[1],Decimal(str(amounts[1]))*Decimal(".21")),
               (11,numbers[2],"ARS",1,amounts[2],0)]
    return {role:save(directory,f"{period}-{role}.zip",month_raw(side,rows,period,day,modify=modify))
            for role,side,rows in (("ventas_raw","ventas",sales),("compras_raw","compras",purchases))}


def profile(directory,sc,day,norm_spec,acts=(ACTIVITY,)):
    return save(directory,sc["period"]+"-profile.json",{
        "format":PROFILE,"scope":sc,"observed_on":day.isoformat(),
        "verification":"registration_and_current_criteria_verified","regime":"IVA_RI",
        "activities":list(acts),"registration_evidence":save(directory,sc["period"]+"-registration.txt",
        b"synthetic registration proof "+sc["period"].encode()),"normative_evidence":norm_spec})


def facts(directory,sc,day,profile_spec,sources,*,omit=(),activity=ACTIVITY,concept=CONCEPT):
    reader=PacketFiles(directory);inventory,_=raw_inventory(reader,sources,sc,day)
    out=[]
    for i,(pin,item) in enumerate(inventory.items()):
        if i in omit:continue
        role=item.classification.role
        kind=item.classification.kind
        op="sale_services" if role=="ventas_raw" else ("purchase_services" if kind==1 else "purchase_goods")
        original=save(directory,f"{sc['period']}-{i}-doc.pdf",pdf(f"synthetic invoice {sc['period']} {i}"))
        out.append({"row_pin":pin,"document":original,"segment":1,
                    "verification":"document_identity_tax_concept_and_link_verified",
                    "identity":item.identity,"tax":item.tax,"activity":activity,"operation":op,
                    "concept_sha256":concept,"business_link":"business","treatment_context_sha256":CONTEXT,
                    "jurisdiction":"NACIONAL"})
    spec=save(directory,sc["period"]+"-facts.json",{"format":FACTS,"scope":sc,"observed_on":day.isoformat(),"entries":out})
    return spec


def make_period(directory,period,day,norm_spec,*,numbers=(10,11,12),amounts=(100,200,50),
                acts=(ACTIVITY,),omit=(),concept=CONCEPT,modify=None):
    sc={"client":CLIENT,"profile":FICHA,"owner":OWNER,"period":period}
    prof=profile(directory,sc,day,norm_spec,acts)
    sources=make_sources(directory,period,day,numbers=numbers,amounts=amounts,modify=modify)
    fact=facts(directory,sc,day,prof,sources,omit=omit,activity=acts[0],concept=concept)
    return {"period":period,"observed_on":day.isoformat(),"profile":prof,"sources":sources,"facts":fact}


def accepted(directory,episode,*,treatment_override=None,omit=()):
    sc={"client":CLIENT,"profile":FICHA,"owner":OWNER,"period":episode["period"]}
    day=date.fromisoformat(episode["observed_on"])
    reader=PacketFiles(directory);acts,rev=read_profile(reader,episode["profile"],sc,day)
    old,_=raw_inventory(reader,episode["sources"],sc,day)
    fs=read_facts(reader,episode["facts"],sc,day,acts,old)
    period=sc["period"]
    reference="9999999990" if period==PRIOR else "9999999991"
    filed=date(2026,12,15) if period==PRIOR else date(2026,11,15)
    ddjj=DDJJ.replace("202611",period.replace("-","")).replace("15/12/2026",filed.strftime("%d/%m/%Y"))
    ddjj=ddjj.replace("9999999990",reference)
    ack=ACK.replace("2026-11",period).replace("2026-12-15",filed.isoformat()).replace("9999999990",reference)
    detail=save(directory,period+"-ddjj.pdf",pdf(ddjj));receipt=save(directory,period+"-acuse.pdf",pdf(ack))
    readback=save(directory,period+"-itemlevel-export.txt",b"synthetic item-level readback "+period.encode())
    entries=[]
    for i,(pin,f) in enumerate(fs.items()):
        if i in omit:continue
        item=old[pin];role=item.classification.role;kind=item.classification.kind
        treatment,reason=("sale_debit","business_sale") if role=="ventas_raw" else (
            ("purchase_candidate_cf","business_purchase_candidate") if kind==1 else
            ("included_no_credit","business_purchase_no_credit"))
        if treatment_override and role=="compras_raw" and kind==1:treatment,reason=treatment_override
        line=save(directory,f"{period}-{i}-applied.json",{
            "format":"AMHUB-IVA-APPLIED-LINE-1","scope":sc,"reference":reference,"row_pin":pin,
            "identity":item.identity,"tax":item.tax,"document_sha256":f.evidence,"segment":f.segment,
            "activity":f.activity,"operation":f.operation,"concept_sha256":f.concept,
            "business_link":f.business,"treatment_context_sha256":f.treatment_context,
            "treatment":treatment,"reason":reason,"verification":"item_treatment_readback_verified",
            "readback":readback})
        entries.append({"row_pin":pin,"document_sha256":f.evidence,"segment":f.segment,
                        "fact_revision":canonical_hash({"fact":f.__dict__,"identity":item.identity,"tax":item.tax}),
                        "profile_revision":rev,"verification":"applied_row_treatment_verified",
                        "treatment":treatment,"reason":reason,"line_evidence":line})
    episode["applied_items"]=save(directory,period+"-applied-items.json",{
        "format":APPLIED,"scope":sc,"accepted_on":filed.isoformat(),"status":"accepted_item_level_latest_verified",
        "status_checked_on":TODAY.isoformat(),"status_evidence":save(directory,period+"-version-status.txt",
                    b"synthetic latest accepted version readback "+period.encode()),
        "reference":reference,"detail":detail,"receipt":receipt,"entries":entries})


def setup(directory,*,history=True,omit_current=(),omit_prior=(),current_acts=(ACTIVITY,),
          current_concept=CONCEPT,prior_norm_changed=False,prior_omit_applied=(),current_modify=None,
          current_numbers=(20,21,22)):
    directory.mkdir(mode=0o700)
    norm=save(directory,"norm.txt",b"synthetic normative review context")
    c=make_period(directory,CURRENT,TODAY,norm,numbers=current_numbers,amounts=(150,275,60),
                  acts=current_acts,omit=omit_current,concept=current_concept,modify=current_modify)
    sc={"client":CLIENT,"profile":FICHA,"owner":OWNER,"period":CURRENT}
    p={"format":FORMAT,"role":"admin_general","scope":sc,"observed_on":TODAY.isoformat(),
       **{k:c[k] for k in ("profile","sources","facts")},"history":[],"rules":[]}
    if history:
        old_norm=save(directory,"old-norm.txt",b"synthetic previous normative context") if prior_norm_changed else norm
        h=make_period(directory,PRIOR,date(2026,12,2),old_norm,numbers=(10,11,12),amounts=(100,200,50),omit=omit_prior)
        accepted(directory,h,omit=prior_omit_applied);p["history"].append(h)
    return p,norm


def add_rule(directory,p,*,kind=1,role="compras_raw",treatment="purchase_candidate_cf",
             reason="business_purchase_candidate",valid_from="2026-10",valid_through="2027-02",
             bounds=None,pattern_change=None,profile_revision=None,approval_on="2026-11-01",name="rule.json"):
    reader=PacketFiles(directory);sc=p["scope"];acts,rev=read_profile(reader,p["profile"],sc,TODAY)
    inventory,_=raw_inventory(reader,p["sources"],sc,TODAY)
    fs=read_facts(reader,p["facts"],sc,TODAY,acts,inventory)
    pin=next(pin for pin,item in inventory.items() if item.classification.kind==kind and item.classification.role==role)
    pat=pattern(inventory[pin],fs[pin])
    if pattern_change:pattern_change(pat)
    criteria={"format":RULE,"subject":{k:sc[k] for k in ("owner","client","profile")},
        "profile_revision":profile_revision or rev,"approved_on":approval_on,"valid_from":valid_from,
        "valid_through":valid_through,"verification":"explicit_standing_criterion_verified","pattern":pat,
        "treatment":treatment,"reason":reason,
        "amount_mode":"explicit_total_range" if bounds else "explicit_variable_same_structure",
        "min_total":bounds[0] if bounds else None,"max_total":bounds[1] if bounds else None,
        "approval_evidence":save(directory,name+"-approval.txt",b"synthetic explicit approval "+name.encode())}
    p["rules"].append(save(directory,name,criteria))


def run(directory,p):
    out=propose_recurrence(directory,json.dumps(p).encode(),today=TODAY)
    held(out)
    return out


def held(out):
    assert out["calculation"]=="HOLD"
    assert not any(out[k] for k in ("presentacion_allowed","import_allowed","vep_allowed","draft_allowed",
                                   "payment_allowed","external_actions","authority_verified","eligibility_verified"))
    encoded=json.dumps(out)
    assert all(x not in encoded for x in (OWNER,OTHER,CLIENT,FICHA,CONCEPT,CONTEXT,"9999999990"))


def test_prior_exact_document_reuse_variable_amount_and_manifest_compatibility(tmp_path):
    d=tmp_path/"private";p,_=setup(d)
    before={f.name:sha256(f.read_bytes()).hexdigest() for f in d.iterdir()}
    out=run(d,p)
    assert out["disposition"]=="recurrence_proposals_complete",out
    assert out["proposed_rows"]==3 and out["exception_rows"]==0
    assert out["classification_counts"]=={"sale_debit":1,"purchase_candidate_cf":1,"included_no_credit":1}
    by={r["classification"]["treatment"]:r for r in out["proposals"]}
    assert by["purchase_candidate_cf"]["classification"]["candidate_ars"]=="57.75"
    assert by["sale_debit"]["classification"]["candidate_ars"]=="31.50"
    for row in out["proposals"]:
        assert row["lineage"]["basis"][0]["period"]==PRIOR
        assert row["classification"]["evidence_sha256"]==canonical_hash(row["lineage"])
        assert row["lineage"]["basis"][0]["basis"]=="prior_item"
    entries=tuple(ReviewedEntry(**dict(e,source_native_vat=Decimal(e["source_native_vat"]),candidate_ars=Decimal(e["candidate_ars"])))
              for e in out["classifications"])
    sources={k:(d/v["name"]).read_bytes() for k,v in p["sources"].items()}
    manifest=ReviewManifest(OWNER,CURRENT,tuple((k,v["sha256"]) for k,v in p["sources"].items()),
                            (("ventas_raw","c"*64),("compras_raw","d"*64)),p["profile"]["sha256"],TODAY,TODAY,entries)
    check=review_manifest(files=sources,manifest=manifest,as_of=TODAY)
    assert check["disposition"]=="classification_complete_unverified",check
    assert not check["eligibility_verified"] and not check["presentacion_allowed"]
    assert before=={f.name:sha256(f.read_bytes()).hexdigest() for f in d.iterdir()}


def test_missing_current_document_only_holds_affected_row(tmp_path):
    d=tmp_path/"private";p,_=setup(d,omit_current=(1,))
    out=run(d,p)
    assert out["proposed_rows"]==2 and out["exception_counts"]=={"document_facts_missing_or_unverified":1}


def test_no_history_and_no_rules_never_guess(tmp_path):
    d=tmp_path/"private";p,_=setup(d,history=False)
    out=run(d,p)
    assert out["proposed_rows"]==0 and out["exception_counts"]=={"no_verified_recurring_pattern":3}


@pytest.mark.parametrize("case",["unknown_concept","activity_changed","norm_changed","prior_fact_missing","prior_item_missing"])
def test_history_not_blindly_reused(tmp_path,case):
    d=tmp_path/"private";kwargs={}
    if case=="unknown_concept":kwargs["current_concept"]="f"*64
    if case=="activity_changed":kwargs["current_acts"]=("654321",)
    if case=="norm_changed":kwargs["prior_norm_changed"]=True
    if case=="prior_fact_missing":kwargs["omit_prior"]=(1,)
    if case=="prior_item_missing":kwargs["prior_omit_applied"]=(1,)
    p,_=setup(d,**kwargs);out=run(d,p)
    assert out["exception_rows"]>=1 and out["proposed_rows"]<3
    if case in ("prior_fact_missing","prior_item_missing"):
        assert out["proposed_rows"]==2 and out["exception_rows"]==1


def test_conflicting_item_history_holds_only_pattern(tmp_path):
    d=tmp_path/"private";p,norm=setup(d)
    h=make_period(d,"2026-10",date(2026,11,2),norm,numbers=(1,2,3),amounts=(90,180,35))
    accepted(d,h,treatment_override=("included_no_credit","business_purchase_no_credit"));p["history"].append(h)
    out=run(d,p)
    assert out["proposed_rows"]==2 and out["exception_counts"]=={"conflicting_item_or_standing_treatments":1}


def test_valid_standing_rule_auto_proposes_current_amount_without_history(tmp_path):
    d=tmp_path/"private";p,_=setup(d,history=False);add_rule(d,p)
    out=run(d,p)
    assert out["proposed_rows"]==1 and out["exception_rows"]==2
    result=out["proposals"][0]
    assert result["classification"]["candidate_ars"]=="57.75" and result["lineage"]["basis"][0]["basis"]=="standing_criterion"


@pytest.mark.parametrize("case",["expired","future","amount","wrong_party","wrong_concept","changed_profile","future_approval","conflict"])
def test_standing_rule_expiry_scope_threshold_and_conflicts(tmp_path,case):
    d=tmp_path/"private";p,_=setup(d,history=(case=="conflict"))
    kw={}
    if case=="expired":kw["valid_through"]="2026-11"
    if case=="future":kw["valid_from"]="2027-01"
    if case=="amount":kw["bounds"]=("0.00","300.00")
    if case=="wrong_party":kw["pattern_change"]=lambda x:x.update(party=CUID)
    if case=="wrong_concept":kw["pattern_change"]=lambda x:x.update(concept="f"*64)
    if case=="changed_profile":kw["profile_revision"]="e"*64
    if case=="future_approval":kw["approval_on"]="2027-01-05"
    if case=="conflict":kw.update(treatment="included_no_credit",reason="business_purchase_no_credit")
    add_rule(d,p,**kw);out=run(d,p)
    if case=="future_approval":assert out["disposition"]=="held_packet"
    elif case=="conflict":assert out["exception_counts"]=={"conflicting_item_or_standing_treatments":1}
    else:assert out["proposed_rows"]==0


@pytest.mark.parametrize("change_case",["scope_owner","scope_client","scope_profile","scope_period","role","stale",
      "wrong_raw_pin","wrong_fact_pin","duplicate_fact",
      "document_reuse","unknown_registration","profile_wrong_scope","missing_receipt","wrong_reference",
      "aggregate_only","stale_status","status_as_receipt","line_as_receipt","line_identity_mismatch","prior_readback_as_aggregate","prior_wrong_treatment",
      "duplicate_history","wrong_history_source","duplicate_rule","unsafe_file_mode","symlink","duplicate_json"])
def test_malformed_packet_fail_closed_without_partial_proposals(tmp_path,change_case):
    d=tmp_path/"private";p,_=setup(d)
    h=p["history"][0]
    if change_case=="scope_owner":p["scope"]["owner"]=OTHER
    if change_case=="scope_client":p["scope"]["client"]="DEMO-OTHER"
    if change_case=="scope_profile":p["scope"]["profile"]="DEMO-OTHER"
    if change_case=="scope_period":p["scope"]["period"]="2027-01"
    if change_case=="role":p["role"]="admin"
    if change_case=="stale":p["observed_on"]="2027-01-03"
    if change_case=="wrong_raw_pin":p["sources"]["compras_raw"]["sha256"]="c"*64
    if change_case=="wrong_fact_pin":p["facts"]["sha256"]="c"*64
    if change_case=="duplicate_fact":
        change(d,p,"facts",lambda x:x["entries"].append(deepcopy(x["entries"][0])))
    if change_case=="document_identity_mismatch":
        change(d,p,"facts",lambda x:x["entries"][0]["identity"].update(number=1000))
    if change_case=="document_tax_mismatch":
        change(d,p,"facts",lambda x:x["entries"][0]["tax"].update({"Total IVA":"1.00"}))
    if change_case=="document_reuse":
        change(d,p,"facts",lambda x:x["entries"][1].update(document=x["entries"][0]["document"]))
    if change_case=="wrong_activity":
        change(d,p,"facts",lambda x:x["entries"][0].update(activity="654321"))
    if change_case=="unknown_registration":
        change(d,p,"profile",lambda x:x.update(verification="not_verified"))
    if change_case=="profile_wrong_scope":
        change(d,p,"profile",lambda x:x["scope"].update(owner=OTHER))
    if change_case=="missing_receipt":
        change(d,h,"applied_items",lambda x:x.pop("receipt"))
    if change_case=="wrong_reference":
        change(d,h,"applied_items",lambda x:x.update(reference="9999999999"))
    if change_case=="aggregate_only":
        change(d,h,"applied_items",lambda x:x.update(status="aggregate_ddjj_only"))
    if change_case=="stale_status":
        change(d,h,"applied_items",lambda x:x.update(status_checked_on="2027-01-03"))
    if change_case=="status_as_receipt":
        change(d,h,"applied_items",lambda x:x.update(status_evidence=x["receipt"]))
    if change_case=="line_as_receipt":
        change(d,h,"applied_items",lambda x:x["entries"][0].update(line_evidence=x["receipt"]))
    if change_case in ("line_identity_mismatch","prior_readback_as_aggregate"):
        def alter(x):
            receipt=x["receipt"];entry=x["entries"][0]
            if change_case=="line_identity_mismatch":change(d,entry,"line_evidence",lambda v:v["identity"].update(pv=999))
            else:change(d,entry,"line_evidence",lambda v:v.update(readback=receipt))
        change(d,h,"applied_items",alter)
    if change_case=="prior_wrong_treatment":
        change(d,h,"applied_items",lambda x:x["entries"][0].update(treatment="purchase_candidate_cf"))
    if change_case=="duplicate_history":p["history"].append(deepcopy(h))
    if change_case=="wrong_history_source":h["sources"]["compras_raw"]=p["sources"]["compras_raw"]
    if change_case=="duplicate_rule":add_rule(d,p);p["rules"].append(p["rules"][0])
    if change_case=="unsafe_file_mode":(d/p["facts"]["name"]).chmod(0o644)
    if change_case=="symlink":
        target=d/p["facts"]["name"];other=d/"other.json";target.rename(other);target.symlink_to(other)
    if change_case=="duplicate_json":
        out=propose_recurrence(d,json.dumps(p).encode().replace(b'{"format"',b'{"role":"admin_general","format"',1),today=TODAY);held(out)
    else:out=run(d,p)
    assert out["disposition"]=="held_packet" and "proposals" not in out,out


def test_reused_invoice_serial_is_not_a_recurring_new_invoice(tmp_path):
    d=tmp_path/"private";p,_=setup(d,current_numbers=(10,21,22));out=run(d,p)
    assert out["exception_counts"]=={"invoice_identity_already_in_prior_period":1} and out["proposed_rows"]==2


@pytest.mark.parametrize("variant",["alias","arithmetic","tax_pattern"])
def test_objective_source_or_changed_tax_structure_holds(tmp_path,variant):
    def modify(r):
        if r["Número Desde"]=="21":
            if variant=="alias":r["Tipo Doc. Receptor"]="86"
            if variant=="arithmetic":r["Imp. Total"]="332,76"
            if variant=="tax_pattern":
                r["Otros Tributos"]="1,00";r["Imp. Total"]="333,75"
    d=tmp_path/"private";p,_=setup(d,current_modify=modify);out=run(d,p)
    assert out["proposed_rows"]==2 and out["exception_rows"]==1


def prefiling_packet(case_dir,p):
    case_dir.mkdir(mode=0o700)
    s=json.loads(projection());del s["sequence"],s["reference"]
    s["reviewed_card_revision"]=card_revision(s["cards"][0])
    sc=save(case_dir,SCOPE_NAME,s)
    return {"format":PREFILING_FORMAT,"role":"admin_general","scope_sha256":sc["sha256"],"period":CURRENT,
            "observed_on":TODAY.isoformat(),"reviewed_on":TODAY.isoformat(),
            "unfiled_review":{"status":"unfiled_observed","observed_on":TODAY.isoformat(),"sha256":"9"*64},
            "profile_review_sha256":p["profile"]["sha256"],
            "files":{role:dict(spec,review_sha256=pin) for (role,spec),pin in zip(p["sources"].items(),["c"*64,"d"*64])},
            "classifications":[]}


def test_prefiling_merge_fills_only_missing_retains_explicit_holds(tmp_path,monkeypatch):
    d=tmp_path/"private";p,_=setup(d,omit_current=(1,))
    c=tmp_path/"case";m=prefiling_packet(c,p)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    initial=run(d,p);existing=deepcopy(initial["proposals"][0]["classification"])
    existing.update(treatment="hold",reason="pending_business_review",candidate_ars="0.00",evidence_sha256=None)
    m["classifications"]=[existing]
    filled=fill_prefiling_classifications(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY)
    held(filled);assert filled["disposition"]=="prefiling_classification_patch_only",filled
    assert filled["existing_retained"]==1 and filled["new_proposals"]==1 and filled["new_holds"]==1
    assert filled["structural_prefiling_review"]["classification_review"]["classification_counts"]["hold"]==2
    assert len({e["row_pin"] for e in filled["classifications"]})==3
    assert next(e for e in filled["classifications"] if e["row_pin"]==existing["row_pin"])==existing


def test_prefiling_merge_conflict_does_not_replace_current_item(tmp_path,monkeypatch):
    d=tmp_path/"private";p,_=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    result=run(d,p);entry=next(deepcopy(e) for e in result["classifications"] if e["treatment"]=="purchase_candidate_cf")
    entry.update(treatment="included_no_credit",reason="business_purchase_no_credit",candidate_ars="0.00")
    m["classifications"]=[entry]
    out=fill_prefiling_classifications(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY)
    held(out);assert out["disposition"]=="explicit_current_conflicts" and out["conflict_count"]==1
    assert "classifications" not in out


@pytest.mark.parametrize("mutation",["duplicate","wrong_source","wrong_profile","wrong_scope"])
def test_prefiling_merge_never_combines_different_or_duplicate_inventory(tmp_path,monkeypatch,mutation):
    d=tmp_path/"private";p,_=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    if mutation=="duplicate":
        entry=run(d,p)["classifications"][0];m["classifications"]=[entry,entry]
    if mutation=="wrong_source":m["files"]["compras_raw"]["name"]="wrong.zip"
    if mutation=="wrong_profile":m["profile_review_sha256"]="f"*64
    if mutation=="wrong_scope":m["scope_sha256"]="f"*64
    out=fill_prefiling_classifications(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY)
    held(out);assert out["disposition"]=="held_prefiling_patch" and "classifications" not in out


def test_local_cli_dispatch_and_no_extra_mode(monkeypatch,capsys):
    from io import TextIOWrapper
    import sys
    from scripts import fiscal_recurrence_review as cli
    called=[]
    def fake(path,packet):
        called.append((str(path),packet));return {"mode":"IVA_RECURRENCE_PROPOSALS_ONLY"}
    monkeypatch.setattr(cli,"propose_recurrence",fake)
    monkeypatch.setattr(sys,"argv",["fiscal_recurrence_review","--private-dir","/private"])
    monkeypatch.setattr(sys,"stdin",TextIOWrapper(BytesIO(b"{}")))
    cli.main();assert json.loads(capsys.readouterr().out)=={"mode":"IVA_RECURRENCE_PROPOSALS_ONLY"}
    assert called==[("/private",b"{}")]
    monkeypatch.setattr(sys,"argv",["fiscal_recurrence_review","--private-dir","/private","--prefiling-case-dir","/case"])
    with pytest.raises(SystemExit):cli.main()


@pytest.mark.parametrize("variant",["identity","tax","activity","verification","document_pin","non_document"])
def test_isolated_current_document_errors_do_not_block_other_matches(tmp_path,variant):
    d=tmp_path/"private";p,_=setup(d)
    def alter(payload):
        item=payload["entries"][0]
        if variant=="identity":item["identity"]["number"]=999
        if variant=="tax":item["tax"]["Total IVA"]="0.01"
        if variant=="activity":item["activity"]="654321"
        if variant=="verification":item["verification"]="unverified_ocr"
        if variant=="document_pin":item["document"]["sha256"]="9"*64
        if variant=="non_document":item["document"]=save(d,"summary.txt",b"not an original invoice")
    change(d,p,"facts",alter)
    result=run(d,p)
    assert result["proposed_rows"]==2 and result["exception_rows"]==1,result


@pytest.mark.parametrize("gate",["official_only_explicit","documentary_compared_only","HOLD_purchase_source_exceptions","changed","missing"])
def test_prefiling_patch_passes_same_optional_drive_gate_both_times(tmp_path,monkeypatch,gate):
    from am_hub_fiscal_iva_prefiling_readiness import review_prefiling_packet as original
    d=tmp_path/"private";p,_=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    policy=tmp_path/"policy";policy.mkdir(mode=0o700)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    calls=[]
    def gate_review(case_dir,src,manifest,*,today,drive_manifest_bytes,drive_policy_dir):
        calls.append((drive_manifest_bytes,drive_policy_dir))
        review=original(case_dir,src,manifest,today=today)
        if gate!="missing":
            status=("official_only_explicit" if len(calls)==1 else "HOLD_purchase_source_exceptions") if gate=="changed" else gate
            review.update(purchase_source_gate=status,purchase_source_review={"disposition":status})
        return review
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.review_prefiling_packet",gate_review)
    result=fill_prefiling_classifications(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY,
                                        drive_manifest_bytes=b"private gate",drive_policy_dir=policy)
    held(result)
    if gate in ("changed","missing"):
        assert result["disposition"]=="held_prefiling_patch" and "classifications" not in result
    elif gate=="HOLD_purchase_source_exceptions":
        assert result["disposition"]=="prefiling_classification_patch_purchase_source_hold"
        assert result["purchase_source_gate"]==gate and len(result["classifications"])==3
    else:
        assert result["disposition"]=="prefiling_classification_patch_only" and result["purchase_source_gate"]==gate
    assert calls==[(b"private gate",policy)]*(1 if gate=="missing" else 2)


def test_drive_policy_without_manifest_is_rejected(tmp_path):
    d=tmp_path/"private";p,_=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    out=fill_prefiling_classifications(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY,drive_policy_dir=c)
    held(out);assert out["disposition"]=="held_prefiling_patch" and "classifications" not in out


def test_prefiling_patch_carries_separate_drive_capture_dir_both_times(tmp_path,monkeypatch):
    from am_hub_fiscal_iva_prefiling_readiness import review_prefiling_packet as original
    d=tmp_path/"private";p,_=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    policy=tmp_path/"policy";policy.mkdir(mode=0o700)
    capture=tmp_path/"capture";capture.mkdir(mode=0o700)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    calls=[]
    def gate_review(case_dir,src,manifest,*,today,drive_manifest_bytes,drive_policy_dir,drive_source_dir):
        calls.append((drive_manifest_bytes,drive_policy_dir,drive_source_dir))
        review=original(case_dir,src,manifest,today=today)
        review.update(purchase_source_gate="documentary_compared_only",purchase_source_review={"disposition":"documentary_compared_only"})
        return review
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.review_prefiling_packet",gate_review)
    result=fill_prefiling_classifications(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY,
                  drive_manifest_bytes=b"private gate",drive_policy_dir=policy,drive_source_dir=capture)
    held(result)
    assert result["disposition"]=="prefiling_classification_patch_only"
    assert calls==[(b"private gate",policy,capture)]*2


def test_recurring_official_only_policy_no_monthly_drive_manifest(tmp_path,monkeypatch):
    from am_hub_fiscal_drive_purchases import POLICY_FORMAT,POLICY_NAME
    d=tmp_path/"private";p,_=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    registry=tmp_path/"registry";registry.mkdir(mode=0o700)
    selected=p["scope"]
    policy=dict(format=POLICY_FORMAT,clients=[dict(client=selected["client"],profile=selected["profile"],
            cuit=selected["owner"],decision="official_only",folder_id=None,review_sha256="a"*64)])
    raw=json.dumps(policy).encode()
    (registry/POLICY_NAME).write_bytes(raw);(registry/POLICY_NAME).chmod(0o600)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    result=fill_prefiling_classifications(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY,
                                         drive_policy_dir=registry)
    held(result)
    assert result["disposition"]=="prefiling_classification_patch_only"
    assert result["purchase_source_gate"]=="official_only_explicit"
