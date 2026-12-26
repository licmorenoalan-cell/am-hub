from datetime import date
from hashlib import sha256
from io import BytesIO
import pytest
from reportlab.pdfgen import canvas

from am_hub_fiscal_calendar_comarb_capture import capture_annual_comarb,propose_reviewed_comarb_publication,MONTHS

DAY=date(2027,12,26)
URL="https://www.ca.gob.ar/resoluciones-comarb/send/123-2027/999-rg-99-vencimientos-sifere-2028"


def synthetic_pdf(*,missing=False,wrong_group=False,wrong_year=False,wrong_month=False):
    b=BytesIO();c=canvas.Canvas(b)
    lines=["RESOLUCIÓN GENERAL CA N.° 99/2027", "DOCUMENTO SINTÉTICO PARA PRUEBAS; NO ES NORMA REAL.",
           "ARTÍCULO 1º.- Establécese para el período fiscal 2028", "Formularios CM03 y CM04",
           "Formulario CM05- correspondiente al período fiscal 2027 operará el 26 de junio de 2028"]
    for i,line in enumerate(lines):c.drawString(30,800-i*20,line)
    c.showPage()
    lines=["ANEXO RESOLUCIÓN GENERAL CA N.° 99/2027", "SISTEMA SIFERE", "VENCIMIENTOS 2028" if not wrong_year else "VENCIMIENTOS 2029",
           "0 a 2 3 a 5 6 a 7 8 a 9" if not wrong_group else "0 a 1 2 a 5 6 a 7 8 a 9"]
    for i,month in enumerate(MONTHS,1):
        if missing and i==12:break
        if wrong_month and i==5:month="junio"
        due_month=i+1 if i<12 else 1;year=2028+(i==12)
        values=" ".join(f"{n:02d}/{due_month:02d}/{year}" for n in (3,4,5,6))
        lines.append(f"{i}º {month} {values}")
    for i,line in enumerate(lines):c.drawString(30,800-i*20,line)
    c.showPage();c.save();return b.getvalue()


def test_actual_pdf_extraction_path_48_rows_no_automatic_cm05_or_cm04():
    b=synthetic_pdf();r=capture_annual_comarb(b,source_url=URL,as_of=DAY)
    assert r["disposition"]=="extracted_annual_schedule_only",r
    assert len(r["rows"])==48 and r["cm05"]["vencimiento"]=="2028-06-26" and r["cm04_supported_by_norm"]
    assert {x["obligacion"] for x in r["rows"]}=={"CM03"}
    assert r["evidence_sha256"]==sha256(b).hexdigest() and r["requires_independent_review"]
    result=propose_reviewed_comarb_publication([],b,source_url=URL,as_of=DAY,published_on="2027-12-25",verified_evidence_sha256=r["evidence_sha256"])
    assert result["disposition"]=="reviewed_catalog_candidate_only",result
    assert result["digit_slots"]==120 and len(result["catalog"])==48
    result=propose_reviewed_comarb_publication([],b,source_url=URL,as_of=DAY,published_on="2027-12-25",verified_evidence_sha256=r["evidence_sha256"],include_cm05=True)
    assert result["digit_slots"]==130 and len(result["catalog"])==49


@pytest.mark.parametrize("kwargs",[{"missing":True},{"wrong_group":True},{"wrong_year":True},{"wrong_month":True}])
def test_malformed_annex_holds(kwargs):
    r=capture_annual_comarb(synthetic_pdf(**kwargs),source_url=URL,as_of=DAY)
    assert r["disposition"]=="HOLD" and "rows" not in r


def test_requires_review_and_exact_public_source():
    b=synthetic_pdf();r=propose_reviewed_comarb_publication([],b,source_url=URL,as_of=DAY,published_on="2027-12-25",verified_evidence_sha256="0"*64)
    assert r["reason"]=="independent_publication_review_required"
    assert capture_annual_comarb(b,source_url=URL.replace("www.ca.gob.ar","www.ca.gob.ar.example"),as_of=DAY)["disposition"]=="HOLD"
    assert capture_annual_comarb(b,source_url=URL,as_of=date(2026,12,26))["disposition"]=="HOLD"


def test_public_capture_comparison_without_enrollment():
    from am_hub_fiscal_calendar_comarb_capture import compare_public_capture
    b=synthetic_pdf();capture=capture_annual_comarb(b,source_url=URL,as_of=DAY)
    result=propose_reviewed_comarb_publication([],b,source_url=URL,as_of=DAY,published_on="2027-12-25",verified_evidence_sha256=capture["evidence_sha256"])
    cmp=compare_public_capture(result["catalog"],capture)
    assert cmp["counts"]=={"matched":120,"new":10,"conflict":0}
    assert all(x["key"][1]=="CM05" for x in cmp["public_differences"])
    assert cmp["requires_independent_review"] and not cmp["writer_enabled"]


def test_fetch_rejects_untrusted_url_before_network(monkeypatch):
    from am_hub_fiscal_calendar_comarb_capture import fetch_annual_comarb
    def forbidden(*a,**kw):assert False,"network attempted"
    monkeypatch.setattr("am_hub_fiscal_calendar_comarb_capture.build_opener",forbidden)
    with pytest.raises(ValueError):fetch_annual_comarb(URL.replace("www.ca.gob.ar","evil.example"))
    with pytest.raises(ValueError):fetch_annual_comarb(URL+"?redirect=evil")
