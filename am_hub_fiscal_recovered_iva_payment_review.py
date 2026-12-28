"""New offline IVA archived-payment diagnostic using recovered exact readers.

This is an independently rebuilt, narrower candidate, not recovery of the
lost full postfiling orchestrator. No portal, runtime writer, notice or DB.
"""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import re

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_iva_local_check import compare,field,normalized
from am_hub_fiscal_iva_sct_movement import _accepted_original_receipt,_pdf,_line
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_payment_document import MONEY,parse_native_paid_receipt,parse_native_vep


def _held(**extra):
    return dict(mode="RECOVERED_IVA_ARCHIVED_PAYMENT_REVIEW_ONLY",disposition="HOLD",
                filing_document_matched=False,payment_document_matched=False,issuer_acceptance_verified=False,
                effective_filing_verified=False,current_balance_verified=False,payment_verified=False,
                fiscal_imputation_verified=False,new_ddjj_allowed=False,new_vep_allowed=False,
                payment_allowed=False,new_draft_allowed=False,sends_allowed=False,card_closure_allowed=False,
                external_actions=0,**extra)


def _need(value):
    if not value:raise ValueError("archived_iva_documentary_unverified")


def _observed_original_pair(ddjj,ack,owner,period,reference):
    """Two exact observed original-pair layouts; no permissive fallback.

    Older browser print lacks chrome indicating presented, but its exact
    20-row original form and separately paired 23-row accepted V101 receipt
    retain date, transaction, CUIT, form and declared MD5. The extra operator
    field is layout only, not a claim of current authority or owner identity.
    """
    lines=[_line(v) for v in ack.splitlines() if v.strip()]
    if len(lines)==22:
        filed,digest=_accepted_original_receipt(ack,owner,period,reference)
        field(r"^[ \t]*original[ \t]*-[ \t]*presentada[ \t]*$",normalized(ddjj))
        return filed,"explicit_presented_original"
    _need(len(lines)==23)
    # Exact older V101 receipt: observed five-digit verifier and an additional
    # 11-digit presenter's identifier. Neither is padded, substituted, used
    # as authority, nor retained. All the other accepted receipt controls
    # are independently repeated, with each actual label and full inventory.
    expected_ack={
        0:"presentacion de dj por internet",1:"acuse de recibo de dj",2:"organismo recaudador: arca",
        3:"formulario: 2051 v101 - iva simple",5:"impuesto: 30 - iva",
        6:"concepto: 19 - obligacion",7:"mensual/anual",8:"subconcepto: 19 - obligacion",9:"mensual/anual",
        10:"periodo: "+period,14:"nro. de transaccion: "+reference,
        16:"usuario autenticado por: arca (clavefiscal)",19:"verificador de integridad (algoritmo md5)",
        21:"conserve este acuse de recibo como comprobante de presentacion",22:"datos sujetos a verificacion"}
    _need(all(lines[i]==v for i,v in expected_ack.items()))
    cuit=re.fullmatch(r"cuit: ([0-9]{2}-[0-9]{8}-[0-9])",lines[4])
    _need(cuit is not None and validate_cuit(cuit[1])==owner
          and re.fullmatch(r"nro\. verificador: [0-9]{5}",lines[11]) is not None
          and re.fullmatch(r"cantidad de registros: [0-9]{2}",lines[12]) is not None
          and re.fullmatch(r"codigo de control: [a-z0-9]{6}",lines[15]) is not None
          and re.fullmatch(r"presentada por el usuario: [0-9]{11}",lines[17]) is not None)
    token=re.fullmatch(r"\[[0-9]{6}f2051\.([0-9a-f]{32})\.b[0-9]{2}\]",lines[18])
    checksum=re.fullmatch(r"\[([0-9a-f]{32})\]",lines[20])
    timestamp=re.fullmatch(r"fecha de presentacion: ([0-9]{4}-[0-9]{2}-[0-9]{2}) hora: ([0-9]{2}:[0-9]{2}:[0-9]{2})",lines[13])
    _need(token is not None and checksum is not None and token[1]==checksum[1] and timestamp is not None)
    filed=datetime.fromisoformat(timestamp[1]+"T"+timestamp[2]);digest=checksum[1]
    detail=[_line(v) for v in ddjj.splitlines() if v.strip()]
    _need(len(detail)==20)
    expected={
        0:"cuit denominacion",2:"periodo secuencia",3:"impuesto al valor agregado "+period.replace("-","")+" original",
        4:"fecha de presentacion nro. de transaccion",5:filed.strftime("%d/%m/%Y")+" "+reference,
        6:"codigo de identificacion de presentacion (md5)",7:"f.2051 v.100 "+digest,
        8:"determinacion del impuesto",13:"determinacion de la posicion mensual",
        18:"declaro que los datos consignados en este formulario son correctos, completos y que he confeccionado la presente utilizando la aplicacion aprobada por arca, sin omitir ni falsear dato alguno que deba contener, siendo fiel expresion",
        19:"de la verdad conforme lo dispuesto por el articulo 28 del decreto 1397/79, texto sustituido por el articulo 1 de su similar n° 658/02"}
    _need(all(detail[i]==v for i,v in expected.items()))
    holder=re.fullmatch(r"([0-9]{2}-[0-9]{8}-[0-9]) (.{1,200})",detail[1])
    _need(holder is not None and validate_cuit(holder[1])==owner)
    labels={9:"total del debito fiscal del periodo",10:"total del credito fiscal del periodo",
        11:"saldo tecnico a favor del contribuyente del periodo anterior",12:"saldo tecnico a favor de arca",
        14:"saldo tecnico a favor de arca",15:"saldo a favor de libre disponibilidad del periodo anterior neto de usos",
        16:"total de retenciones, percepciones y pagos a cuenta neto de restituciones",17:"saldo de impuesto a favor de arca"}
    _need(all(re.fullmatch(re.escape(label)+r" \$ "+MONEY,detail[i]) is not None for i,label in labels.items()))
    return filed,"older_v100_complete_original_print"


def review_archived_iva_payment(files,pins,*,owner,period,reference,observed_on,today=None):
    """Exact pinned F2051/acuse plus optional paid receipt and archived VEP.

    Bytes must have been obtained separately under an authorized scope.
    Correlation is not effective filing, current payment, or debt evidence.
    An old VEP for a different amount/number is never treated as paid.
    """
    stage="scope"
    try:
        today=datetime.now(TZ).date() if today is None else today
        owner=validate_cuit(owner)
        _need(type(today) is date and type(observed_on) is date and observed_on<=today
              and type(period) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",period)
              and period<observed_on.strftime("%Y-%m")
              and type(reference) is str and re.fullmatch(r"[0-9]{8,16}",reference))
        _need(type(files) is dict and {"ddjj","acuse"}<=set(files)<={"ddjj","acuse","payment","vep"}
              and type(pins) is dict and set(pins)==set(files) and len(set(pins.values()))==len(pins)
              and all(type(files[k]) is bytes and 0<len(files[k])<=10_000_000 and
                      type(pins[k]) is str and re.fullmatch(r"[a-f0-9]{64}",pins[k]) and sha256(files[k]).hexdigest()==pins[k]
                      for k in files))
        stage="filing_pair"
        ddjj,ack=_pdf(files["ddjj"],8),_pdf(files["acuse"],1)
        filed,pair_layout=_observed_original_pair(ddjj,ack,owner,period,reference)
        _need(period<filed.strftime("%Y-%m") and filed.date()<=observed_on)
        result=compare(ddjj,ack,expected_cuit=owner,expected_period=period,expected_transaction=reference,expected_sequence="original")
        txt=normalized(ddjj)
        _need(result["presentacion"]=="Acreditada" and result["controles"].get("huella_declarada_coincide") is True
              and result["controles"]["saldos_en_ddjj"] and not re.search(r"\bf\.?\s*2083\b|libro iva digital",txt)
              and not re.search(r"(?m)^[ \t]*(?:estado|resultado)[ \t]*:[ \t]*(?:pendiente|rechaz\w*|no presentada|borrador|anulad\w*)",txt))
        kind=result["resultado_ddjj"]
        _need(kind in {"Saldo a pagar informado","Saldo a favor informado","Sin saldo final informado"})
        label="saldo de impuesto a favor de arca"
        payable_row=bool(re.search(r"(?m)^[ \t]*"+label+r"\b",txt))
        if not payable_row:label="saldo de libre disponibilidad a favor del contribuyente del periodo"
        amount=Decimal(field(r"^[ \t]*"+label+r"[ \t]*\$[ \t]*("+MONEY+r")[ \t]*$",txt).replace(".","").replace(",","."))
        payable=amount if payable_row else Decimal("0.00")
        _need((kind=="Saldo a pagar informado")==bool(payable>0) and (kind=="Sin saldo final informado")==(amount==0))
        report=dict(_held(),filing_document_matched=True,pair_layout=pair_layout,declared_position="positive_payable" if payable else
                    "zero_final_payable" if amount==0 else "reported_credit")
        stage="archived_vep"
        original=None;conflict=False
        if "vep" in files:
            original=parse_native_vep(_pdf(files["vep"],1),("IVA","NACIONAL"),observed_on=observed_on)
            _need((original.cuit,original.period)==(owner,period) and original.ref.lstrip("0")!=reference.lstrip("0"))
            conflict=not (payable>0 and original.amount==payable and original.generated_at>=filed)
        report.update(existing_vep_do_not_reissue=original is not None,
                      old_vep_declared_amount_or_timing_conflict=conflict,
                      printed_expiry_elapsed=original is not None and original.expires<observed_on)
        stage="native_payment"
        if "payment" not in files:
            return dict(report,disposition="archived_documentary_review_only" if not conflict else "HOLD",
                        payment_state="independent_payment_missing" if payable else "declared_nonpayable_current_balance_unverified")
        receipt=parse_native_paid_receipt(_pdf(files["payment"],1),("IVA","NACIONAL"),observed_on=observed_on)
        _need((receipt.cuit,receipt.period,receipt.filing_ref,receipt.amount)==(owner,period,reference,payable)
              and payable>0 and receipt.paid_at>=filed)
        same=original is not None and original.ref==receipt.vep_ref
        if original is not None:
            _need(original.ref.lstrip("0")!=receipt.payment_ref.lstrip("0"))
            if same:
                _need(not conflict and (original.tax_code,original.concept,original.subconcept)==
                      (receipt.tax_code,receipt.concept,receipt.subconcept)
                      and original.generated_at<=receipt.paid_at and receipt.paid_at.date()<=original.expires)
            else:_need(original.ref.lstrip("0")!=receipt.vep_ref.lstrip("0"))
        return dict(report,disposition="archived_documentary_review_only",payment_document_matched=True,
                    existing_vep_do_not_reissue=True,receipt_exact_printed_vep_matched=same,
                    receipt_has_other_archived_vep=bool(original is not None and not same),
                    payment_state="native_receipt_document_matched_current_imputation_unverified")
    except Exception:return _held(stage=stage,reason="source_or_scope_unverified")
