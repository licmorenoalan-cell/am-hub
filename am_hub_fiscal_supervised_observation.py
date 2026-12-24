"""Correlate supervised observations, not screenshots, payments or portal API responses."""
from datetime import date
from decimal import Decimal
import re

from am_hub_fiscal_iva_local_check import field, normalized
from am_hub_fiscal_onboarding import validate_cuit


def agip_receipt(case, receipt):
    """Narrow historical F.5220 pattern from the official e-SICOL guide."""
    text = normalized(receipt)
    if (not re.search(r"(?m)^\s*acuse de presentacion\b", text)
            or not re.search(r"(?m)^\s*formulario:\s*5220\s+v\d+\s*[-–]\s*iibb",text)
            or not re.search(r"(?m)^\s*impuesto:\s*5100\s+iibb",text)
            or re.search(r"\b(rechaz\w*|borrador|en proceso)\b",text)):
        raise ValueError("Acuse AGIP no reconocido.")
    cuit = field(r"(?m)^\s*cuit\s*:\s*(\d{2}-\d{8}-\d|\d{11})[ \t]*$",text)
    month, year = field(r"(?m)^\s*periodo\s*:\s*(0[1-9]|1[0-2])/(\d{4})[ \t]*$",text)
    reference = field(r"(?m)^\s*nro\.?\s+de transaccion\s*:\s*(\d{7,24})[ \t]*$",text)
    if (validate_cuit(cuit),f"{year}-{month}",reference) != (case.cuit,case.period,case.reference):
        raise ValueError("Acuse AGIP fuera del alcance.")
    # The published example has no explicit sequence. Do not promote an
    # otherwise-matching document into verified filing for a rectificativa/original.
    return "matched_receipt_sequence_pending"


def _amount(value):
    if not isinstance(value,str) or not re.fullmatch(r"(?:0|[1-9]\d{0,13})\.\d{2}",value):
        raise ValueError("Importe no verificable.")
    return Decimal(value)


def reconcile_observation(case, observation):
    """Input is an operator transcript with evidence hashes, not a trusted API.

    Do not infer a payment from an issued VEP, zero, credit or compensation.
    """
    sources = {("AUTONOMOS","NACIONAL"):"CCMA",("MONOTRIBUTO","NACIONAL"):"CCMA",
               ("GANANCIAS","NACIONAL"):"SCT"}
    required = {"source","tax","period","cuit","reference","legal_due","observed_on","source_sha256",
                "balance","balance_kind","vep","payment","installment"}
    if (not isinstance(observation,dict) or set(observation) != required or case.route not in sources
            or (observation["source"],observation["tax"],observation["period"],observation["reference"])
            != (sources[case.route],case.route[0],case.period,case.reference)
            or validate_cuit(observation["cuit"]) != case.cuit
            or observation["legal_due"] != case.legal_due.isoformat()):
        raise ValueError("Observación fuera del alcance.")
    if case.route[0] == "GANANCIAS":
        if not isinstance(observation["installment"],str) or not re.fullmatch("[1-9][0-9]?",observation["installment"]):
            raise ValueError("Falta número de anticipo observado.")
    elif observation["installment"] is not None:
        raise ValueError("La cuota mensual no admite número de anticipo.")
    observed_at = date.fromisoformat(observation["observed_on"])
    if observed_at.isoformat() != observation["observed_on"]:
        raise ValueError("Fecha observada inválida.")
    def evidence(value):
        if not isinstance(value,str) or not re.fullmatch(r"[0-9a-f]{64}",value):
            raise ValueError("Falta huella de la evidencia.")
        return value
    hashes = [evidence(observation["source_sha256"])]
    balance = _amount(observation["balance"])
    kind = observation["balance_kind"]
    if kind not in {"debt","zero","credit"} or (balance == 0) != (kind == "zero"):
        raise ValueError("Saldo y estado contradictorios.")
    voucher = "not_verified"
    if (entry := observation["vep"]) is not None:
        vep_fields = {"reference","status","expires_on","sha256"}
        scoped_qr = (case.route[0] in {"MONOTRIBUTO","AUTONOMOS"} and isinstance(entry,dict)
                     and set(entry) == vep_fields | {"qr_sha256"} and entry["status"] == "issued")
        if (not isinstance(entry,dict) or (set(entry) != vep_fields and not scoped_qr)
                or entry["reference"] != case.reference or entry["status"] not in {"new","issued","expired"}):
            raise ValueError("El volante no corresponde al expediente.")
        hashes.append(evidence(entry["sha256"]))
        if scoped_qr:
            digest = evidence(entry["qr_sha256"])
            if digest in hashes:
                raise ValueError("VEP, QR y constancia deben ser respaldos distintos.")
            hashes.append(digest)
        if entry["status"] != "new":
            expires = date.fromisoformat(entry["expires_on"])
            if (entry["status"] == "expired") != (expires < observed_at):
                raise ValueError("El estado del VEP no coincide con su vigencia.")
        elif entry["expires_on"] is not None:
            raise ValueError("VEP en tránsito con expiración contradictoria.")
        voucher = entry["status"]
    payment = "not_verified"
    if (entry := observation["payment"]) is not None:
        if (not isinstance(entry,dict) or set(entry) != {"reference","status","amount","sha256","cuit","tax","period","installment"}
                or (validate_cuit(entry["cuit"]),entry["tax"],entry["period"],entry["installment"])
                != (case.cuit,case.route[0],case.period,observation["installment"])
                or entry["status"] not in {"imputed","bank_pending"}
                or not isinstance(entry["reference"],str) or not re.fullmatch(r"[A-Za-z0-9-]{3,32}",entry["reference"])
                or _amount(entry["amount"]) <= 0):
            raise ValueError("Falta movimiento de pago distinguible.")
        digest = evidence(entry["sha256"])
        if digest in hashes or entry["reference"] == case.reference:
            raise ValueError("La constancia de emisión no acredita pago.")
        hashes.append(digest)
        payment = "operator_observed_imputation" if entry["status"] == "imputed" else "bank_pending"
    return {"state":"review_observation", "presentation":"not_applicable", "balance":kind,
            "payment":payment, "vep":voucher, "draft":"not_authorized", "document_sha256":hashes}
