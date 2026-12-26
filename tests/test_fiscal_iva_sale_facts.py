"""Synthetic native PDF originals, real source parsers and no customer data."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from copy import deepcopy
from hashlib import sha256
import json
import sys

import pytest
from reportlab.pdfgen import canvas

from am_hub_fiscal_iva_sale_facts import (
    FORMAT,DOCUMENTS,POLICY,APPROVAL,build_sale_facts,invoice_lines,_native_sale,
)
from am_hub_fiscal_iva_recurrence import PacketFiles,read_profile,raw_inventory,propose_recurrence,FORMAT as RECUR_FORMAT
from am_hub_fiscal_iva_raw_classification import ReviewedEntry,ReviewManifest,review_manifest
from test_fiscal_iva_recurrence import save,profile,make_sources,change,TODAY,CURRENT,ACTIVITY,CLIENT,FICHA,OWNER,OTHER
from test_fiscal_iva_documentary_replay import raw
from test_fiscal_iva_prefiling_readiness import FORMAT as PREFILING_FORMAT


CTX="b"*64
AUTH="10000000000000"


def argentino(value):
    return f"{Decimal(value):.2f}".replace(".",",")


def render(invoice_list):
    """PDF native layout with real positioned columns for pypdf layout reader."""
    buf=BytesIO();c=canvas.Canvas(buf,invariant=True)
    columns=[20,290,335,385,445,485,535,580]
    # PDF page width > standard A4 for synthetic layout to avoid truncation.
    c.setPageSize((760,850))
    for opts in invoice_list:
        o=dict(opts);concept=o.get("concept","Servicios profesionales diciembre 2026")
        net=Decimal(str(o.get("net",150)));rate=Decimal(str(o.get("rate",21)))
        vat=Decimal(str(o.get("vat",net*rate/100)));total=Decimal(str(o.get("total",net+vat)))
        number=o.get("number",20);kind=o.get("kind",1)
        lines=[
            "ORIGINAL",
            "A FACTURA",
            "COD. "+f"{kind:02d}",
            "Punto de Venta: 00001 Comp. Nro: "+f"{number:08d}",
            "Fecha de Emisión: "+o.get("date","10/12/2026"),
            o.get("issuer_label","CUIT del emisor: ")+o.get("issuer",OWNER),
            o.get("receiver_label","CUIT del receptor: ")+o.get("receiver",OTHER),
            "Moneda: "+o.get("currency","ARS"),
            "CAE N°: "+o.get("cae",AUTH),
            "Fecha de Vto. de CAE: 20/12/2026",
            "Comprobante Autorizado",
            "Importe Neto Gravado: $ "+argentino(net),
            "Importe Otros Tributos: $ "+argentino(o.get("other",0)),
        ]
        for r in ("27","21","10.5","5","2.5","0"):
            lines.append("IVA "+r+"%: $ "+argentino(vat if Decimal(r)==rate else 0))
        lines.append("Importe Total: $ "+argentino(total))
        c.setFont("Courier",8)
        for idx,line in enumerate(lines):c.drawString(20,820-idx*14,line)
        c.drawString(20,510,"Código Producto / Servicio Cantidad U. medida Precio Unit. % Bonif Subtotal Alicuota IVA Subtotal c/IVA")
        for j,line in enumerate(o.get("items",[(concept,"1,00","unidades",argentino(net),"0,00",
                                                argentino(net),argentino(rate)+"%",argentino(total))])):
            for x,v in zip(columns,line):c.drawString(x,490-j*15,v)
        if o.get("extra_line"):
            c.drawString(20,460,o["extra_line"])
        if not o.get("no_stop"):
            c.drawString(20,420,"Importe Neto Gravado: $ "+argentino(net))
        if o.get("qr_url"):c.linkURL(o["qr_url"],(24,24,80,80),relative=0)
        c.showPage()
    c.save();return buf.getvalue()


def setup(directory,*,docs=None,acts=(ACTIVITY,),policy_changes=None,source_modify=None,coverage="complete",
          partial_docs=None):
    directory.mkdir(mode=0o700)
    s={"client":CLIENT,"profile":FICHA,"owner":OWNER,"period":CURRENT}
    norm=save(directory,"norm.txt",b"synthetic current normative review")
    prof=profile(directory,s,TODAY,norm,acts)
    sources=make_sources(directory,CURRENT,TODAY,numbers=(20,21,22),amounts=(150,275,60),modify=source_modify)
    _,rev=read_profile(PacketFiles(directory),prof,s,TODAY)
    criterion={"operation":"sale_services","concept_templates":["Servicios profesionales {month_year}"],
               "customer_mode":"all_verified_customer_cuit","customers":[],"allowed_rates":["21.00"],
               "amount_mode":"explicit_variable_same_structure","min_total":None,"max_total":None,
               "treatment_context_sha256":CTX}
    policy={"format":POLICY,"subject":{k:s[k] for k in ("client","profile","owner")},
            "profile_revision":rev,"activity":ACTIVITY,"approved_on":"2026-11-01","valid_from":"2026-11",
            "valid_through":"2027-03","verification":"explicit_scope_approved_sole_activity_sales",
            "approval_evidence":None,"criteria":[criterion]}
    if policy_changes:policy_changes(policy)
    from am_hub_fiscal_iva_recurrence import canonical_hash
    approved={"format":APPROVAL,**{k:policy[k] for k in ("subject","profile_revision","activity","approved_on","valid_from","valid_through")},
              "criteria_sha256":canonical_hash(policy["criteria"]),"verification":"explicit_standing_scope_reviewed",
              "source_evidence":save(directory,"approval.txt",b"synthetic explicit recurring operation rule")}
    policy["approval_evidence"]=save(directory,"approved-scope.json",approved)
    policy_spec=save(directory,"sale-policy.json",policy)
    saved=[]
    if docs is None:docs=[render([{}])]
    for i,doc in enumerate(docs):
        payload=doc if type(doc) is bytes else render(doc)
        saved.append({"file":save(directory,f"invoice-{i}.pdf",payload),"mime":"application/pdf"})
    if partial_docs:saved.extend(partial_docs(directory))
    snapshot=save(directory,"sale-snapshot.json",{"format":DOCUMENTS,"scope":s,"observed_on":TODAY.isoformat(),
                  "coverage":coverage,"documents":saved})
    return {"format":FORMAT,"role":"admin_general","scope":s,"observed_on":TODAY.isoformat(),"profile":prof,
            "sources":sources,"document_snapshot":snapshot,"policy":policy_spec}


def run(d,p,*,private=False):
    out=build_sale_facts(d,json.dumps(p).encode(),today=TODAY,include_private_facts=private)
    assert out["calculation"]=="HOLD"
    assert not any(out[k] for k in ("presentacion_allowed","import_allowed","vep_allowed","draft_allowed","payment_allowed",
                                    "authority_verified","eligibility_verified","external_actions"))
    if not private:
        serial=json.dumps(out)
        assert all(v not in serial for v in (OWNER,OTHER,CLIENT,FICHA,"Servicios profesionales"))
    return out


def test_native_original_auto_build_and_recurrence_roundtrip(tmp_path):
    d=tmp_path/"private";p=setup(d)
    result=run(d,p,private=True)
    assert result["proposed_rows"]==1 and result["exception_rows"]==0,result
    assert result["purchases_left_to_independent_flow"]==2 and result["disposition"]=="sole_activity_sale_proposals_complete"
    proposal=result["classifications"][0]
    assert proposal["treatment"]=="sale_debit" and proposal["candidate_ars"]=="31.50"
    fs=save(d,"facts-built.json",result["facts_document"])
    rs=[save(d,f"derived-{i}.json",rule) for i,rule in enumerate(result["derived_standing_rules"])]
    rec={"format":RECUR_FORMAT,"role":"admin_general","scope":p["scope"],"observed_on":TODAY.isoformat(),
         "profile":p["profile"],"sources":p["sources"],"facts":fs,"rules":rs,"history":[]}
    repeated=propose_recurrence(d,json.dumps(rec).encode(),today=TODAY)
    assert repeated["proposed_rows"]==1 and repeated["exception_rows"]==2,repeated
    assert repeated["proposals"][0]["classification"]["candidate_ars"]=="31.50"
    assert not repeated["presentacion_allowed"]


def test_default_output_omits_private_document_facts_and_stable_lineage(tmp_path):
    d=tmp_path/"private";p=setup(d)
    before={x.name:sha256(x.read_bytes()).hexdigest() for x in d.iterdir()}
    a=run(d,p);b=run(d,p)
    assert a==b and a["proposed_rows"]==1
    assert not {"facts_document","derived_standing_rules"}.intersection(a)
    assert a["classifications"][0]["evidence_sha256"]==__import__("am_hub_fiscal_iva_recurrence",fromlist=["canonical_hash"]).canonical_hash(a["proposals"][0]["lineage"])
    assert before=={x.name:sha256(x.read_bytes()).hexdigest() for x in d.iterdir()}


@pytest.mark.parametrize("variant",["wrong_concept","wrong_customer","unknown_rate","tax_threshold","two_criteria",
                                  "expired","approval_future","profile_mismatch","multi_activity","unknown_verification",
                                  "invalid_template"])
def test_policy_must_be_explicit_and_current(tmp_path,variant):
    d=tmp_path/"private";acts=(ACTIVITY,)
    if variant=="multi_activity":acts=(ACTIVITY,"654321")
    def modify(p):
        c=p["criteria"][0]
        if variant=="wrong_concept":c["concept_templates"]=["reparación {month_year}"]
        if variant=="wrong_customer":c.update(customer_mode="listed_customer_cuit",customers=["00000000035"])
        if variant=="unknown_rate":c["allowed_rates"]=["10.50"]
        if variant=="tax_threshold":c.update(amount_mode="explicit_total_range",min_total="0.00",max_total="100.00")
        if variant=="two_criteria":p["criteria"].append(dict(c,operation="sale_goods"))
        if variant=="expired":p["valid_through"]="2026-11"
        if variant=="approval_future":p["approved_on"]="2027-01-05"
        if variant=="profile_mismatch":p["profile_revision"]="f"*64
        if variant=="unknown_verification":p["verification"]="one_period_only"
        if variant=="invalid_template":c["concept_templates"]=["servicios {arbitrary}"]
    p=setup(d,acts=acts,policy_changes=modify)
    result=run(d,p)
    assert result.get("proposed_rows",0)==0,result


@pytest.mark.parametrize("opts",[
    {"concept":"Servicios profesionales enero 2027"},{"net":151},{"total":181.51},
    {"receiver":"00000000035"},{"issuer":"00000000035"},{"cae":"10000000000001"},
    {"currency":"USD"},{"kind":3},{"date":"10/11/2026"},{"rate":10.5},
    {"other":1},{"extra_line":"Texto extraño en detalle"},{"no_stop":True},
    {"items":[("Servicios profesionales diciembre 2026","2,00","unidades","150,00","0,00","150,00","21,00%","181,50")]},
])
def test_current_document_conflicts_not_inferred_from_raw_or_filename(tmp_path,opts):
    d=tmp_path/"private";p=setup(d,docs=[render([opts])])
    out=run(d,p)
    assert out.get("proposed_rows",0)==0,out


def test_multicopy_native_same_invoice_not_multiple_operations(tmp_path):
    d=tmp_path/"private";p=setup(d,docs=[render([{}, {}, {}])])
    out=run(d,p)
    assert out["proposed_rows"]==1 and out["identical_document_copies_ignored"]==2,out


def test_conflicting_native_concept_even_same_amount_blocks_identity(tmp_path):
    d=tmp_path/"private";p=setup(d,docs=[render([{}, {"concept":"Otra operación"}])])
    out=run(d,p)
    assert out["exception_counts"]=={"conflicting_native_sale_copies":1} and out["proposed_rows"]==0,out


def test_bad_copy_does_not_silently_choose_good_document(tmp_path):
    d=tmp_path/"private";p=setup(d,docs=[render([{},{"extra_line":"unreadable continuation"}])])
    out=run(d,p)
    assert out["exception_counts"]=={"incomplete_or_conflicting_document_copy":1},out


def test_partial_capture_still_proposes_exact_verified_row_and_retains_coverage_hold(tmp_path):
    d=tmp_path/"private";p=setup(d,coverage="partial")
    out=run(d,p)
    assert out["proposed_rows"]==1 and out["disposition"]=="sole_activity_sale_proposals_with_exceptions"
    assert out["source_coverage_asserted"]=="partial" and out["coverage_verified"] is False


def test_missing_doc_no_guess(tmp_path):
    d=tmp_path/"private";p=setup(d,docs=[])
    out=run(d,p)
    assert out["proposed_rows"]==0 and out["exception_counts"]=={"original_native_sale_document_missing_or_unverified":1}


@pytest.mark.parametrize("mutation",["open_period","scope_owner","scope_client","scope_profile","wrong_pin",
                                    "duplicate_doc_name","snapshot_wrong_scope","policy_wrong_scope","raw_pin","bad_role"])
def test_scope_and_packet_fail_closed(tmp_path,mutation):
    d=tmp_path/"private";p=setup(d)
    if mutation=="open_period":p["scope"]["period"]="2027-01"
    if mutation=="scope_owner":p["scope"]["owner"]=OTHER
    if mutation=="scope_client":p["scope"]["client"]="DEMO-OTHER"
    if mutation=="scope_profile":p["scope"]["profile"]="DEMO-OTHER"
    if mutation=="wrong_pin":p["document_snapshot"]["sha256"]="f"*64
    if mutation=="duplicate_doc_name":
        change(d,p,"document_snapshot",lambda x:x["documents"].append(deepcopy(x["documents"][0])))
    if mutation=="snapshot_wrong_scope":change(d,p,"document_snapshot",lambda x:x["scope"].update(client="DEMO-OTHER"))
    if mutation=="policy_wrong_scope":change(d,p,"policy",lambda x:x["subject"].update(owner=OTHER))
    if mutation=="raw_pin":p["sources"]["ventas_raw"]["sha256"]="f"*64
    if mutation=="bad_role":p["role"]="admin"
    out=run(d,p);assert out["disposition"]=="held_sale_packet" and "proposals" not in out,out


def test_missing_private_document_bytes_are_reported(tmp_path):
    d=tmp_path/"private";p=setup(d);(d/"invoice-0.pdf").unlink()
    out=run(d,p);assert out["proposed_rows"]==0 and out["document_exceptions"][0]["exception"]=="document_bytes_unverified"


def test_cli_emits_private_facts_only_when_explicit(monkeypatch,capsys):
    from io import TextIOWrapper
    from scripts import fiscal_sale_facts as cli
    calls=[]
    def fake(path,raw,*,include_private_facts):
        calls.append((str(path),raw,include_private_facts));return {"ok":True}
    monkeypatch.setattr(cli,"build_sale_facts",fake)
    for flag in (False,True):
        monkeypatch.setattr(sys,"argv",["fiscal_sale_facts","--private-dir","/case"]+(["--emit-private-facts"] if flag else []))
        monkeypatch.setattr(sys,"stdin",TextIOWrapper(BytesIO(b"{}")))
        cli.main();assert json.loads(capsys.readouterr().out)=={"ok":True}
    assert calls==[("/case",b"{}",False),("/case",b"{}",True)]


def test_exact_aligned_wrapped_unit_only():
    header="Código Producto / Servicio Cantidad U. medida Precio Unit. % Bonif Subtotal Alicuota IVA Subtotal c/IVA"
    row="servicios profesionales diciembre 2026  1,00  otras  150,00  0,00  150,00  21%  181,50"
    start=row.index("otras")
    text=header+"\n"+row+"\n"+" "*start+"unidades\nImporte Neto Gravado: $ 150,00"
    assert invoice_lines(text)[0].unit=="otras unidades"
    with pytest.raises(Exception):invoice_lines(text.replace(" "*start+"unidades","unidades"))
    with pytest.raises(Exception):invoice_lines(text.replace("unidades\n","otra cosa\n"))
    # Split native header, retaining the same table, is also supported.
    assert len(invoice_lines(text.replace("Alicuota IVA Subtotal","Alicuota\n IVA Subtotal")))==1


def test_real_qr_uri_and_text_both_match_sale_polarity_without_explicit_roles(tmp_path):
    from test_fiscal_drive_purchases import QOWNER,QOTHER,qurl
    from am_hub_fiscal_drive_purchases import _pdf_groups
    url=qurl(nroCmp=20,importe=181.5)
    payload=render([{"issuer":QOTHER,"receiver":QOWNER,"issuer_label":"CUIT: ","receiver_label":"CUIT: ",
                     "qr_url":url}])
    groups=list(_pdf_groups(payload))
    assert len(groups)==1 and groups[0][1]=={url}
    s=save(tmp_path,"example.pdf",payload)
    native=_native_sale(*groups[0],QOTHER,CURRENT,s,1)
    assert native.qr_checked and native.invoice.key[0]==QOTHER and native.invoice.receiver==QOWNER
    assert native.invoice.total==Decimal("181.50")
    bad=render([{"issuer":QOTHER,"receiver":QOWNER,"qr_url":qurl(nroCmp=21,importe=181.5)}])
    with pytest.raises(Exception):_native_sale(*list(_pdf_groups(bad))[0],QOTHER,CURRENT,s,1)


def test_variable_amounts_and_new_exact_customer_per_explicit_scope(tmp_path):
    d=tmp_path/"private";p=setup(d,docs=[render([{},{"number":23,"net":315,"receiver":"00000000035"}])])
    # A second ordinary sale to a different, exact synthetic CUIT. Both use
    # the same explicitly approved template and actual current line values.
    def modify(r):
        if r["Número Desde"]=="23":r["Nro. Doc. Receptor"]="00000000035"
    p["sources"]["ventas_raw"]=save(d,"actual-sales.zip",raw("ventas",[(1,20,"ARS",1,150,Decimal("31.50")),
        (1,23,"ARS",1,315,Decimal("66.15"))],modify=modify))
    out=run(d,p)
    assert out["proposed_rows"]==2 and out["exception_rows"]==0,out
    assert sorted(e["candidate_ars"] for e in out["classifications"])==["31.50","66.15"]


def test_multiple_item_lines_current_buckets_are_independently_checked(tmp_path):
    d=tmp_path/"private";p=setup(d,docs=[render([{"items":[
          ("Servicios profesionales diciembre 2026","1,00","unidades","100,00","0,00","100,00","21%","121,00"),
          ("Servicios profesionales diciembre 2026","2,00","unidades","25,00","0,00","50,00","21%","60,50")]}])])
    out=run(d,p)
    assert out["proposed_rows"]==1,out


def test_original_rows_not_covered_by_native_doc_never_treated_as_sale(tmp_path):
    d=tmp_path/"private";p=setup(d,docs=[render([{}])])
    p["sources"]["ventas_raw"]=save(d,"actual-sales.zip",raw("ventas",[(1,20,"ARS",1,150,Decimal("31.50")),
       (1,23,"ARS",1,315,Decimal("66.15"))]))
    out=run(d,p)
    assert out["proposed_rows"]==1 and out["exception_counts"]=={"original_native_sale_document_missing_or_unverified":1}


def test_sales_fill_only_missing_preserves_purchases_and_recurrence_can_finish(tmp_path,monkeypatch):
    from am_hub_fiscal_iva_sale_facts import fill_sale_prefiling
    from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
    from test_fiscal_iva_recurrence import prefiling_packet
    d=tmp_path/"private";p=setup(d)
    c=tmp_path/"case";manifest=prefiling_packet(c,p)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    patched=fill_sale_prefiling(c,d,json.dumps(p).encode(),json.dumps(manifest).encode(),today=TODAY)
    assert patched["disposition"]=="sale_prefiling_partial_classification_patch_only",patched
    assert patched["new_proposals"]==1 and patched["remaining_classifications"]==2 and len(patched["classifications"])==1
    assert patched["validation_placeholders_not_in_patch"]==2 and patched["purchase_source_gate"]=="HOLD_policy_not_checked"
    assert patched["structural_validation_only"]["disposition"]=="review_exceptions"
    assert not patched["presentacion_allowed"]
    manifest["classifications"]=patched["classifications"]
    again=fill_sale_prefiling(c,d,json.dumps(p).encode(),json.dumps(manifest).encode(),today=TODAY)
    assert again["existing_retained"]==1 and again["new_proposals"]==0 and len(again["classifications"])==1


def test_sales_fill_keeps_existing_explicit_hold_or_no_duplicate(tmp_path,monkeypatch):
    from am_hub_fiscal_iva_sale_facts import fill_sale_prefiling
    from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
    from test_fiscal_iva_recurrence import prefiling_packet
    d=tmp_path/"private";p=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    e=deepcopy(run(d,p)["classifications"][0])
    e.update(treatment="hold",reason="pending_business_review",candidate_ars="0.00",evidence_sha256=None)
    m["classifications"]=[e]
    out=fill_sale_prefiling(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY)
    assert out["new_proposals"]==0 and out["classifications"]==[e] and out["remaining_classifications"]==2


@pytest.mark.parametrize("case",["scope","profile","raw","duplicate"])
def test_sales_prefiling_patch_cannot_fill_wrong_case(tmp_path,monkeypatch,case):
    from am_hub_fiscal_iva_sale_facts import fill_sale_prefiling
    from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
    from test_fiscal_iva_recurrence import prefiling_packet
    d=tmp_path/"private";p=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    if case=="scope":m["scope_sha256"]="f"*64
    if case=="profile":m["profile_review_sha256"]="f"*64
    if case=="raw":m["files"]["ventas_raw"]["name"]="other.zip"
    if case=="duplicate":m["classifications"]=run(d,p)["classifications"]*2
    out=fill_sale_prefiling(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY)
    assert out["disposition"]=="held_sale_prefiling_patch" and "classifications" not in out


@pytest.mark.parametrize("gate",["official_only_explicit","documentary_compared_only","HOLD_purchase_source_exceptions","changed"])
def test_sales_patch_preserves_drive_gate_in_both_reviews(tmp_path,monkeypatch,gate):
    from am_hub_fiscal_iva_sale_facts import fill_sale_prefiling
    from am_hub_fiscal_iva_prefiling_readiness import review_prefiling_packet as original,decode_prefiling_scope
    from test_fiscal_iva_recurrence import prefiling_packet
    d=tmp_path/"private";p=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    pol=tmp_path/"pol";pol.mkdir(mode=0o700)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    calls=[]
    def fake(cd,sd,data,*,today,drive_manifest_bytes,drive_policy_dir):
        calls.append((drive_manifest_bytes,drive_policy_dir))
        r=original(cd,sd,data,today=today)
        status=("official_only_explicit" if len(calls)==1 else "HOLD_purchase_source_exceptions") if gate=="changed" else gate
        r.update(purchase_source_gate=status,purchase_source_review={"disposition":status})
        return r
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.review_prefiling_packet",fake)
    out=fill_sale_prefiling(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY,
                           drive_manifest_bytes=b"synthetic drive",drive_policy_dir=pol)
    assert calls==[(b"synthetic drive",pol)]*2
    if gate=="changed":assert out["disposition"]=="held_sale_prefiling_patch" and "classifications" not in out
    else:
        assert out["purchase_source_gate"]==gate and len(out["classifications"])==1 and not out["presentacion_allowed"]


def test_durable_approval_pins_exact_criterion_not_edited_scope(tmp_path):
    d=tmp_path/"private";p=setup(d)
    change(d,p,"policy",lambda q:q["criteria"][0].update(allowed_rates=["21.00","27.00"]))
    result=run(d,p)
    assert result["disposition"]=="held_sale_packet" and result["reason"]=="sale_approval_scope_conflict"

@pytest.mark.parametrize("decision,expected", [
    ("official_only","official_only_explicit"),
    ("pending","HOLD_purchase_source_exceptions"),
    ("drive","HOLD_purchase_source_exceptions"),
])
def test_sales_stable_source_policy_without_monthly_manifest(tmp_path,monkeypatch,decision,expected):
    from am_hub_fiscal_iva_sale_facts import fill_sale_prefiling
    from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
    from am_hub_fiscal_drive_purchases import POLICY_FORMAT,POLICY_NAME
    from test_fiscal_iva_recurrence import prefiling_packet
    d=tmp_path/"sources";p=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    policy=tmp_path/"policy";policy.mkdir(mode=0o700)
    save(policy,POLICY_NAME,dict(format=POLICY_FORMAT,clients=[dict(client=CLIENT,profile=FICHA,cuit=OWNER,
         decision=decision,folder_id="fixture_root" if decision=="drive" else None,
         review_sha256=None if decision=="pending" else "a"*64)]))
    result=fill_sale_prefiling(c,d,json.dumps(p).encode(),json.dumps(m).encode(),
                               today=TODAY,drive_policy_dir=policy)
    assert result["disposition"]=="sale_prefiling_partial_classification_patch_only",result
    assert result["purchase_source_gate"]==expected
    assert result["calculation"]=="HOLD" and not result["presentacion_allowed"]

def test_sales_separate_capture_uses_same_source_gate(tmp_path,monkeypatch):
    from am_hub_fiscal_iva_sale_facts import fill_sale_prefiling
    from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
    from am_hub_fiscal_drive_purchases import POLICY_FORMAT,POLICY_NAME,FORMAT as DRIVE_FORMAT
    from test_fiscal_iva_recurrence import prefiling_packet
    d=tmp_path/"sources";p=setup(d);c=tmp_path/"case";m=prefiling_packet(c,p)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    policy=tmp_path/"policy";policy.mkdir(mode=0o700)
    policy_spec=save(policy,POLICY_NAME,dict(format=POLICY_FORMAT,clients=[dict(client=CLIENT,profile=FICHA,cuit=OWNER,
                        decision="drive",folder_id="fixture_root",review_sha256="a"*64)]))
    capture=tmp_path/"capture";capture.mkdir(mode=0o700)
    raw_spec=p["sources"]["compras_raw"]
    copied=save(capture,"capture-copy.zip",(d/raw_spec["name"]).read_bytes())
    assert copied["sha256"]==raw_spec["sha256"]
    drive=dict(format=DRIVE_FORMAT,client=CLIENT,profile=FICHA,cuit=OWNER,period=CURRENT,
        policy_sha256=policy_spec["sha256"],arca=dict(file=copied,observed_on=TODAY.isoformat(),coverage="complete",
            provenance="official_zip",review_sha256="b"*64),
        drive=dict(folder_id="fixture_month",parent_id="fixture_root",period=CURRENT,observed_on=TODAY.isoformat(),
            coverage="complete",enumeration_sha256="c"*64,expected_count=0,folders=[],files=[]))
    result=fill_sale_prefiling(c,d,json.dumps(p).encode(),json.dumps(m).encode(),today=TODAY,
          drive_manifest_bytes=json.dumps(drive).encode(),drive_policy_dir=policy,drive_source_dir=capture)
    assert result["disposition"]=="sale_prefiling_partial_classification_patch_only",result
    assert result["purchase_source_gate"]=="documentary_compared_only"
    assert result["structural_validation_only"]["purchase_source_review"]["counts"]["arca_only_official"]==2
    assert not result["presentacion_allowed"] and result["calculation"]=="HOLD"
