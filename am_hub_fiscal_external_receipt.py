"""Correlate an operator-read external payment receipt without asserting tax imputation."""
from datetime import date
from hashlib import sha256
import hmac
import re

from am_hub_fiscal_supervised_observation import _amount


def review_external_receipt(case, *, expected_amount, receipt, file_bytes):
    """The receipt fields are transcribed from the artifact; no OCR/provider/API claim."""
    fields = {"provider","period","vep","amount","paid_on","sha256"}
    if (case.route not in {("MONOTRIBUTO","NACIONAL"),("AUTONOMOS","NACIONAL")}
            or not isinstance(receipt,dict) or set(receipt)!=fields
            or receipt["provider"]!="mercado_pago"
            or (receipt["period"],receipt["vep"])!=(case.period,case.reference)
            or not isinstance(receipt["sha256"],str) or not re.fullmatch("[a-f0-9]{64}", receipt["sha256"])):
        raise ValueError("Comprobante externo fuera de alcance.")
    expected = _amount(expected_amount)
    if expected <= 0 or _amount(receipt["amount"]) != expected:
        raise ValueError("Importe del comprobante no coincide con el VEP existente.")
    if date.fromisoformat(receipt["paid_on"]).isoformat()!=receipt["paid_on"]:
        raise ValueError("Fecha del comprobante no admitida.")
    if (not isinstance(file_bytes,bytes) or not 1 < len(file_bytes) <= 10_000_000
            or not file_bytes.startswith(b"\x89PNG\r\n\x1a\n")
            or not hmac.compare_digest(sha256(file_bytes).hexdigest(),receipt["sha256"])):
        raise ValueError("La huella del comprobante no coincide.")
    return {"state":"external_payment_receipt_matched", "vep":"existing_no_reissue",
            "payment":"external_receipt_matched", "fiscal_imputation":"not_verified",
            "draft":"not_authorized", "next_step":"check_ccma_imputation_without_reissuing"}
