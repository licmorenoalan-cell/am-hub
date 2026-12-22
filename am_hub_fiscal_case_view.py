"""Local fiscal dossier projection. No connector, side effects or permissions."""
from dataclasses import dataclass
from datetime import date
import re

from am_hub_fiscal_supervised_intake import Case


@dataclass(frozen=True)
class Evidence:
    case: Case
    kind: str
    result: dict


def checked_notice(case, review):
    """Operator transcription of an already-sent notice; not a mailbox lookup."""
    if (not isinstance(review,dict) or set(review)!={"period","reference","agenda_revision","folder","sha256"}
            or (review["period"],review["reference"],review["agenda_revision"],review["folder"])
            != (case.period,case.reference,case.agenda_revision,"Sent")
            or not isinstance(review["sha256"],str) or not re.fullmatch("[0-9a-f]{64}",review["sha256"])):
        raise ValueError("El aviso enviado no corresponde al expediente revisado.")
    return {"state":"sent_verified"}


def dossier(case, evidence, *, as_of):
    if type(as_of) is not date or not case.agenda_revision:
        raise ValueError("Expediente sin fecha de corte o agenda revisada.")
    by_kind = {}
    for item in evidence:
        if (item.case != case or item.kind in by_kind
                or item.kind not in {"receipt","portal","external_payment","notice"}):
            raise ValueError("Evidencia duplicada, fuera de alcance o no reconocida.")
        by_kind[item.kind] = item.result
    receipt = by_kind.get("receipt",{})
    portal = by_kind.get("portal",{})
    external = by_kind.get("external_payment",{}).get("state") == "external_payment_receipt_matched"
    sent = by_kind.get("notice",{}).get("state") == "sent_verified"
    imputation = portal.get("payment") == "operator_observed_imputation"
    if external:
        step = ("Revisar la imputación observada en CCMA; no duplicar el VEP ni el aviso." if imputation
                else "Verificar imputación en CCMA; no generar otro VEP ni otro aviso.")
    elif sent:
        step = "Reconciliar el aviso ya enviado y la imputación; no duplicar."
    elif portal.get("vep") in {"new","issued","expired"}:
        step = "Conciliar el VEP existente y su estado; no emitir desde este expediente."
    elif receipt.get("presentation") == "document_match":
        step = "Revisar saldo y evidencia de pago; no volver a presentar."
    else:
        step = "Recuperar el acuse o la observación del portal del mismo período."
    return {"card":case.card, "period":case.period, "tax":case.route[0], "jurisdiction":case.route[1],
            "legal_due":case.legal_due.isoformat(), "overdue":case.legal_due<as_of,
            "may_review_historical_evidence":True, "filing":receipt.get("presentation","not_verified"),
            "vep":portal.get("vep","existing_matched" if external else "not_verified"),
            "external_payment":"matched" if external else "not_verified",
            "fiscal_imputation":"operator_observed" if imputation else "not_verified",
            "notice":"sent_verified" if sent else "not_verified",
            "next_step":step, "new_vep_allowed":False, "new_draft_allowed":False,
            "duplicate_block":"external_payment_or_sent_notice" if external or sent else "review_only"}


def preview(has_receipt, has_vep, has_external, has_imputation, has_notice):
    case = Case("DEMO-TARJETA-01","00000000019","2026-11",("MONOTRIBUTO","NACIONAL"),
                date(2026,11,20),"123456789","cuota","a"*64)
    evidence = []
    if has_receipt:
        # This demo is a monthly quota, not a DDJJ. Keep fiscal filing distinct.
        evidence.append(Evidence(case,"receipt",{"presentation":"not_applicable"}))
    if has_vep or has_imputation:
        record = {"payment":"operator_observed_imputation" if has_imputation else "not_verified"}
        if has_vep:
            record["vep"] = "issued"
        evidence.append(Evidence(case,"portal",record))
    if has_external:
        evidence.append(Evidence(case,"external_payment",{"state":"external_payment_receipt_matched"}))
    if has_notice:
        evidence.append(Evidence(case,"notice",{"state":"sent_verified"}))
    return dossier(case,evidence,as_of=date(2026,12,22))
