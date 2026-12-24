"""Offline review of one filed IVA payable and the *existing* VEP.

No connector, credential, mail, write, balance calculation or VEP issuance.
The operator observation binds the archived SCT and VEP evidence; it cannot
establish portal authenticity, a current payment state or authority to mail.
Only explicit, supported PDF labels are accepted: unknown layouts hold.
"""
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import stat

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_local_check import compare, field, normalized
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_supervised_intake import Case, _read_pdf
from am_hub_fiscal_supervised_observation import _amount
from am_hub_payment_notice import amount


def _digest(value):
    return sha256(value).hexdigest()


def _private_json(directory, name):
    fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077 or not 0 < info.st_size <= 8192):
            raise ValueError("Observación no admitida en carpeta privada.")
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise ValueError("Observación fuera de alcance.")
    return read_unique_json(raw)


def _strict_date(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Fecha no verificable.")
    return parsed


def _pdf_vep(text):
    value = normalized(text)
    if not re.search(r"(?m)^[ \t]*(?:volante electronico de pago|vep)[ \t]*$", value):
        raise ValueError("Falta identificación expresa de VEP.")
    labels = (
        r"impuesto", r"cuit(?: del contribuyente)?", r"periodo(?: fiscal)?",
        r"(?:importe total|total a pagar|importe a pagar)",
        r"(?:nro\.?\s*(?:de\s+)?vep|vep\s+nro\.?)", r"fecha de expiracion",
    )
    # A malformed duplicate cannot be ignored just because the value does
    # not match a strict money/date pattern. Count explicit labels first.
    if any(len(re.findall(r"(?m)^[ \t]*" + label + r"[ \t]*:", value)) != 1 for label in labels):
        raise ValueError("Campos explícitos ausentes o duplicados en el VEP.")
    # Require each field once, on an explicitly labelled complete line. The
    # manual notice parser is intentionally too tolerant for this gate.
    tax = field(r"^[ \t]*impuesto[ \t]*:[ \t]*([^\n]+)$", value)
    if not re.fullmatch(r"(?:0?30[ \t]*[-:][ \t]*)?(?:iva|impuesto al valor agregado)", tax.strip()):
        raise ValueError("Formato de volante no reconocido como IVA.")
    cuit = field(r"^[ \t]*cuit(?: del contribuyente)?[ \t]*:[ \t]*(\d{2}-?\d{8}-?\d)[ \t]*$", value)
    period = field(r"^[ \t]*periodo(?: fiscal)?[ \t]*:[ \t]*(\d{4}[-/](?:0[1-9]|1[0-2])|(?:0[1-9]|1[0-2])[-/]\d{4})[ \t]*$", value).replace("/", "-")
    cash = field(r"^[ \t]*(?:importe total|total a pagar|importe a pagar)[ \t]*:[ \t]*\$?[ \t]*([0-9.]+,\d{2})[ \t]*$", value)
    # Require distinct, explicit reference and expiry. Never interpret a
    # DDJJ transaction as a VEP reference or generic due date as VEP expiry.
    ref = field(r"^[ \t]*(?:nro\.?\s*(?:de\s+)?vep|vep\s+nro\.?)[ \t]*:[ \t]*([0-9]{7,24})[ \t]*$", value)
    expires = field(r"^[ \t]*fecha de expiracion[ \t]*:[ \t]*(\d{2}/\d{2}/\d{4})[ \t]*$",value)
    if len(period.split("-")[0]) == 2:
        period = "-".join(reversed(period.split("-")))
    return validate_cuit(cuit), period, ref, amount(cash), datetime.strptime(expires, "%d/%m/%Y").date()


def review_bundle(case, directory, *, as_of):
    """Read an explicitly selected case; return private exact bytes only after matching.

    DDJJ transaction and VEP reference are different numbers. The SCT
    observation is an operator-reviewed claim bound to actual archived bytes;
    no unsupported SCT layout or payment/no-payment inference is attempted.
    """
    directory = Path(directory)
    if (not isinstance(case, Case) or case.route != ("IVA", "NACIONAL") or
            case.sequence not in {"original"} or type(as_of) is not date
            or not re.fullmatch(r"[0-9a-f]{64}", case.agenda_revision)
            or not directory.is_absolute() or directory.resolve() != directory
            or not directory.is_dir() or directory.stat().st_uid != os.getuid()
            or directory.stat().st_mode & 0o077):
        raise ValueError("Alcance IVA no admitido.")
    result = dict(presentation="not_verified", current_balance="not_verified", vep="not_verified",
                  payment="not_verified", mailbox="not_verified", draft="not_authorized",
                  new_vep_allowed=False, new_ddjj_allowed=False, new_draft_allowed=False,
                  write_attempted=False)
    def hold(reason):
        return dict(result, state=reason), None

    ddjj, ddjj_raw = _read_pdf(directory, "ddjj.pdf", layout=True)
    ack, ack_raw = _read_pdf(directory, "acuse.pdf", layout=True)
    docs = {"ddjj": _digest(ddjj_raw), "acuse": _digest(ack_raw)}
    if len(set(docs.values())) != 2:
        raise ValueError("DDJJ y acuse deben ser distintos.")
    report = compare(ddjj, ack, expected_cuit=case.cuit, expected_period=case.period,
                     expected_transaction=case.reference, expected_sequence=case.sequence)
    if report["presentacion"] != "Acreditada" or not report["controles"]["saldos_en_ddjj"]:
        return hold("review_filing")
    result["presentation"] = "document_match"
    if report.get("resultado_ddjj") != "Saldo a pagar informado":
        return hold("not_payable")
    # Do not expose the amount in the general report. A supported expanded
    # F2051 expressly identifies a unique final payable row, already reconciled.
    payable = amount(field(r"(?m)^[ \t]*saldo de impuesto a favor de arca[ \t]*\$\s*([0-9.]+,\d{2})[ \t]*$", normalized(ddjj)))

    try:
        observed = _private_json(directory, "iva-pago.json")
    except FileNotFoundError:
        return hold("recover_current_sct_and_existing_vep")
    required = {"source", "tax", "cuit", "period", "transaction", "sequence", "agenda_revision",
                "legal_due", "observed_on", "balance", "payment_status", "ddjj_sha256",
                "acuse_sha256", "sct_sha256", "vep"}
    if (not isinstance(observed, dict) or set(observed) != required
            or (observed["source"], observed["tax"], validate_cuit(observed["cuit"]), observed["period"],
                observed["transaction"], observed["sequence"], observed["agenda_revision"], observed["legal_due"])
            != ("SCT", "IVA", case.cuit, case.period, case.reference, case.sequence,
                case.agenda_revision, case.legal_due.isoformat())
            or (observed["ddjj_sha256"], observed["acuse_sha256"]) != (docs["ddjj"], docs["acuse"])):
        raise ValueError("Observación no coincide con la DDJJ exacta.")
    if _strict_date(observed["observed_on"]) != as_of:
        return hold("review_sct_cutoff")
    _, sct = _read_pdf(directory, "sct.pdf", layout=True)
    docs["sct"] = _digest(sct)
    if docs["sct"] != observed["sct_sha256"] or len(set(docs.values())) != 3:
        raise ValueError("La evidencia SCT no coincide o reutiliza otro documento.")
    current = _amount(observed["balance"])
    result["current_balance"] = "operator_observed"
    if observed["payment_status"] not in {"no_imputation_observed", "imputed", "bank_pending", "unknown"}:
        raise ValueError("Estado de pago no reconocido.")
    result["payment"] = observed["payment_status"]
    if current != payable or result["payment"] != "no_imputation_observed":
        return hold("review_balance_or_payment")
    if as_of > case.legal_due:
        return hold("review_legal_deadline")
    entry = observed["vep"]
    if entry is None:
        return hold("recover_existing_vep_no_reissue")
    if (not isinstance(entry, dict) or set(entry) != {"reference", "status", "expires_on", "sha256"}
            or not isinstance(entry["reference"], str) or not re.fullmatch(r"[0-9]{7,24}", entry["reference"])
            or entry["reference"] == case.reference or entry["status"] not in {"issued", "expired", "new"}):
        raise ValueError("Referencia del VEP no verificable e independiente de la DDJJ.")
    if entry["status"] == "new" and entry["expires_on"] is None:
        return hold("review_existing_vep_status_or_expiry")
    expiry = _strict_date(entry["expires_on"])
    if entry["status"] != "issued" or expiry <= as_of:
        return hold("review_existing_vep_status_or_expiry")
    vep, raw = _read_pdf(directory, "vep.pdf", layout=True)
    docs["vep"] = _digest(raw)
    if docs["vep"] != entry["sha256"] or len(set(docs.values())) != 4:
        raise ValueError("El PDF VEP no corresponde al respaldo revisado.")
    if _pdf_vep(vep) != (case.cuit, case.period, entry["reference"], current, expiry):
        raise ValueError("Importe, identidad, período, número o expiración del VEP no coincide.")
    result["vep"] = "existing_pdf_matched"
    # Sealing enables offline repeat comparison only; it does not authorize
    # any writer or replace checking both Drafts and Sent under consent.
    binding = _digest(json.dumps([case.card, case.agenda_revision, observed, docs, as_of.isoformat()],
                                 sort_keys=True,separators=(",",":")).encode())
    return (dict(result, state="review_mailbox_before_separate_draft_approval", revision=binding),
            dict(balance=payable, vep_ref=entry["reference"], vep_expires=expiry,
                 attachments={"ddjj":ddjj_raw, "acuse":ack_raw, "vep":raw}, source_sha256=docs["sct"]))


def review(case, directory, *, as_of):
    """Preserve the redacted original CLI report; never expose private artifacts."""
    return review_bundle(case, directory, as_of=as_of)[0]
