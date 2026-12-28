"""Independent wholly synthetic regressions for recovered exact source modules."""
from datetime import date,timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import pytest
from reportlab.pdfgen import canvas

from am_hub_fiscal_arba_deduction_replay import review_current_source_inventory,review_current_source_packet,CURRENT_FORMAT
from am_hub_fiscal_cm05_legacy_review import review_operator_transcript,review_legacy_pdf,review_saved_inventory,_TRANSCRIPT_LABELS
from am_hub_fiscal_payment_document import parse_native_paid_receipt,parse_native_vep
from am_hub_fiscal_recovered_iva_payment_review import review_archived_iva_payment
from am_hub_fiscal_iibb_local_check import verified_cm03_facts
from am_hub_fiscal import extraer_cm05_pdf
from am_hub_fiscal_comarb_review import _NAMES
from test_fiscal_arba_deduction_replay import source_rows,zip_for,fixed
from test_fiscal_iva_payable import PAYABLE
from test_fiscal_iibb_local_check import CM,SIFERE_ACK

OWNER="00000000019";REF="9999999990";VREF="9999999994";DAY=date(2026,12,21)


def safe(r):
    assert r["external_actions"]==0
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert OWNER not in str(r) and REF not in str(r)


def pdf_pages(pages):
    b=BytesIO();p=canvas.Canvas(b,invariant=True)
    for page in pages:
        t=p.beginText(20,780);t.setFont("Courier",8)
        for line in page:t.textLine(line)
        p.drawText(t);p.showPage()
    p.save();return b.getvalue()


def pdf(text):
    return pdf_pages([text.splitlines()])


def arba(raw,**kw):
    args=dict(owner=OWNER,period="2026-11",observed_on=DAY,today=DAY,
              source_sha256=sha256(raw).hexdigest() if raw is not None else None)
    args.update(kw);return review_current_source_inventory(raw,**args)


def test_current_arba_signed_inventory_no_applied_ddjj_or_authority(tmp_path):
    raw=zip_for();r=arba(raw);safe(r)
    assert r["disposition"]=="current_source_inventory_review_only" and r["roles"]["P"]["reported_amounts"]=={"gross":"25.00","refunds":"2.00","net":"23.00"}
    assert r["roles"]["R"]["records"]==1 and r["roles"]["B"]["by_reported_currency_code"]["1"]["net"]=="30.00"
    assert r["allowable_deductions"] is None and r["unreported_roles"]=="unknown_not_zero"
    d=tmp_path.resolve();d.chmod(0o700);p=d/"source.zip";p.write_bytes(raw);p.chmod(0o600)
    packet=json.dumps(dict(format=CURRENT_FORMAT,route=["IIBB","BUENOS AIRES"],owner_cuit=OWNER,period="2026-11",
        observed_on=DAY.isoformat(),source=dict(name=p.name,sha256=sha256(raw).hexdigest()))).encode()
    assert review_current_source_packet(d,packet,today=DAY)==r
    assert p.read_bytes()==raw and list(d.iterdir())==[p]


@pytest.mark.parametrize("bad",["missing","missing_member","empty_member","duplicate","wrong_owner","wrong_period","open","stale","wrong_pin"])
def test_arba_missing_or_conflicting_source_never_zero(bad):
    rows=source_rows();args={};raw=zip_for(rows)
    if bad=="missing":raw=None
    if bad=="missing_member":del rows["B"];raw=zip_for(rows)
    if bad=="empty_member":rows["B"]=[];raw=zip_for(rows)
    if bad=="duplicate":rows["R"].append(rows["R"][0]);raw=zip_for(rows)
    if bad=="wrong_owner":raw=zip_for(owner="00000000027")
    if bad=="wrong_period":raw=zip_for(period="202610M")
    if bad=="open":args.update(observed_on=date(2026,11,25),today=date(2026,11,25))
    if bad=="stale":args["observed_on"]=DAY-timedelta(days=1)
    if bad=="wrong_pin":args["source_sha256"]="a"*64
    r=arba(raw,**args);safe(r);assert r["disposition"]=="HOLD" and "roles" not in r and not r["current_no_rows_verified"]


def test_arba_bank_currency_and_repeated_reference_review_only():
    rows=source_rows();rows["B"].append(rows["B"][0][:45]+"21"+fixed("5.00"))
    line=rows["R"][0];rows["R"].append(line[:13]+"04/11/2026"+line[23:])
    r=arba(zip_for(rows));safe(r)
    assert r["roles"]["B"]["by_reported_currency_code"]["2"]["net"]=="5.00"
    assert r["roles"]["B"]["non_peso_records"]==1 and r["allowable_deductions"] is None
    assert r["roles"]["R"]["repeated_document_reference_groups"]==1


ACK="\n".join(["Presentación de DJ por Internet","Acuse de recibo de DJ","Organismo Recaudador: ARCA",
    "Formulario: 2051 v101 - IVA SIMPLE","CUIT: 00-00000001-9","Impuesto: 30 - IVA",
    "Concepto: 19 - OBLIGACION","MENSUAL/ANUAL","Subconcepto: 19 - OBLIGACION","MENSUAL/ANUAL",
    "Período: 2026-11","Nro. verificador: 999999","Cantidad de registros: 99",
    "Fecha de Presentación: 2026-12-15 Hora: 10:00:00","Nro. de Transacción: "+REF,
    "Código de Control: DEMO01","Usuario autenticado por: ARCA (ClaveFiscal)",
    "[999999F2051."+"a"*32+".b99]","Verificador de integridad (algorítmo MD5)","["+"a"*32+"]",
    "Conserve este Acuse de Recibo como comprobante de presentación","Datos sujetos a verificación"])
D="Original - Presentada\n"+PAYABLE
V="\n".join(["VEP","Volante Electrónico de Pago",
    "Atención: este VEP esta pendiente de pago y expira en 15 día/s","Nro. VEP: "+VREF,
    "Organismo Recaudador: ARCA","Tipo de Pago: ARCA - OTROS PAGOS","Descripción Reducida: ARCA11/26",
    "CUIT: 00-00000001-9","Concepto: 19 OBLIGACION MENSUAL/ANUAL","Subconcepto: 19 OBLIGACION MENSUAL/ANUAL",
    "Período: 2026-11","Generado por el Usuario: DEMO","Fecha Generación: 2026-12-16 Hora: 09:00:00",
    "Día de Expiración: 2026-12-31","IVA (30) $ 40,00","Importe total a pagar: $ 40,00"])
P="\n".join(["VEP","Comprobante de Pago","Datos del VEP:","Nro. VEP: "+VREF,"Organismo Recaudador: ARCA",
    "Tipo de Pago: IVA - Saldo DJ","Descripción Reducida: IVA DJ11/26","CUIT: 00-00000001-9",
    "Concepto: 19 OBLIGACION MENSUAL/ANUAL","Subconcepto: 19 OBLIGACION MENSUAL/ANUAL","Período: 2026-11",
    "Generado desde la presentación de DJ "+REF,"    nro:","Generado por el Usuario: DEMO","IVA (30) $40,00",
    "Datos del comprobante de Pago:","Entidad de Pago: INTERBANKING","Medio de Pago: HomeBanking-EFECTIVO",
    "Debito en cuenta del Banco: BANCO DEMO","Nro. de Transacción: 999999999001","Código de Control: 000042",
    "Fecha de Pago: 2026-12-17 Hora: 11:00:00","IMPORTE PAGADO $40,00"])


def payment(ddjj=D,ack=ACK,vep=V,paid=P,**kw):
    source={"ddjj":ddjj,"acuse":ack,"vep":vep,"payment":paid}
    files={k:pdf(v) for k,v in source.items() if v is not None};pins={k:sha256(v).hexdigest() for k,v in files.items()}
    args=dict(owner=OWNER,period="2026-11",reference=REF,observed_on=DAY,today=DAY);args.update(kw)
    return review_archived_iva_payment(files,pins,**args)


def test_native_paid_receipt_and_printer_are_distinct_3_9_imports():
    p=parse_native_paid_receipt(P,("IVA","NACIONAL"),observed_on=DAY)
    v=parse_native_vep(V,("IVA","NACIONAL"),observed_on=DAY)
    assert p.amount==v.amount==Decimal("40.00") and p.filing_ref==REF and v.printed_pending
    assert p.payment_ref!=v.ref
    with pytest.raises(ValueError):parse_native_paid_receipt(V,("IVA","NACIONAL"),observed_on=DAY)
    with pytest.raises(ValueError):parse_native_vep(P,("IVA","NACIONAL"),observed_on=DAY)


def test_archived_iva_exact_payment_match_not_current_imputation():
    r=payment();safe(r);assert r["disposition"]=="archived_documentary_review_only",r
    assert r["filing_document_matched"] and r["payment_document_matched"] and r["receipt_exact_printed_vep_matched"]
    assert r["payment_state"]=="native_receipt_document_matched_current_imputation_unverified"


def test_archived_iva_same_day_old_vep_is_not_paid_by_receipt():
    old=V.replace("expira en 15 día/s","expira hoy").replace("2026-12-31","2026-12-16").replace(VREF,"9999999995").replace("$ 40,00","$ 50,00")
    r=payment(vep=old);safe(r)
    assert r["filing_document_matched"] and r["payment_document_matched"] and r["receipt_has_other_archived_vep"]
    assert r["old_vep_declared_amount_or_timing_conflict"] and r["printed_expiry_elapsed"] and not r["receipt_exact_printed_vep_matched"]


def test_archived_iva_zero_not_paid_no_new_vep():
    zero=D.replace("neto de restituciones $ 2,00","neto de restituciones $ 42,00").replace("Saldo de impuesto a favor de ARCA $ 40,00","Saldo de impuesto a favor de ARCA $ 0,00")
    r=payment(ddjj=zero,vep=None,paid=None);safe(r)
    assert r["filing_document_matched"] and r["declared_position"]=="zero_final_payable" and not r["payment_document_matched"]


@pytest.mark.parametrize("bad",["ack_period","ack_hash","ddjj_state","paid_owner","paid_period","paid_ref","paid_amount","payment_ref_alias","consolidated","paid_early","old_same_ref_diff_amount","old_hoy_false","generated_as_payment"])
def test_archived_iva_identity_money_state_and_dates_fail_closed(bad):
    ddjj=D;ack=ACK;vep=V;paid=P
    if bad=="ack_period":ack=ack.replace("2026-11","2026-10")
    if bad=="ack_hash":ack=ack.replace("a"*32,"b"*32)
    if bad=="ddjj_state":ddjj=ddjj.replace("Original - Presentada","Original - Pendiente")
    if bad=="paid_owner":paid=paid.replace("00-00000001-9","00-00000002-7")
    if bad=="paid_period":paid=paid.replace("2026-11","2026-10")
    if bad=="paid_ref":paid=paid.replace(REF,"9999999992")
    if bad=="paid_amount":paid=paid.replace("$40,00","$39,99")
    if bad=="payment_ref_alias":paid=paid.replace("999999999001","00"+VREF)
    if bad=="consolidated":paid=paid.replace("Datos del VEP:","Datos del VEP Consolidado:")
    if bad=="paid_early":paid=paid.replace("2026-12-17","2026-12-14")
    if bad=="old_same_ref_diff_amount":vep=vep.replace("$ 40,00","$ 50,00")
    if bad=="old_hoy_false":vep=vep.replace("expira en 15 día/s","expira hoy")
    if bad=="generated_as_payment":paid=V
    r=payment(ddjj,ack,vep,paid);safe(r)
    assert r["disposition"]=="HOLD" and not r["payment_document_matched"]


def test_cm03_exact_pair_facts_retain_jurisdiction_payables_separately():
    facts=verified_cm03_facts(CM,SIFERE_ACK,expected_cuit=OWNER,expected_period="2026-10",
        expected_transaction="9999999991",expected_sequence="original",observed_on=DAY)
    assert facts["matched"] and sum(v[-1] for _,v in facts["rows"])==facts["total"]
    with pytest.raises(ValueError):verified_cm03_facts(CM,SIFERE_ACK.replace("2026-10","2026-09"),
        expected_cuit=OWNER,expected_period="2026-10",expected_transaction="9999999991",expected_sequence="original",observed_on=DAY)


def cm_pages():
    filing="Datos DDJJ presentada el 10/06/2026 - 11:00:00 ante ARCA, Nº de Transacción "+REF
    sorted_header=["OSIRIS","Impuesto sobre los Ingresos Brutos","N° de Formulario","Convenio Multilateral","5867","N° Verificador","Solo Presentación",
        "CM 05 000042","CUIT: 00-00000001-9 Contribuyente: DEMO Sede: 902","Anticipo: 202500 Secuencia: Original Tipo: Resto",filing]
    native_header=["Impuesto sobre los Ingresos Brutos","Convenio Multilateral","OSIRIS","CM 05","N° de Formulario","N° Verificador","CUIT:",
        "Anticipo:","Contribuyente:","Secuencia:","Sede:","Tipo:","Solo Presentación","00-00000001-9","5867","000042","DEMO 902","202500 Original Resto",filing]
    summary=["Resumen del período fiscal","Jurisdicción Coeficiente Base Imponible Ant. Liquidado Retenciones Percepciones S. F. Contribuyente"]
    unified=["Determinación del Coeficiente Unificado","Jurisdicción Fecha Inicio Fecha Cese Coeficiente Ingresos Coeficiente Gastos Coeficiente Unificado"]
    native_unified=[unified[0],"Jurisdicción Coeficiente Ingresos Coeficiente Gastos Coeficiente UnificadoFecha CeseFecha Inicio"]
    for i,name in enumerate(_TRANSCRIPT_LABELS):
        key=f"{901+i} {name.upper()}";old=["0,3000","0,7000"][i] if i<2 else "0,0000"
        new=["0,4000","0,6000"][i] if i<2 else "0,0000"
        summary.append(f"{key} {old} 1.234,00 0,00 0,00 0,00 0,00")
        unified.append(f"{key} 01/01/2020 {new} {new} {new}")
        native_unified.append(f"{key} {new} {new} {new}01/01/2020")
    summary+=["El que suscribe DEMO , DNI Nro.: 00000000019 en carácter de TITULAR declara que los datos consignados en este formulario son correctos y",
        "completos, y que esta declaración se ha realizado utilizando el software/aplicativo aprobado por la Comisión Arbitral/ARCA, sin omitir ni falsear dato alguno que deba",
        "contener siendo fiel expresión de la verdad."]
    return [native_header+summary,["unreviewed"],native_header+native_unified,["unreviewed"]],["\n".join(sorted_header+summary),"unreviewed","\n".join(sorted_header+unified),"unreviewed"]


def cm_review(native,transcript):
    raw=pdf_pages(native);t=json.dumps(transcript,ensure_ascii=False).encode()
    return review_operator_transcript(raw,t,expected_owner=OWNER,exercise="2025",expected_reference=REF,
        pdf_sha256=sha256(raw).hexdigest(),transcript_sha256=sha256(t).hexdigest(),observed_on=DAY,today=DAY)


def test_cm05_two_exact_extracts_distinct_summary_and_unified():
    r=cm_review(*cm_pages());safe(r)
    assert r["disposition"]=="operator_transcript_archived_original_structural_review_only",r
    assert r["native_pdf_exact_rows_matched"] and r["jurisdiction_count"]==24 and r["all_four_sums_exact"]
    assert r["summary_vs_unified_difference_count"]==2 and not r["transcript_external_binding_verified"]


@pytest.mark.parametrize("bad",["money","date","coef_swap","owner","verifier","duplicate","native_header","footer","partial"])
def test_cm05_exact_rows_fail_despite_aggregate_sums(bad):
    native,t=cm_pages()
    if bad=="money":native[0][21]=native[0][21].replace("1.234,00","1.235,00")
    if bad=="date":native[2][21]=native[2][21].replace("01/01/2020","02/01/2020")
    if bad=="coef_swap":native[2][21]=native[2][21].replace("0,4000","0,6000");native[2][22]=native[2][22].replace("0,6000","0,4000")
    if bad=="owner":native[0][13]="00-00000002-7"
    if bad=="verifier":native[0][15]=native[2][15]="000043"
    if bad=="duplicate":native[2][21]=native[2][22]
    if bad=="native_header":native[2][20]=native[2][20].replace("UnificadoFecha","Unificado Fecha")
    if bad=="footer":native[0].pop()
    if bad=="partial":native[2]=[]
    r=cm_review(native,t);safe(r);assert r["disposition"]=="HOLD"


def test_legacy_summary_only_and_saved_rows_cannot_prove_effective_coef():
    rows=[f"{901+i} {name} "+("0,4000 "*2+"0,4000" if i==0 else "0,6000 "*2+"0,6000" if i==1 else "0,0000 "*2+"0,0000")
          for i,name in enumerate(_NAMES)]
    raw=pdf_pages([["CM 05 DEMO","202500 Original","00-00000001-9","Resumen del período fiscal",*rows]])
    old=extraer_cm05_pdf(raw)
    assert len(old["coeficientes"])==24
    r=review_legacy_pdf(raw,expected_owner=OWNER,exercise="2025",pin=sha256(raw).hexdigest(),observed_on=DAY,today=DAY)
    safe(r);assert r["disposition"]=="HOLD"
    stored=[dict(x,id="DEMO-"+x["codigo"],cliente="DEMO",cuit=OWNER,ejercicio="2025",periodo_aplicacion="2026",archivo_id="DEMO-FILE") for x in old["coeficientes"]]
    r=review_saved_inventory(stored,expected_client="DEMO",expected_owner=OWNER,expected_file_id="DEMO-FILE",target_period="2026-12")
    safe(r);assert r["disposition"]=="stored_inventory_structural_review_only" and not r["source_table_attribution_checked"]


OLDER_D="\n".join(["CUIT Denominación","00-00000001-9        DEMO","Período Secuencia","Impuesto al Valor Agregado 202611 Original",
    "Fecha de presentación Nro. de transacción","15/12/2026 "+REF,"Código de identificación de presentación (MD5)",
    "F.2051 V.100 "+"a"*32,"Determinación del impuesto","Total del débito fiscal del período $ 100,00",
    "Total del crédito fiscal del período $ 40,00","Saldo técnico a favor del contribuyente del período anterior $ 10,00",
    "Saldo técnico a favor de ARCA $ 50,00","Determinación de la posición mensual","Saldo técnico a favor de ARCA $ 50,00",
    "Saldo a favor de libre disponibilidad del período anterior neto de usos $ 8,00",
    "Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ 2,00","Saldo de impuesto a favor de ARCA $ 40,00",
    "Declaro que los datos consignados en este formulario son correctos, completos y que he confeccionado la presente utilizando la aplicación aprobada por ARCA, sin omitir ni falsear dato alguno que deba contener, siendo fiel expresión",
    "de la verdad conforme lo dispuesto por el artículo 28 del Decreto 1397/79, texto sustituido por el artículo 1 de su similar N° 658/02"])
OLDER_ACK=ACK.replace("Nro. verificador: 999999","Nro. verificador: 99999").replace("Usuario autenticado por: ARCA (ClaveFiscal)","Usuario autenticado por: ARCA (ClaveFiscal)\nPresentada por el usuario: 00000000027")


def test_older_exact_accepted_pair_v101_operator_field_and_v100_full_print():
    old=V.replace("expira en 15 día/s","expira hoy").replace("2026-12-31","2026-12-16").replace(VREF,"9999999995").replace("$ 40,00","$ 50,00")
    r=payment(ddjj=OLDER_D,ack=OLDER_ACK,vep=old,paid=P);safe(r)
    assert r["disposition"]=="archived_documentary_review_only",r
    assert r["pair_layout"]=="older_v100_complete_original_print" and r["filing_document_matched"] and r["payment_document_matched"]
    assert r["receipt_has_other_archived_vep"] and r["old_vep_declared_amount_or_timing_conflict"]


@pytest.mark.parametrize("bad",["verifier_width","operator_width","operator_label","operator_extra","old_ack_mixed","old_detail_mixed","sequence","digest","reference","date","owner","rubric","footer","extra_line","missing_line","future","arithmetic"])
def test_older_full_original_pair_rejects_non_observed_shape_or_mismatch(bad):
    d=OLDER_D;a=OLDER_ACK
    if bad=="verifier_width":a=a.replace("Nro. verificador: 99999","Nro. verificador: 999999")
    if bad=="operator_width":a=a.replace("00000000027","0000027")
    if bad=="operator_label":a=a.replace("Presentada por el usuario","Rechazada por el usuario")
    if bad=="operator_extra":a=a.replace("Presentada por el usuario: 00000000027","Presentada por el usuario: 00000000027\nObservación")
    if bad=="old_ack_mixed":a=ACK
    if bad=="old_detail_mixed":d=D
    if bad=="sequence":d=d.replace("202611 Original","202611 Rectificativa")
    if bad=="digest":d=d.replace("a"*32,"b"*32)
    if bad=="reference":d=d.replace(REF,"9999999992")
    if bad=="date":d=d.replace("15/12/2026","16/12/2026")
    if bad=="owner":d=d.replace("00-00000001-9","00-00000002-7")
    if bad=="rubric":d=d.replace("Determinación de la posición mensual","Otra determinación")
    if bad=="footer":d=d.replace("expresión","afirmación")
    if bad=="extra_line":d+="\nObservación"
    if bad=="missing_line":d=d.replace("Determinación del impuesto\n","")
    if bad=="future":d=d.replace("15/12/2026","22/12/2026");a=a.replace("2026-12-15","2026-12-22")
    if bad=="arithmetic":d=d.replace("Saldo de impuesto a favor de ARCA $ 40,00","Saldo de impuesto a favor de ARCA $ 41,00")
    r=payment(ddjj=d,ack=a);safe(r);assert r["disposition"]=="HOLD" and not r["filing_document_matched"]
