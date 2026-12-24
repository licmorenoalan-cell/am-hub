"""Synthetic-only R606M new two-page layout; no customer data or services."""
from datetime import date
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile
import json

import pytest
from reportlab.pdfgen import canvas

from am_hub_fiscal_iibb_local_check import arba, arba_footer, read_pdf
from am_hub_fiscal_reviewed_notice import review, private_archive
from am_hub_fiscal_supervised_intake import inspect, private_case
from test_fiscal_reviewed_notice import setup, mailbox, folder_bytes, dump
from test_fiscal_iibb_local_check import ACK


LABELS = """Total Impuesto determinado / mínimo:
Fecha de vencimiento:Fecha de expedición:
Fecha de envío:Fecha de inicio:
Estado:
Rectificativa:
Período:
Tipo DJ:
Nro. comprobante:
Ingreso/s por actividad/es
Ap. y nom. o razón social:
C.U.I.T.:
"""
HEADER = """R-606M
00-00000001-9
TITULAR FICTICIO
999999990
Original
Cerrada
01/12/2026
04/12/2026
11/2026
03/12/2026
29/12/2026
"""
ACT1 = "123456 $ 100,00 3,50 $ 3,50"
ACT2 = "234567 $ 150,00 3,50 $ 5,25"
SUMMARY = (LABELS + "Comprobante Declaración Jurada\n"
           "Saldo de la DJ (ID - Art. 208 - Deducciones)\n"
           "Saldo acumulado al cierre (Saldo de la DJ + Saldo a favor anterior)\n"
           "Saldo excedente cooperativa\nTotal ingresos:\nTotal ingresos gravados:\n"
           "Total ingresos no gravados:\nTotal ingresos exentos/gravados Tasa 0%:\n"+ HEADER + ACT1 + "\n"
           "Si desea visualizar detalle de actividades secundarias, ver hoja 2\n"
           "$ 8,75\n$ -50,00\n$ 100,00\n$ -150,00\n$ 0,00\n$ 340,00\n$ 250,00\n$ 0,00\n$ 0,00\n$ 250,00\n")
ANNEX = LABELS + "Anexo - Detalle Actividades\n" + HEADER + ACT1 + "\n" + ACT2 + "\n$ 8,75\n"
ACK_NOV = ACK.replace("2026 / 10","2026 / 11").replace("03/11/2026","03/12/2026")


def write_pdf(path, pages):
    buf = BytesIO(); c=canvas.Canvas(buf)
    for page in pages:
        t=c.beginText(30,800); t.setFont("Helvetica",10); t.setLeading(11)
        for line in page.splitlines(): t.textLine(line)
        c.drawText(t); c.showPage()
    c.save(); raw=buf.getvalue(); path.write_bytes(raw); path.chmod(0o600)
    return raw


def test_annex_reconciles_original_and_uses_filing_not_issue_date():
    result = arba(SUMMARY+"\f"+ANNEX,ACK_NOV,expected_cuit="00-00000001-9",
                  expected_period="2026-11",expected_transaction="999999990",expected_legal_due=date(2026,12,29))
    assert result[2]=="Conciliado" and str(arba_footer(SUMMARY+"\f"+ANNEX)[0])=="-150.00"
    with pytest.raises(ValueError):
        arba(SUMMARY+"\f"+ANNEX,ACK_NOV.replace("03/12/2026","04/12/2026"))
    with pytest.raises(ValueError):
        arba(SUMMARY+"\f"+ANNEX,ACK_NOV,expected_legal_due=date(2026,12,28))


@pytest.mark.parametrize("detail",[
    SUMMARY, SUMMARY.replace("Si desea visualizar detalle de actividades secundarias, ver hoja 2\n",""),
    ANNEX, ANNEX+"\f"+SUMMARY, SUMMARY+"\f"+ANNEX+"\f"+ANNEX,
    SUMMARY+"\f"+ANNEX.replace("00-00000001-9","00-00000002-7"),
    SUMMARY+"\f"+ANNEX.replace("TITULAR FICTICIO","OTRO FICTICIO"),
    SUMMARY+"\f"+ANNEX.replace("999999990","999999991"),
    SUMMARY+"\f"+ANNEX.replace("11/2026","12/2026"),
    SUMMARY+"\f"+ANNEX.replace("04/12/2026","05/12/2026"),
    SUMMARY+"\f"+ANNEX.replace("Cerrada","En proceso"),
    SUMMARY+"\f"+ANNEX.replace(ACT1,""),
    SUMMARY+"\f"+ANNEX.replace(ACT2,ACT1),
    SUMMARY+"\f"+ANNEX.replace("$ 150,00","$ 151,00"),
    SUMMARY+"\f"+ANNEX.replace("$ 5,25","$ 5,26"),
    SUMMARY+"\f"+ANNEX.replace("$ 8,75","$ 9,75"),
    SUMMARY+"\f"+ANNEX.replace(ACT2,ACT2+"\nDesconocido $ 0,00"),
    SUMMARY.replace("$ 250,00\n$ 0,00\n$ 0,00\n$ 250,00","$ 251,00\n$ 1,00\n$ 0,00\n$ 250,00")+"\f"+ANNEX,
    SUMMARY.replace(ACT1,ACT1+"\n"+ACT1)+"\f"+ANNEX,
    SUMMARY.replace("$ -50,00\n$ 100,00", "$ -49,00\n$ 100,00")+"\f"+ANNEX,
    SUMMARY.replace("$ -150,00\n$ 0,00", "$ -150,00\n$ 1,00")+"\f"+ANNEX,
    SUMMARY.replace("Saldo excedente cooperativa", "Otro renglón monetario")+"\f"+ANNEX,
])
def test_unknown_missing_foreign_duplicate_or_wrong_totals_fail_closed(detail):
    with pytest.raises(ValueError): arba(detail,ACK_NOV)


def test_multpage_pdf_current_gate_and_archive_preserve_exact_bytes(tmp_path):
    route=("IIBB","BUENOS AIRES")
    case,now,target=setup(tmp_path,route,"credit")
    raw=write_pdf(tmp_path/"ddjj.pdf",[SUMMARY,ANNEX]); write_pdf(tmp_path/"acuse.pdf",[ACK_NOV])
    assert read_pdf(tmp_path/"ddjj.pdf",arba_detail=True).count("\f")==1
    with pytest.raises(ValueError): read_pdf(tmp_path/"ddjj.pdf")
    assert inspect(private_case(tmp_path,fixture=True),tmp_path,detail="ddjj.pdf",receipt="acuse.pdf")["totals_correlated"]
    baseline=folder_bytes(tmp_path)
    status,packet=review(tmp_path,now=now,fixture=True)
    assert status["state"]=="review_drafts_and_sent" and packet is not None
    assert dict(packet.fiscal_hashes)["ddjj"]==sha256(raw).hexdigest()
    assert folder_bytes(tmp_path)==baseline
    mailbox(tmp_path,packet,now)
    status,packet=review(tmp_path,now=now,fixture=True)
    assert status["state"]=="review_packet_ready_for_writer_scope_review"
    assert not status["new_draft_allowed"] and not status["new_vep_allowed"] and not status["new_ddjj_allowed"]
    with ZipFile(BytesIO(private_archive(status,packet))) as z:
        pdfs=[z.read(n) for n in z.namelist() if n.lower().endswith(".pdf")]
    assert raw in pdfs
    # Independent current balance remains mandatory and must match exactly.
    obs=json.loads((tmp_path/"saldo-review.json").read_text());obs["amount"]="149.99";dump(tmp_path,"saldo-review.json",obs)
    held,packet=review(tmp_path,now=now,fixture=True)
    assert held["state"]=="review_balance_conflict" and packet is None


def test_extra_page_or_annex_as_receipt_rejected(tmp_path):
    case,now,_=setup(tmp_path,("IIBB","BUENOS AIRES"),"credit")
    write_pdf(tmp_path/"ddjj.pdf",[SUMMARY,ANNEX,ANNEX])
    with pytest.raises(ValueError): review(tmp_path,now=now,fixture=True)
    write_pdf(tmp_path/"ddjj.pdf",[SUMMARY,ANNEX]); write_pdf(tmp_path/"acuse.pdf",[ACK_NOV,ANNEX])
    with pytest.raises(ValueError): review(tmp_path,now=now,fixture=True)


def test_multipage_requires_current_source_and_target(tmp_path):
    _,now,_=setup(tmp_path,("IIBB","BUENOS AIRES"),"credit")
    write_pdf(tmp_path/"ddjj.pdf",[SUMMARY,ANNEX]); write_pdf(tmp_path/"acuse.pdf",[ACK_NOV])
    source=tmp_path/"saldo-review.json"; meta=source.read_bytes();source.unlink()
    held,packet=review(tmp_path,now=now,fixture=True)
    assert held["state"]=="recover_independent_balance" and packet is None
    source.write_bytes(meta);source.chmod(0o600);(tmp_path/"notice-target.json").unlink()
    held,packet=review(tmp_path,now=now,fixture=True)
    assert held["state"]=="review_recipient_and_mailbox" and packet is None
