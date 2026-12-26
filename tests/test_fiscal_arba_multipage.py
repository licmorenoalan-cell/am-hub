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


SUMMARY_LABELS = """Base imponible exentaImpuesto determinadoAlícuota
Saldo excedente cooperativa
Saldo acumulado al cierre (Saldo de la DJ + Saldo a favor anterior)
Saldo a favor anterior
Saldo de la DJ (ID - Art. 208 - Deducciones + compensaciones - Otros créditos sin Art. 208)
Total de Otros créditos
Crédito por pago CIC
Honorarios profesionales (posterior año 2003)
Crédito fiscal COPRET
Pagos a cuenta registrados (Original)
DJ Art. 208 CF (T.O.2011)
Otros créditos
Datos adicionales
Total ingresos:
Total ingresos exentos/gravados Tasa 0%:
Total ingresos no gravados:
Total ingresos gravados:
Ingresos año anterior:
Total de deducciones computadas para el período
Compensaciones
Percepciones aduaneras:
Percepciones:
Retenciones banco:
Retenciones:
Total Impuesto determinado / mínimo:
Totales deducciones:
Fecha de vencimiento:Fecha de expedición:
Fecha de envío:Fecha de inicio:
Estado:
Rectificativa:
Período:
Tipo DJ:
Nro. comprobante:
Ingreso/s por actividad/es
Ingresos declaradosCódigo de actividad
Ap. y nom. o razón social:
C.U.I.T.:
Anticipo Impuesto IIBB
Comprobante Declaración Jurada
Impuesto sobre los Ingresos Brutos
AGENCIA DE RECAUDACIÓN
PROVINCIA DE BUENOS AIRES
"""
ANNEX_LABELS = """Total Impuesto determinado / mínimo:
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
AGENCIA DE RECAUDACIÓN
PROVINCIA DE BUENOS AIRES
Base imponible exentaImpuesto determinadoAlícuotaIngresos declaradosCódigo de actividad
Anticipo Impuesto IIBB
Anexo - Detalle Actividades
Impuesto sobre los Ingresos Brutos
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
ACT2 = "234567 $ 150,00 3,50 $ 5,20"
DEDUCTIONS = ("Deducciones del contribuyenteDeducciones de los agentes\nAgregadas Eliminadas Total\n"
    "$ 58,70 $ 0,00 $ 0,00 $ 58,70\n$ 58,70 $ 0,00 $ 0,00 $ 58,70\n" + "$ 0,00 $ 0,00 $ 0,00 $ 0,00\n"*3)
SUMMARY = (SUMMARY_LABELS + HEADER + ACT1 + "\n"
           "Si desea visualizar detalle de actividades secundarias, ver hoja 2\n"
           "$ 8,70\n" + DEDUCTIONS + "$ 0,00\n$ 58,70\n" + "$ 0,00\n"*6 +
           "$ -50,00\n$ 100,00\n$ -150,00\n$ 0,00\n$ 340,00\n$ 250,00\n$ 0,00\n$ 0,00\n$ 250,00\n")
ANNEX = ANNEX_LABELS + HEADER + ACT1 + "\n" + ACT2 + "\n$ 8,70\n"
ACK_NOV = ACK.replace("2026 / 10","2026 / 11").replace("03/11/2026","03/12/2026")


def write_pdf(path, pages):
    buf = BytesIO(); c=canvas.Canvas(buf)
    for page in pages:
        t=c.beginText(30,800); t.setFont("Helvetica",10); t.setLeading(8)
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
    SUMMARY+"\f"+ANNEX.replace("$ 5,20","$ 5,26"),
    SUMMARY+"\f"+ANNEX.replace("$ 8,70","$ 9,75"),
    SUMMARY+"\f"+ANNEX.replace(ACT2,ACT2+"\nDesconocido $ 0,00"),
    SUMMARY.replace("$ 250,00\n$ 0,00\n$ 0,00\n$ 250,00","$ 251,00\n$ 1,00\n$ 0,00\n$ 250,00")+"\f"+ANNEX,
    SUMMARY.replace(ACT1,ACT1+"\n"+ACT1)+"\f"+ANNEX,
    SUMMARY.replace("$ -50,00\n$ 100,00", "$ -49,00\n$ 100,00")+"\f"+ANNEX,
    SUMMARY.replace("$ -150,00\n$ 0,00", "$ -150,00\n$ 1,00")+"\f"+ANNEX,
    SUMMARY.replace("Saldo excedente cooperativa", "Otro renglón monetario")+"\f"+ANNEX,
    SUMMARY.replace("$ 8,70\n", "$ 8,70\nUNKNOWN: $ 999,99\n")+"\f"+ANNEX,
    SUMMARY.replace("$ 8,70\n", "$ 8,70\n$ 999,99\n")+"\f"+ANNEX,
    SUMMARY.replace("Total ingresos no gravados:\nTotal ingresos gravados:","Total ingresos gravados:\nTotal ingresos no gravados:")+"\f"+ANNEX,
    "R-606M\n00-00000002-7\nOTRO\n"+SUMMARY+"\f"+ANNEX,
    SUMMARY+"\f"+"R-606M\n00-00000002-7\nOTRO\n"+ANNEX,
    SUMMARY+"\f"+ANNEX.replace(ACT2,ACT2.replace("3,50","99,99")),
    SUMMARY.replace("$ 340,00","$ -340,00")+"\f"+ANNEX,
    SUMMARY.replace("$ 340,00","$ 3.40,00")+"\f"+ANNEX,
    SUMMARY.replace("$ 58,70 $ 0,00 $ 0,00 $ 58,70", "$ 59,70 $ 0,00 $ 0,00 $ 58,70",1)+"\f"+ANNEX,
    SUMMARY.replace("$ 0,00\n$ 58,70\n", "$ 1,00\n$ 58,70\n")+"\f"+ANNEX,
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


@pytest.mark.parametrize("changed",[ACK_NOV.replace("mensual","Pendiente"), ACK_NOV.replace("obligacion principal","OTRO TITULAR"),
    ACK_NOV.replace("r-606m\n", "r-606m\nOtro nombre\n"), "CUIT: 00-00000002-7\n"+ACK_NOV,
    ACK_NOV.replace("$-150,00","$-1.50,00")])
def test_official_ack_cannot_contain_pending_or_unidentified_name_or_amount(changed):
    with pytest.raises(ValueError): arba(SUMMARY+"\f"+ANNEX,changed,observed_on=date(2026,12,24))


def test_filing_cannot_predate_period_close_or_observation_but_may_be_late():
    early=(SUMMARY+"\f"+ANNEX).replace("01/12/2026","26/11/2026").replace("03/12/2026","29/11/2026")
    with pytest.raises(ValueError): arba(early,ACK_NOV.replace("03/12/2026","29/11/2026"),observed_on=date(2026,12,24))
    late=(SUMMARY+"\f"+ANNEX).replace("03/12/2026","30/12/2026").replace("04/12/2026","31/12/2026")
    ack=ACK_NOV.replace("03/12/2026","30/12/2026")
    with pytest.raises(ValueError): arba(late,ack,observed_on=date(2026,12,24))
    assert arba(late,ack,observed_on=date(2026,12,31),expected_legal_due=date(2026,12,29))[2]=="Conciliado"


def test_positive_base_at_zero_rate_holds_even_with_coherent_totals():
    # Keep the accumulated balance and all deduction totals coherent, so
    # the only reason to hold is the positive base at rate zero.
    summary=SUMMARY.replace("$ 8,70", "$ 3,50").replace("$ 58,70", "$ 53,50")
    annex=ANNEX.replace(ACT2,"234567 $ 150,00 0,00 $ 0,00").replace("$ 8,70","$ 3,50")
    with pytest.raises(ValueError,match="Base positiva con alícuota cero"):
        arba(summary+"\f"+annex,ACK_NOV,observed_on=date(2026,12,24))


def test_zero_base_zero_rate_zero_tax_does_not_change_taxable_totals():
    annex=ANNEX.replace(ACT2+"\n",ACT2+"\n345678 $ 0,00 0,00 $ 0,00\n")
    assert arba(SUMMARY+"\f"+annex,ACK_NOV,observed_on=date(2026,12,24))[2]=="Conciliado"


# Observed one-page modern original: exactly three explicit rows and no annex
# notice. One zero-activity row demonstrates no hidden positive base.
SINGLE = SUMMARY.replace(ACT1+"\nSi desea visualizar detalle de actividades secundarias, ver hoja 2\n",
                         ACT1+"\n"+ACT2+"\n345678 $ 0,00 4,50 $ 0,00\n")

def test_modern_single_page_exact_three_rows_and_all_totals():
    assert arba(SINGLE,ACK_NOV,expected_cuit="00-00000001-9",expected_period="2026-11",
                expected_transaction="999999990",expected_legal_due=date(2026,12,29))[2]=="Conciliado"
    assert str(arba_footer(SINGLE)[0])=="-150.00"

@pytest.mark.parametrize("bad",[
    SINGLE.replace(ACT2+"\n",""),
    SINGLE.replace(ACT2,ACT1),
    SINGLE.replace(ACT2,ACT2.replace("3,50","99,99")),
    SINGLE.replace(ACT2,ACT2.replace("$ 150,00","$ 151,00")),
    SINGLE.replace("345678 $ 0,00 4,50 $ 0,00","345678 $ 1,00 4,50 $ 0,00"),
    SINGLE.replace(ACT2,ACT2+"\nSi desea visualizar detalle de actividades secundarias, ver hoja 2"),
    SINGLE.replace(ACT2,ACT2+"\n456789 $ 0,00 0,00 $ 0,00"),
    SINGLE.replace("Total ingresos no gravados:\nTotal ingresos gravados:","Total ingresos gravados:\nTotal ingresos no gravados:"),
    SINGLE.replace("Deducciones del contribuyenteDeducciones de los agentes","Otro"),
    SINGLE+"\f"+ANNEX,
])
def test_modern_single_page_rejects_missing_conflicting_or_unknown_layout(bad):
    with pytest.raises(ValueError):arba(bad,ACK_NOV)
