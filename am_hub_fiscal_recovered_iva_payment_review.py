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
from am_hub_fiscal_iva_sct_movement import _accepted_original_receipt,_pdf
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
        filed,_=_accepted_original_receipt(ack,owner,period,reference)
        _need(period<filed.strftime("%Y-%m") and filed.date()<=observed_on)
        result=compare(ddjj,ack,expected_cuit=owner,expected_period=period,expected_transaction=reference,expected_sequence="original")
        txt=normalized(ddjj);field(r"^[ \t]*original[ \t]*-[ \t]*presentada[ \t]*$",txt)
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
        report=dict(_held(),filing_document_matched=True,declared_position="positive_payable" if payable else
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
