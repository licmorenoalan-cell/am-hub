"""Exact existing validators, synthetic acquisition+archived evidence only."""
from datetime import date
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime,timezone
from pathlib import Path
import pytest

from am_hub_fiscal_iva_documentary_lifecycle import FORMAT,review_documentary_lifecycle
from am_hub_fiscal_iva_typed_technical import FORMAT as TECHNICAL
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from test_fiscal_iva_typed_technical import setup,encode,pin,TODAY,CURRENT,OWNER,OTHER,CLIENT,FICHA,save
from test_fiscal_recovered_subset import D,ACK,V,P,REF,pdf


def archive_text(s):
    return (s.replace("202611","202612").replace("2026-11","2026-12").replace("11/26","12/26")
          .replace("15/12/2026","01/01/2027").replace("2026-12-15","2027-01-01")
          .replace("2026-12-16","2027-01-02").replace("2026-12-17","2027-01-03")
          .replace("2026-12-31","2027-01-17"))


def fixture(tmp_path,monkeypatch):
    monkeypatch.setattr("am_hub_fiscal_iva_documentary_lifecycle.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    return setup(tmp_path,monkeypatch)


def archive(f,*,zero=False,paid=True,vep=True,mail=None):
    case=f[0];d=case.parent/"archive";d.mkdir(mode=0o700)
    detail=D
    if zero:
        detail=detail.replace("neto de restituciones $ 2,00","neto de restituciones $ 42,00").replace(
            "Saldo de impuesto a favor de ARCA $ 40,00","Saldo de impuesto a favor de ARCA $ 0,00")
    content={"ddjj":detail,"acuse":ACK}
    if vep:content["vep"]=V
    if paid:content["payment"]=P
    files={k:save(d,k+".pdf",pdf(archive_text(v))) for k,v in content.items()}
    obj=dict(scope_sha256=f[3]["scope_sha256"],reference=REF,observed_on=TODAY.isoformat(),files=files,mail=None)
    if mail:attach_mail(d,obj,folder=mail)
    return d,obj


def attach_mail(d,obj,*,folder="sent",include=("ddjj","vep"),recipient="receiver@example.test",alter=None):
    em=EmailMessage();em["From"]="sender@example.test";em["To"]=recipient;em["Subject"]="Synthetic fiscal archive"
    em["Date"]=format_datetime(datetime(2027,1,4,12,tzinfo=timezone.utc));em["Message-ID"]="<synthetic@example.test>"
    em.set_content("Synthetic text")
    for k in include:
        em.add_attachment((d/obj["files"][k]["name"]).read_bytes(),maintype="application",subtype="pdf",filename=k+".pdf")
    if alter:alter(em)
    obj["mail"]=dict(folder=folder,sender="sender@example.test",recipient="receiver@example.test",
        file=save(d,"message.eml",em.as_bytes()),folder_review=save(d,"folder.txt",b"SYNTHETIC operator folder observation"))


def run(f,arc=None,*,technical=True,today=TODAY,mutate=None):
    case,src,pol,c,p=f;cap=encode(c);rec=encode(p)
    tech=encode(dict(format=TECHNICAL,capture_sha256=pin(cap),recurrence_sha256=pin(rec),drive_manifest_sha256=None)) if technical else None
    obj=dict(format=FORMAT,capture_sha256=pin(cap),scope_sha256=c["scope_sha256"],technical_sha256=pin(tech) if tech else None,
             archive=arc[1] if arc else None)
    if mutate:mutate(obj)
    return review_documentary_lifecycle(case,src,pol,encode(obj),cap,today=today,technical_request_bytes=tech,
        recurrence_bytes=rec if technical else None,archive_dir=arc[0] if arc else None)


def safe(r):
    assert r["external_actions"]==0 and r["disposition"]=="HOLD"
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert not any(v in str(r) for v in (OWNER,OTHER,CLIENT,FICHA,REF,"sender@example.test","receiver@example.test","synthetic@example.test"))


def test_unfiled_then_already_filed_same_scope_no_reacquisition(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch)
    r=run(f);safe(r);assert r["technical_disposition"]=="complete_technical_candidates_only",r
    a=archive(f,mail="sent")
    safe(run(f,a));assert run(f,a)["stage"]=="contradictory_archive"
    f[3]["unfiled"]["status"]="already_filed"
    # The old preparation inputs no longer exist: already filed must stop
    # before re-reading them or entering the technical calculator.
    for item in f[1].iterdir():
        if item.is_file():item.unlink()
    before={str(x):pin(x.read_bytes()) for x in tmp_path.rglob("*") if x.is_file()}
    r=run(f,a,technical=False);safe(r)
    assert r["stage"]=="archived_documentary_only",r
    assert r["duplicate_filing_reconciliation_required"]
    assert r["archive_review"]["filing_document_matched"] and r["archive_review"]["payment_document_matched"]
    assert r["archived_mail"]["duplicate_notice_reconciliation_required"]
    assert r["archived_mail"]["exact_matching_attachment_roles"]==["ddjj","vep"]
    assert r==run(f,a,technical=False) and before=={str(x):pin(x.read_bytes()) for x in tmp_path.rglob("*") if x.is_file()}


def test_zero_current_sct_unknown_no_vep(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    a=archive(f,zero=True,paid=False,vep=False);attach_mail(*a,folder="drafts",include=("ddjj",))
    r=run(f,a,technical=False);safe(r)
    assert r["archive_review"]["declared_position"]=="zero_final_payable",r
    assert not r["archive_review"]["payment_document_matched"] and not r["archive_review"]["existing_vep_do_not_reissue"]
    assert r["archived_mail"]["archived_folder_assertion"]=="drafts"


def test_positive_generated_vep_not_payment_without_mail(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    a=archive(f,paid=False)
    r=run(f,a,technical=False);safe(r)
    assert r["archive_review"]["existing_vep_do_not_reissue"]
    assert not r["archive_review"]["payment_document_matched"] and r["mail_state"]=="not_observed"


@pytest.mark.parametrize("bad",["wrong_scope","wrong_period","wrong_owner","wrong_ref","payment_wrong","reuse_pin","draft_wrong_recipient","duplicate_attachment","no_filing_attachment","future_mail","before_filing_mail","wrong_capture","stale","unfiled_proof_missing"])
def test_mismatch_holds_and_cannot_signal_permission(tmp_path,monkeypatch,bad):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    a=archive(f)
    d,o=a;kw={}
    if bad=="wrong_scope":o["scope_sha256"]="a"*64
    elif bad=="wrong_period":o["files"]["ddjj"]=save(d,"incorrect.pdf",pdf(D))
    elif bad=="wrong_owner":o["files"]["ddjj"]=save(d,"incorrect.pdf",pdf(archive_text(D).replace("00-00000001-9","00-00000002-7")))
    elif bad=="wrong_ref":o["reference"]="9999999993"
    elif bad=="payment_wrong":o["files"]["payment"]=save(d,"incorrect.pdf",pdf(archive_text(P).replace("IVA (30) $40,00","IVA (30) $41,00").replace("IMPORTE PAGADO $40,00","IMPORTE PAGADO $41,00")))
    elif bad=="reuse_pin":o["files"]["ddjj"]=save(d,"reuse.pdf",(f[0]/f[3]["unfiled"]["review"]["name"]).read_bytes())
    elif bad=="draft_wrong_recipient":attach_mail(d,o,folder="drafts",recipient="other@example.test")
    elif bad=="duplicate_attachment":attach_mail(d,o,include=("ddjj","ddjj"))
    elif bad=="no_filing_attachment":attach_mail(d,o,include=("vep",))
    elif bad=="before_filing_mail":attach_mail(d,o,alter=lambda em:em.replace_header("Date","Fri, 01 Jan 2027 12:00:00 +0000"))
    elif bad=="future_mail":attach_mail(d,o,alter=lambda em:em.replace_header("Date","Tue, 05 Jan 2027 12:00:00 +0000"))
    elif bad=="wrong_capture":kw["mutate"]=lambda x:x.update(capture_sha256="a"*64)
    elif bad=="stale":kw["today"]=date(2027,1,5)
    elif bad=="unfiled_proof_missing":(f[0]/f[3]["unfiled"]["review"]["name"]).unlink()
    r=run(f,a,technical=False,**kw);safe(r)
    assert not r.get("archive_review",{}).get("payment_document_matched") and not r.get("archived_mail"),r
    if bad=="payment_wrong":
        assert r["archived_filing_pair_document_matched"] and r["optional_document_review_conflict"],r


def test_filed_without_archive_and_uncertainty(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    r=run(f,technical=False);safe(r);assert r["stage"]=="archive_missing"
    f[3]["unfiled"]["status"]="uncertain";r=run(f,technical=False);safe(r);assert r["filing_observation"]=="uncertain"


def test_unresolved_supplementary_purchase_source_before_technical(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);f[3]["sources"]["compras_raw"]=None
    r=run(f);safe(r);assert r["stage"]=="technical_preparation" and r["technical_disposition"]=="HOLD" and "technical_candidates_ars" not in r["technical"]


def test_other_vep_and_prior_sent_archive_not_duplicate_payment(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    a=archive(f);d,o=a
    o["files"]["vep"]=save(d,"older.pdf",pdf(archive_text(V).replace("9999999994","9999999995")))
    attach_mail(d,o,alter=lambda em:em.add_attachment(pdf("Synthetic unrelated document"),
        maintype="application",subtype="pdf",filename="other.pdf"))
    r=run(f,a,technical=False);safe(r)
    assert r["archive_review"]["receipt_has_other_archived_vep"] and not r["archive_review"]["receipt_exact_printed_vep_matched"]
    assert r["archived_mail"]["other_pdf_attachments"]==1 and not r["archived_mail"]["delivery_verified"]


def test_mail_archive_mutation_during_readback_is_held(tmp_path,monkeypatch):
    import am_hub_fiscal_iva_documentary_lifecycle as module
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    a=archive(f,mail="sent");original=module._mail_attachment_evidence
    def changed(*args,**kw):
        result=original(*args,**kw)
        (a[0]/a[1]["mail"]["file"]["name"]).write_bytes(b"SYNTHETIC mutated")
        return result
    monkeypatch.setattr(module,"_mail_attachment_evidence",changed)
    r=run(f,a,technical=False);safe(r)
    assert r["stage"]=="final_recheck" and r["duplicate_filing_reconciliation_required"] and not r.get("archived_mail")


def archive_credit_sct(f, *, change=None):
    """Synthetic supported archived credit pair at this fixture's closed period."""
    from am_hub_fiscal_iva_sct_movement import _pdf
    from test_fiscal_iva_sct_movement import strict_pair,movement_text
    from test_fiscal_iva_historical_replay import pdf as movement_pdf
    a=archive(f,paid=False,vep=False)
    d,o=a
    detail,ack=strict_pair()
    detail=_pdf(detail,8).replace("15/01/2027","01/01/2027")
    ack=_pdf(ack,1).replace("2027-01-15","2027-01-01")
    movement=movement_text().replace("15/01/2027","01/01/2027")
    if change:movement=movement.replace(*change)
    o["files"]={k:save(d,k+".pdf",movement_pdf(v)) for k,v in
                dict(ddjj=detail,acuse=ack,sct_movement=movement).items()}
    o["reference"]="9999999990"
    return a


def test_archived_sct_context_only_with_credit_pair(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    a=archive_credit_sct(f)
    r=run(f,a,technical=False);safe(r)
    assert r["stage"]=="archived_documentary_only",r
    assert r["archive_review"]["declared_position"]=="reported_credit",r
    assert r["archived_sct_context_matched"] and not r["archived_sct_context_conflict"]
    assert not r["current_sct_verified"] and not r["fiscal_imputation_verified"]
    assert not any(x in str(r) for x in ("66895.50","63.25","9999999990"))


@pytest.mark.parametrize("change",[
    ("10:00","10:01"),("Razón Social: DEMO","Razón Social: OTRO"),
    ("total compensaciones $ 2,00","total compensaciones $ 2,01")])
def test_archived_sct_conflict_keeps_independent_filing_match(tmp_path,monkeypatch,change):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    r=run(f,archive_credit_sct(f,change=change),technical=False);safe(r)
    assert r["archived_filing_pair_document_matched"],r
    assert r["archived_sct_context_conflict"] and not r["archived_sct_context_matched"]


def test_archived_sct_role_cannot_reuse_pair_or_be_opened_when_uncertain(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);f[3]["unfiled"]["status"]="already_filed"
    a=archive_credit_sct(f)
    a[1]["files"]["sct_movement"]=a[1]["files"]["ddjj"]
    r=run(f,a,technical=False);safe(r)
    assert not r.get("archived_sct_context_matched") and r["duplicate_filing_reconciliation_required"]
    f[3]["unfiled"]["status"]="uncertain"
    a[0].rename(tmp_path/"removed")
    r=run(f,a,technical=False);safe(r);assert r["filing_observation"]=="uncertain"
