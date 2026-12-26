"""Observed read-only SCT F2051 V101 movement detail (not a filed pair).

One ordinary technical/free-credit layout, strict full rubric/order. The SCT
movement does not contain a declaration transaction or sequence. It can
corroborate recorded historical figures and the filing minute, not independently
prove transaction identity or currently available balance. No writes.
"""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import re
from pypdf import PdfReader

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_iva_local_check import compare, field, normalized
from am_hub_fiscal_onboarding import validate_cuit

# Exact observed server-generated one-page print, after accent/case/space
# normalization. Unobserved special treatments are explicit zero only.
RUBRICS = (
    ("debit", "total debito fiscal del periodo"),
    ("credit", "total credito fiscal del periodo"),
    ("small_credit", "reduccion del saldo tecnico - beneficio a pequenos contrib. - art 12 ley 27.618"),
    ("annual_arca", "ajuste anual del credito fiscal por operaciones exentas - a favor arca"),
    ("annual_taxpayer", "ajuste anual del credito fiscal por operaciones exentas - a favor contribuyente"),
    ("prior_technical", "saldo a favor del periodo anterior (tecnico)"),
    ("exports", "impuesto facturado vinculado con exportaciones o asimilables"),
    ("publishers", "credito fiscal a imputar a otros impuestos por compra de insumos de editores de libros, folletos"),
    ("deferred", "diferimientos f518"),
    ("bono_1145", "bonos fiscales - decreto nro. 1145/09"),
    ("cert_9", "certificados de credito fiscal - rg 4212, art. 9°"),
    ("law_25360", "ley nro. 25.360/2000"),
    ("technical_reorganization", "saldo tecnico a favor proveniente de reorganizaciones de sociedades"),
    ("technical_inheritance", "saldo tecnico a favor proveniente de sucesiones"),
    ("bono_purchase", "bonos de credito fiscal (iva - compras)"),
    ("cert_13", "certificados de credito fiscal - rg 4212, art. 13°"),
    ("preferential_arca", "total de op con tratamiento preferencial ex decreto n° 2054/92-804/96-857/97 y dif, a favor de arca"),
    ("preferential_taxpayer", "total de op con tratamiento preferencial ex decreto n° 2054/92-804/96-857/97 y dif, a favor de contr"),
    ("bono_2054", "bonos de credito fiscal a imputar - decreto n° 2054/92 titulo i"),
    ("technical_released", "saldo a favor del contribuyente liberado"),
    ("technical_transfer", "saldo tecnico a favor transferido producto de reorganizaciones de sociedades"),
    ("technical_heirs", "saldo tecnico transferido a herederos"),
    ("technical_other", 'otros conceptos que disminuyen el "saldo tecnico a favor del contribuyente"'),
    ("technical_arca", "saldo tecnico a favor de arca del periodo"),
    ("technical_favor", "saldo tecnico a favor del responsable del periodo"),
    ("prior_free_gross", "saldo a favor de libre disponibilidad del periodo anterior"),
    ("compensations", "total compensaciones"),
    ("refunds_transfers", "total devoluciones/transferencias"),
    ("free_reorganization", "saldo de libre disponibilidad proveniente de reorganizaciones de sociedades"),
    ("gross_ret_perc", "total retenciones y percepciones en el periodo"),
    ("payments_on_account", "total pagos a cuenta"),
    ("agro_refunded", "monto de retenciones agropecuarias reintegrado en el periodo"),
    ("restitutions", "restituciones de ingresos directos"),
    ("free_transfer", "saldo de libre disponibilidad transferido producto de reorganizaciones de sociedades"),
    ("deductions_ceded", "total retenciones / percepciones cedidas a terceros"),
    ("market_compensation", "compensacion con saldo a pagar del mercado interno"),
    ("arca_export_net", "saldo a favor de arca neto de compensaciones por exportaciones"),
    ("free_favor", "saldo de libre disponibilidad a favor del contribuyente del periodo"),
    ("payable", "saldo de impuesto a favor de arca"),
)
SUPPORTED = {"debit","credit","prior_technical","technical_favor","prior_free_gross","compensations",
             "refunds_transfers","gross_ret_perc","payments_on_account","restitutions","free_favor"}
TAIL=("cuit anterior","saldo de libre disponibilidad proveniente de reorganizaciones de sociedades",
      "cuit importe","pagina 1 de 1")
LIMIT=10_000_000
ZERO=Decimal("0.00")
MONEY=r"((?:0|[1-9][0-9]{0,15}|[1-9][0-9]{0,2}(?:\.[0-9]{3})+),[0-9]{2})"


class Hold(ValueError):
    pass


def need(ok,reason):
    if not ok:
        raise Hold(reason)


def _pdf(raw,limit):
    need(type(raw) is bytes and 0<len(raw)<=LIMIT and raw.startswith(b"%PDF-"),"pdf_shape")
    pdf=PdfReader(BytesIO(raw))
    need(not pdf.is_encrypted and 1<=len(pdf.pages)<=limit,"pdf_layout")
    pages=[p.extract_text(extraction_mode="layout") or "" for p in pdf.pages]
    need(all(p and "\f" not in p for p in pages),"pdf_extract")
    return "\n".join(pages)


def _line(value):
    return re.sub(r"[ \t]+"," ",normalized(value).strip())


def _movement(raw,owner,period,holder,expected_minute):
    lines=[_line(s) for s in _pdf(raw,1).splitlines() if s.strip()]
    need(len(lines)==9+len(RUBRICS)+len(TAIL),"movement_rubric_inventory")
    h=re.fullmatch(r"cuit nº: ([0-9]{2}-[0-9]{8}-[0-9]) establecimiento: 0",lines[0])
    need(h is not None and validate_cuit(h[1])==owner,"movement_owner")
    need(lines[1]=="iva simple apellido y nombre o razon social: "+holder,"movement_holder")
    op=re.fullmatch(r"f\. 2051 version 101 fecha de la operacion: (\d{2}/\d{2}/\d{4} \d{2}:\d{2})",lines[2])
    need(op is not None and datetime.strptime(op[1],"%d/%m/%Y %H:%M")==expected_minute
         and expected_minute.strftime("%d/%m/%Y %H:%M")==op[1],"movement_operation_minute")
    need(lines[3:8]==["datos de la declaracion jurada","periodo impuesto concepto subconcepto","fiscal",
        period.replace("-","/")+" 30 - impuesto al valor agregado 19 - declaracion jurada 19 - declaracion jurada",
        "ley 23349 y sus modificaciones"],"movement_tax_scope")
    # Heading and all financial lines, plus exact empty reorganization table
    # footer. A missing/duplicated/extra row, even zero, is not equivalent.
    need(lines[8]=="determinacion del impuesto","movement_heading")
    values={}
    for (key,label),line in zip(RUBRICS,lines[9:9+len(RUBRICS)]):
        m=re.fullmatch(re.escape(label)+r" \$ "+MONEY,line)
        need(m is not None,"movement_rubric_or_amount")
        value=Decimal(m[1].replace(".","").replace(",","."))
        need(value.is_finite() and ZERO<=value<Decimal("10000000000000000") and (key in SUPPORTED or value==ZERO),"movement_unsupported_adjustment")
        values[key]=value
    need(tuple(lines[9+len(RUBRICS):])==TAIL,"movement_footer")
    return values


def _accepted_original_receipt(text,owner,period,reference):
    """Full observed native SETI F2051 V101 receipt inventory."""
    lines=[_line(s) for s in text.splitlines() if s.strip()]
    need(len(lines)==22,"receipt_inventory")
    expected={
        0:"presentacion de dj por internet",1:"acuse de recibo de dj",2:"organismo recaudador: arca",
        3:"formulario: 2051 v101 - iva simple",5:"impuesto: 30 - iva",
        6:"concepto: 19 - obligacion",7:"mensual/anual",8:"subconcepto: 19 - obligacion",9:"mensual/anual",
        10:"periodo: "+period,14:"nro. de transaccion: "+reference,
        16:"usuario autenticado por: arca (clavefiscal)",18:"verificador de integridad (algoritmo md5)",
        20:"conserve este acuse de recibo como comprobante de presentacion",21:"datos sujetos a verificacion",
    }
    need(all(lines[i]==v for i,v in expected.items()),"receipt_structure")
    cuit=re.fullmatch(r"cuit: ([0-9]{2}-[0-9]{8}-[0-9])",lines[4])
    need(cuit is not None and validate_cuit(cuit[1])==owner
         and re.fullmatch(r"nro\. verificador: [0-9]{6}",lines[11])
         and re.fullmatch(r"cantidad de registros: [0-9]{2}",lines[12])
         and re.fullmatch(r"codigo de control: [a-z0-9]{6}",lines[15]),"receipt_identity_or_structure")
    token=re.fullmatch(r"\[[0-9]{6}f2051\.([0-9a-f]{32})\.b[0-9]{2}\]",lines[17])
    digest=re.fullmatch(r"\[([0-9a-f]{32})\]",lines[19])
    need(token is not None and digest is not None and token[1]==digest[1],"receipt_integrity_structure")
    filed=re.fullmatch(r"fecha de presentacion: ([0-9]{4}-[0-9]{2}-[0-9]{2}) hora: ([0-9]{2}:[0-9]{2}:[0-9]{2})",lines[13])
    need(filed is not None,"receipt_filing_date")
    return datetime.fromisoformat(filed[1]+"T"+filed[2]),digest[1]


def _accepted_original_detail(text,owner,period,reference,digest,filed):
    """Exact, explicitly presented Portal IVA ordinary-credit print layout."""
    lines=[_line(s) for s in text.splitlines() if s.strip()]
    need(len(lines) in (30,37),"detail_inventory")
    expected={
        1:"inicio / comprobante declaracion jurada",2:"inicio / comprobante declaracion jurada",
        3:"comprobante declaracion jurada | "+period[5:]+"/"+period[:4],
        4:"original - presentada",5:"a continuacion, podes visualizar e imprimir el formulario de la declaracion jurada que presentaste.",
        6:"cuit denominacion",8:"periodo secuencia",9:"impuesto al valor "+period.replace("-","")+" original",
        10:"agregado fecha de presentacion nro. de transaccion",11:filed.strftime("%d/%m/%Y")+" "+reference,
        12:"codigo de identificacion de",13:"presentacion (md5)",14:"f.2051 v.100 "+digest,
        15:"determinacion del impuesto",20:"determinacion de la posicion mensual",
        27:"utilizando la aplicacion aprobada por arca, sin omitir ni falsear dato alguno que deba contener, siendo fiel expresion",
        28:"de la verdad conforme lo dispuesto por el articulo 28 del decreto 1397/79, texto sustituido por el articulo 1 de su",
        29:"similar n° 658/02",
    }
    need(lines[0] in {"iva simple","iva simple \uf007"} and all(lines[i]==v for i,v in expected.items()),"detail_structure")
    holder=re.fullmatch(r"([0-9]{2}-[0-9]{8}-[0-9]) (.{1,200})",lines[7])
    need(holder is not None and validate_cuit(holder[1])==owner,"detail_holder")
    money_labels={
        16:"total del debito fiscal del periodo",17:"total del credito fiscal del periodo",
        18:"saldo tecnico a favor del contribuyente del periodo anterior",19:"saldo tecnico a favor del contribuyente",
        21:"saldo tecnico a favor de arca",22:"saldo tecnico a favor del contribuyente",
        23:"saldo a favor de libre disponibilidad del periodo anterior neto de usos",
        24:"total de retenciones, percepciones y pagos a cuenta neto de restituciones",
        25:"saldo de libre disponibilidad a favor del contribuyente del periodo"}
    need(all(re.fullmatch(re.escape(label)+r" \$ "+MONEY,lines[i]) for i,label in money_labels.items()),"detail_financial_rubric")
    # Body print glyph is optional presentation chrome, not a fiscal field.
    declaration="declaro que los datos consignados en este formulario son correctos, completos y que he confeccionado la presente"
    need(lines[26] in {declaration,declaration+"⎙"},"detail_declaration")
    if len(lines)==37:
        need(lines[30:32]==["volver","iva simple"] and re.fullmatch(r"v [0-9]{4}\.[0-9]+\.[0-9]+-[0-9]{12}:[0-9]{2}",lines[32])
             and re.fullmatch(r"\[core version [0-9]{4}\.[0-9]+\.[0-9]+-[0-9]{12}\]",lines[33])
             and lines[34:]==["envianos tu consulta","sitio web de arca","⎙"],"detail_print_footer")
    return holder[2]


def review_sct_filed_movement(movement, detail, receipt, *, owner, period, expected_reference, observed_on, pins, today=None):
    """Three unchanged pinned private PDFs; same filing context only.

    The declaration and accepted receipt prove the exact original pair. SCT
    has no ref/sequence in its document; corroboration is contextual on
    same CUIT, name, period, tax, establishment, operation minute and
    reviewed amounts. Default cutoff is current Argentina day; explicit today
    is the surrounding private reader's reviewed date, not issuer authority.
    No bank/payment/current availability can be inferred.
    """
    from am_hub_fiscal_iva_historical_replay import _declared, _flags
    base=dict(mode="SCT_RECORDED_HISTORICAL_MOVEMENT_ONLY",disposition="HOLD",
              contextual_corroboration=False,sct_transaction_linked=False,sct_sequence_linked=False,
              current_availability_verified=False,authority_verified=False,eligibility_verified=False,**_flags())
    try:
        if today is None:today=datetime.now(TZ).date()
        need(type(today) is date and type(observed_on) is date and observed_on<=today and type(period) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",period)
             and type(owner) is str and re.fullmatch(r"[0-9]{11}",owner)
             and validate_cuit(owner)==owner and type(expected_reference) is str and re.fullmatch(r"[0-9]{8,16}",expected_reference),"scope")
        raws={"sct_movement":movement,"ddjj":detail,"acuse":receipt}
        need(type(pins) is dict and set(pins)==set(raws) and len(set(pins.values()))==3
             and all(type(v) is str and re.fullmatch(r"[0-9a-f]{64}",v) and type(raws[k]) is bytes
                     and 0<len(raws[k])<=LIMIT and sha256(raws[k]).hexdigest()==v for k,v in pins.items()),"pins")
        d,a=_pdf(detail,8),_pdf(receipt,8)
        filed,digest=_accepted_original_receipt(a,owner,period,expected_reference)
        holder=_accepted_original_detail(d,owner,period,expected_reference,digest,filed)
        pair=compare(d,a,expected_cuit=owner,expected_period=period,expected_transaction=expected_reference,expected_sequence="original")
        checks=pair["controles"]
        need(pair["presentacion"]=="Acreditada" and checks.get("huella_declarada_coincide") is True
             and all(v for k,v in checks.items() if k!="saldos_en_acuse"),"original_pair")
        need(period<filed.strftime("%Y-%m") and filed.date()<=observed_on,"filing_date")
        v=_movement(movement,owner,period,holder,filed.replace(second=0,microsecond=0))
        reported=_declared(detail)
        prior_uses=v["compensations"]+v["refunds_transfers"]
        free_net=v["prior_free_gross"]-prior_uses
        deductions_net=v["gross_ret_perc"]+v["payments_on_account"]-v["restitutions"]
        technical=v["prior_technical"]+v["credit"]-v["debit"]
        # Exact observed credit layout only. Declared use of prior SLD is not
        # inferred from other SCT current account rows; no payment allocation.
        need(free_net>=ZERO and deductions_net>=ZERO and technical>ZERO and
             technical==v["technical_favor"] and v["free_favor"]>ZERO and
             v["free_favor"]==free_net+deductions_net,"movement_arithmetic")
        expected={"debito":v["debit"],"credito":v["credit"],"tecnico_anterior":v["prior_technical"],
                  "libre_anterior_neto":free_net,"deducciones":deductions_net,
                  "tecnico_favor":v["technical_favor"],"libre_favor":v["free_favor"],"saldo_pagar":ZERO}
        need(reported==expected,"movement_declared_conflict")
        return dict(base,disposition="filing_recorded_contextual_match",contextual_corroboration=True,
                    original_pair_match=True,operation_minute_matches_pair=True,reported_only=True,
                    prior_technical=v["prior_technical"],gross_prior_free=v["prior_free_gross"],
                    reported_compensations=v["compensations"],reported_refunds_transfers=v["refunds_transfers"],
                    prior_uses=prior_uses,prior_free_net=free_net,gross_ret_perc=v["gross_ret_perc"],
                    reported_payments_on_account=v["payments_on_account"],reported_restitutions=v["restitutions"],
                    deductions_net=deductions_net,technical_favor=v["technical_favor"],free_favor=v["free_favor"],
                    holds=["sct_transaction_and_sequence_not_embedded","filing_recorded_only",
                           "current_available_balance_not_reconciled","current_deduction_eligibility_not_proven"])
    except Hold as exc:
        return dict(base,reason=str(exc))
    except Exception:
        return dict(base,reason="scope_or_layout_unverified")
