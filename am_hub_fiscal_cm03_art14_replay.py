"""Private historical CM03 + Consultas Art14 jurisdiction detail corroboration.

Exact observed one-page original pair and two browser-printed historical
jurisdiction views, not issuer-authenticated detail bytes or a calculation.
The print has no transaction ref or fiscal-treatment/principal indicator
text; national-total panel is not in this print. No current rules, debt,
independent deductions, or fiscal authority can be inferred.
"""
from collections import Counter
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import re

from pypdf import PdfReader

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_iibb_local_check import check_cm03_pair, _cm03_header, _CM03_NEGATIVE
from am_hub_fiscal_iva_local_check import normalized
from am_hub_fiscal_onboarding import validate_cuit

JURIS={"901":("caba","ciudad autonoma de buenos aires"),"921":("santa fe","santa fe")}
LIMIT=4_000_000
ZERO=Decimal("0.00")
MONEY_ZERO=r"\$ ?0,00"
LIQUIDATION=(
    "impuesto determinado","saldo a favor ddjj anteriores","total retenciones soportadas",
    "total de recaudaciones bancarias soportadas","total percepciones a deducir",
    "total percepciones aduaneras a deducir","total de deducciones",
    "subtotal a favor del contribuyente","subtotal a favor de la d.g.r.",
    "total o tros debitos","intereses","monto a ingresar","subtotal 2 a favor del contribuyente",
    "creditos de este anticipo","pagos no bancarios","o tros creditos","m onto a pagar",
    "total a favor del contribuyente",
)
ROLES=("ddjj","acuse","jur901","jur921")
SIRCAR_ROLES=("sircar_ret_921","sircar_perc_921")


class Hold(ValueError):
    pass


def need(ok,reason):
    if not ok:raise Hold(reason)


def _pdf(raw):
    need(type(raw) is bytes and 0<len(raw)<=LIMIT and raw.startswith(b"%PDF-"),"pdf_shape")
    p=PdfReader(BytesIO(raw))
    need(not p.is_encrypted and len(p.pages)==1,"pdf_layout")
    t=p.pages[0].extract_text(extraction_mode="layout") or ""
    need(t.strip() and "\f" not in t,"pdf_extract")
    return t


def _lines(text):
    return [" ".join(normalized(l).split()) for l in text.splitlines() if l.strip()]


def _original_pair(d,a,owner,period,reference,observed):
    """Reuse established pair check, then exact observed zero table inventory."""
    pair=check_cm03_pair(d,a,expected_cuit=owner,expected_period=period,expected_transaction=reference,
                         expected_sequence="original",observed_on=observed)
    need(pair[2]=="Conciliado","original_pair")
    _d,cuit,actual,sequence,tx,filed=_cm03_header(d,observed_on=observed)
    lines=_lines(d); ack=_lines(a)
    need(len(lines)==20 and len(ack)==25,"pair_inventory")
    expected={
        0:"impuesto sobre los ingresos brutos",1:"convenio multilateral",2:"dj mensual - cm03",
        6:"anticipo: "+period.replace("-",""),7:"secuencia: original",9:"jurisdicciones incluidas",
        10:"jurisdiccion anticipo valores restan valores suman a favor a favor fisco a pagar",
        11:"impuesto contribuyente",12:"determinado",
        18:"formulario son correctos y completos, y que esta declaracion se ha realizado utilizando el software/aplicativo aprobado por la comision arbitral,",
        19:"sin omitir ni falsear dato alguno que deba contener siendo fiel expresion de la verdad.",
    }
    need(all(lines[i]==value for i,value in expected.items()),"declaration_structure")
    hd=re.fullmatch(r"cuit: ([0-9]{2}-[0-9]{8}-[0-9]) n° verificador: ([0-9]{6})",lines[3])
    name=re.fullmatch(r"razon social: (.{1,200}) n° formulario: 5866",lines[4])
    need(hd is not None and validate_cuit(hd[1])==owner and name is not None
         and re.fullmatch(r"sede: (?:901|921) estado: presentada",lines[5]),"declaration_header")
    need(lines[8]=="datos presentacion arca: ddjj presentada el "+filed.strftime("%d/%m/%Y - %H:%M:%S")
         +" ante arca, nº de transaccion: "+reference,"declaration_filing")
    for idx,label in ((13,"caba"),(14,"santa fe"),(15,"totales")):
        need(re.fullmatch(re.escape(label)+r" "+(MONEY_ZERO+r" ")*5+MONEY_ZERO,lines[idx]),"nonzero_or_missing_summary")
    need(re.fullmatch(r"total a pagar: "+MONEY_ZERO,lines[16]) and
         re.fullmatch(r"el que suscribe .{1,200}, dni nro\.: [0-9]{11} en caracter de administrador declara que los datos consignados en este",lines[17]),"declaration_footer")
    # Exact observed accepted original ticket. Presented-by identity is a
    # historic field; it need not equal current representative or signer.
    expected_ack={
        0:"presentacion de dj por internet",1:"acuse de recibo de dj",2:"organismo recaudador: sifere convenio",
        3:"multilateral",4:"formulario: 5866 v600 - cm presentacion",5:"y pago",7:"impuesto: 5825 - cm gcba",
        8:"concepto: 19 - obligacion",9:"mensual/anual",10:"subconcepto: 19 - obligacion",11:"mensual/anual",
        12:"periodo: "+period,13:"nro. verificador: "+hd[2],
        15:"fecha de presentacion: "+filed.strftime("%Y-%m-%d hora: %H:%M:%S"),
        16:"nro. de transaccion: "+reference,18:"usuario autenticado por: arca (clavefiscal)",
        20:"[f5866."+owner+".txt]",21:"verificador de integridad (algoritmo md5)",
        23:"conserve este acuse de recibo como comprobante de presentacion",24:"datos sujetos a verificacion",
    }
    ah=re.fullmatch(r"cuit: ([0-9]{2}-[0-9]{8}-[0-9])",ack[6])
    need(all(ack[i]==v for i,v in expected_ack.items()) and ah is not None and validate_cuit(ah[1])==owner
         and re.fullmatch(r"cantidad de registros: [0-9]{2}",ack[14])
         and re.fullmatch(r"codigo de control: [a-z0-9]{6}",ack[17])
         and re.fullmatch(r"presentada por el usuario: [0-9]{11}",ack[19])
         and re.fullmatch(r"\[[a-f0-9]{32}\]",ack[22]),"receipt_structure")
    return name[1],filed.date()


def _detail(raw,jur,owner,holder,period,filed):
    text=_pdf(raw)
    lines=_lines(text)
    need(len(lines)==36 and not _CM03_NEGATIVE.search(normalized(text)),"detail_inventory")
    rep=re.fullmatch(r"(.{1,200}) \(([0-9]{2}-[0-9]{8}-[0-9])\) representando a",lines[0])
    who=re.fullmatch(r"(.{1,200}) \(([0-9]{2}-[0-9]{8}-[0-9])\)",lines[1])
    need(rep is not None and who is not None and validate_cuit(who[2])==owner and who[1]==holder,"detail_owner")
    representative=(rep[1],validate_cuit(rep[2]))
    label=JURIS[jur][1]
    mm_yyyy=period[5:]+"/"+period[:4];when=filed.strftime("%d/%m/%Y")
    expected={
        2:"informacion presentacion cm03 (jurisdiccion "+jur+" - "+label+")",
        3:mm_yyyy+" datos coef. otras",
        4:"anticipo - 0 presentacion juris 0,0000 ddjjs y "+mm_yyyy+" - 0 | "+when+" | 5866 - pres entac ion y pagototal",
        5:"("+when+") pagos pais",6:"base imponible e impuesto a liquidar",
        7:"art cod tf ppal descripcion de la actividad base ajte a la base imp alicuota impuesto",
        8:"act imponible base neta",15:"total $0,00 $0,00 $0,00 $0,00",
        16:"liquidacion mensual",35:"im presion: pdf",
    }
    need(all(lines[i]==v for i,v in expected.items()),"detail_context_or_layout")
    # The exact observed PDF text has three wrapped activity rows. TF/Ppal
    # column marks are not extractable text; do not infer treatment/principal.
    activities={};rates=[]
    for i in (9,11,13):
        row=re.fullmatch(r"14 ([0-9]{6}) (.{1,200}) \$0,00 0,00 \$0,00 ((?:0|[1-9][0-9]{0,2}),[0-9]{2})% \$0,00",lines[i])
        need(row is not None and row[1] not in activities and int(row[1])>0,"detail_activity_or_amount")
        desc=row[2]+" "+lines[i+1]
        need(0<len(desc)<=240 and re.fullmatch(r"(?:fabricacion de |venta al por m ?(?:ayor|enor) de )[a-z ,.'()/+-]+",desc) and
             re.fullmatch(r"[a-z ,.'()/+-]{1,100}",lines[i+1]) and
             # Descriptions in this narrow observed layout are activity
             # descriptions only. Any fiscal status/observation language
             # is unknown and retained rather than ignored as business text.
             not re.search(r"\b(?:rechaz\w*|denegad\w*|borrador|anulad\w*|pendiente|"
                           r"presentacion|presentad[oa]|estado|ddjj|declaracion jurada|observacion|"
                           r"aceptad[oa]|admitid[oa]|aprobada|aprobad[oa]|invalid[oa]|error\w*)\b",desc),"detail_activity_text")
        rate=Decimal(row[3].replace(",","."))
        need(ZERO<=rate<=100,"detail_rate")
        activities[row[1]]=desc
        rates.append(rate)
    need(len(activities)==3 and all(lines[17+i]==label+" 0,00" for i,label in enumerate(LIQUIDATION)),
         "detail_liquidation_or_unknown_amount")
    return activities,representative,{"activity_count":len(activities),"declared_rate_counts":{
        str(rate):count for rate,count in sorted(Counter(rates).items())},"declared_art14":True,
        "declared_coefficient":"0.0000","all_reported_monetary_fields_zero":True}


def _sircar_no_rows(raw,kind,owner,holder,period,representative):
    """Only the observed SIRCAR Santa Fe no-row screen, not coverage zero.

    The agent filter entry value is not rendered as text in these prints.
    External operator provenance is still required for selection context.
    No-padron/inclusion screens from other systems are not this schema.
    """
    lines=_lines(_pdf(raw));k=kind
    need(len(lines)==(13 if k=="retenciones" else 14),"sircar_inventory")
    rep=re.fullmatch(r"(.{1,200}) \(([0-9]{2}-[0-9]{8}-[0-9])\) representando a",lines[0])
    who=re.fullmatch(r"(.{1,200}) \(([0-9]{2}-[0-9]{8}-[0-9])\)",lines[1])
    need(rep is not None and who is not None and (rep[1],validate_cuit(rep[2]))==representative
         and validate_cuit(who[2])==owner and who[1]==holder,"sircar_owner")
    month=period[5:]+" / "+period[:4]
    expected=[k+" sufridas por los contribuyentes por parte de los agentes en sircar",
              "ingrese parametros de busqueda","jurisdiccion 921 - santa fe cuit agente",
              "desde "+month+" hasta "+month,"buscar",k+" del contribuyente"]
    if k=="retenciones":
        expected += ["agente mes/ano ddjj rect nro tipo regimen monto alicuota monto fecha tipo fecha nro",
                     "comprob comprob sujeto retenido retencion op constancia const"]
    else:
        expected += ["nro tipo letra monto monto fecha tipo nro",
                     "agente mes/ano ddjj rect comprob comprob comprob regimen sujeto alicuota percibido percepcion op const",
                     "orig"]
    expected += ["n o se encontro nada que m ostrar.","total $0,00","im presion: excel | pdf"]
    need(lines[2:]==expected,"sircar_scope_or_result")
    return dict(no_rows_in_print=True,reported_query_total_zero=True,agent_filter_value_in_text=False,
                all_agents_independently_verified=False,source_type="operator_browser_print_not_native_issuer_document")


def review_historical_art14(files,pins,*,owner,period,expected_reference,observed_on,today=None):
    """Four exact private pinned PDFs, no source-authenticity/availability claim."""
    from datetime import datetime
    base=dict(mode="CM03_ART14_HISTORICAL_DOCUMENTARY_ONLY",disposition="HOLD",calculation="HOLD",
              presentacion_allowed=False,import_allowed=False,vep_allowed=False,draft_allowed=False,payment_allowed=False,
              external_actions=0,current_eligibility_verified=False,authority_verified=False,independent_deductions_verified=False,
              current_balance_verified=False,detail_transaction_linked=False)
    try:
        if today is None:today=datetime.now(TZ).date()
        need(type(today) is date and type(observed_on) is date and observed_on<=today and
             type(period) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",period) and period<observed_on.strftime("%Y-%m")
             and type(owner) is str and re.fullmatch(r"[0-9]{11}",owner) and validate_cuit(owner)==owner
             and type(expected_reference) is str and re.fullmatch(r"[0-9]{9,12}",expected_reference),"scope")
        need(type(files) is dict and type(pins) is dict and set(files)==set(pins) and set(files) in (set(ROLES),set(ROLES)|set(SIRCAR_ROLES))
             and len(set(pins.values()))==len(files) and all(type(pins[k]) is str and re.fullmatch(r"[a-f0-9]{64}",pins[k])
             and type(files[k]) is bytes and 0<len(files[k])<=LIMIT and sha256(files[k]).hexdigest()==pins[k] for k in files),"pins")
        holder,filed=_original_pair(_pdf(files["ddjj"]),_pdf(files["acuse"]),owner,period,expected_reference,observed_on)
        j1,r1,a=_detail(files["jur901"],"901",owner,holder,period,filed)
        j2,r2,b=_detail(files["jur921"],"921",owner,holder,period,filed)
        need(j1==j2 and r1==r2,"context_activity_inventory")
        result=dict(base,disposition="historical_art14_detail_contextual_match",original_pair_match=True,
                    jurisdiction_details_contextual_match=True,original_zero_summary_matches_detail=True,
                    jurisdiction_count=2,reported_jurisdictions={"901":a,"921":b},
                    source_type="operator_browser_print_not_native_issuer_document",
                    declared_national_totals_in_detail_print=False,tf_principal_text_available=False,
                    holds=["detail_transaction_not_embedded","external_capture_context_only","current_regime_rate_not_verified",
                           "independent_deductions_not_verified","current_jurisdiction_debt_not_verified",
                           "national_totals_not_in_print","activity_treatment_principal_not_in_text"])
        if set(SIRCAR_ROLES)<=set(files):
            try:
                result["scoped_sircar_source_query"]={"jurisdiction":"921","retenciones":_sircar_no_rows(files[SIRCAR_ROLES[0]],"retenciones",owner,holder,period,r1),
                    "percepciones":_sircar_no_rows(files[SIRCAR_ROLES[1]],"percepciones",owner,holder,period,r1),
                    "other_jurisdictions_or_sources_covered":False,"deductions_zero_proven":False}
            except Exception:
                result["scoped_sircar_source_query"]={"state":"HOLD","deductions_zero_proven":False}
                result["holds"].append("sircar_query_scope_or_layout_unverified")
        return result
    except Hold as exc:return dict(base,reason=str(exc))
    except Exception:return dict(base,reason="pair_or_layout_unverified")
