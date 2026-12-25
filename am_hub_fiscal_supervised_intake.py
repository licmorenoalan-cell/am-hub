"""Scope local fiscal evidence to an explicitly selected AM Hub card; no external I/O."""
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat

from am_hub_fiscal_card_schedule import preview_existing_scope, plan
from am_hub_fiscal_supervised_agenda import agenda_revision
from am_hub_fiscal_iibb_local_check import arba, cm03, check_sifere_receipt, check_cm03_pair
from am_hub_fiscal_iva_local_check import compare
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_tax_calendar import metadata


@dataclass(frozen=True)
class Case:
    card: str
    cuit: str
    period: str
    route: tuple
    legal_due: date
    reference: str
    sequence: str
    agenda_revision: str = ""


def select_case(*, client, profile, cuit, card, period, route, reference, sequence,
                clients, profiles, cards, calendar=None, fixture=False, reviewed_agenda_revision=None):
    if (not isinstance(reference, str) or not re.fullmatch(r"[0-9]{7,24}", reference)
            or not isinstance(sequence, str) or not re.fullmatch(r"original|rectificativa [1-9][0-9]*|cuota",sequence)):
        raise ValueError("Referencia o secuencia no válida.")
    if fixture:
        rows, blocked = plan(client, profile, [card], clients, profiles, cards, calendar=calendar, _fixture=True)
        pinned = next((row for row in profiles if row.get("id") == profile), {})
        if validate_cuit(pinned.get("cuit")) != validate_cuit(cuit):
            raise ValueError("La ficha no coincide.")
    else:
        rows, blocked = preview_existing_scope(profile, client, cuit, [card], clients, profiles, cards, calendar=calendar)
    if blocked or len(rows) != 1:
        raise ValueError("Tarjeta o vencimiento no verificados.")
    row = rows[0]
    observed = (row["key"].tax, row["key"].jurisdiction)
    if (observed != route or row["key"].period != period or
            (sequence == "cuota") != (route[0] not in {"IVA","IIBB"})):
        raise ValueError("Ruta, período o secuencia no corresponden a la tarjeta.")
    # The projection can include other rows besides the explicitly pinned ID.
    # Refuse a second row for the same fiscal obligation in this account,
    # even a closed one: an archived DDJJ must not be linked arbitrarily.
    selected = next(item for item in cards if item.get("id") == card)
    scope = ("impuesto", "obligacion", "jurisdiccion", "periodo")
    key = tuple(metadata(selected).get(field) for field in scope)
    duplicates = [item for item in cards if item.get("cliente") == selected.get("cliente")
                  and tuple(metadata(item).get(field) for field in scope) == key]
    if len(duplicates) != 1:
        raise ValueError("Más de una tarjeta para el mismo alcance fiscal de la proyección.")
    revision = agenda_revision(dict(card=card,tax=route[0],jurisdiction=route[1],period=period,
                                    legal_due=row["due"].isoformat(),legal_source=row["source"]))
    if reviewed_agenda_revision is not None and revision != reviewed_agenda_revision:
        raise ValueError("La fecha o la fuente de la agenda cambiaron; revisar nuevamente.")
    return Case(card, validate_cuit(cuit), period, observed, row["due"], reference, sequence, revision)


def _read_pdf(directory, name, *, layout, max_pages=8, page_separator="\n"):
    from pypdf import PdfReader

    if name != Path(name).name or not name.lower().endswith(".pdf"):
        raise ValueError("Archivo fuera del expediente.")
    # Read once so the fingerprint always corresponds to the bytes parsed.
    fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1 or not 0 < info.st_size <= 10_000_000):
            raise ValueError("PDF no admitido en carpeta privada.")
        raw = stream.read(10_000_001)
    if len(raw) > 10_000_000 or not raw.startswith(b"%PDF-"):
        raise ValueError("PDF no admitido en carpeta privada.")
    pdf = PdfReader(BytesIO(raw))
    if pdf.is_encrypted or not 1 <= len(pdf.pages) <= max_pages:
        raise ValueError("PDF no admitido en carpeta privada.")
    pages = [(p.extract_text(extraction_mode="layout") if layout else p.extract_text()) or ""
             for p in pdf.pages]
    if page_separator == "\f" and any("\f" in page for page in pages):
        raise ValueError("Separador de página ambiguo.")
    return page_separator.join(pages), raw


def assess(case, *, detail="", receipt="", hashes=(), observed_on=None):
    """Even a matched PDF can only authorize internal review, not a vendor call."""
    status, presentation = "awaiting_evidence", "unverified"
    correlated, outcome_label = False, None
    try:
        pin = dict(expected_cuit=case.cuit, expected_period=case.period, expected_transaction=case.reference)
        if case.route == ("IVA", "NACIONAL") and detail and receipt:
            outcome = compare(detail,receipt,expected_sequence=case.sequence,**pin)
            presentation = "document_match" if outcome["presentacion"] == "Acreditada" else "unverified"
            correlated = bool(outcome["controles"]["saldos_en_ddjj"] and
                              outcome.get("resultado_ddjj") in {"Saldo a pagar informado","Saldo a favor informado"})
            outcome_label = outcome.get("resultado_ddjj") if correlated and presentation == "document_match" else None
            status = "review_notice" if presentation == "document_match" and correlated else "needs_review"
        elif case.route == ("IIBB","BUENOS AIRES") and detail and receipt and case.sequence == "original":
            correlated = arba(detail,receipt,expected_legal_due=case.legal_due,observed_on=observed_on,**pin)[2] == "Conciliado"
            presentation = "document_match"
            status = "review_notice" if correlated else "needs_review"
        elif case.route == ("IIBB","COMARB"):
            if detail and receipt:
                correlated = check_cm03_pair(detail, receipt, expected_sequence=case.sequence,
                                             observed_on=observed_on, **pin)[2] == "Conciliado"
                presentation, status = ("document_match", "review_notice") if correlated else (
                    "unverified", "needs_review")
            elif detail:
                correlated = cm03(detail, expected_sequence=case.sequence, observed_on=observed_on,
                                  **pin)[2] == "Conciliado"
                status = "separate_receipt_required" if correlated else "needs_review"
            elif receipt:
                check_sifere_receipt(receipt, observed_on=observed_on, **pin)
                status = "matched_receipt_detail_pending"
        elif case.route == ("IIBB","CABA"):
            if receipt:
                from am_hub_fiscal_supervised_observation import agip_receipt
                status = agip_receipt(case,receipt)
            else:
                status = "manual_layout_review"
        elif case.sequence == "cuota":
            status = "separate_portal_balance_review"
    except (ValueError, ArithmeticError):
        status = "needs_review"
    return {"route": list(case.route), "legal_due": case.legal_due.isoformat(), "state": status,
            "presentation": presentation, "totals_correlated": correlated,
            "payment": "not_verified", "vep": "not_verified",
            "draft": "not_authorized", "document_sha256": list(hashes), "reported_balance": outcome_label}


def inspect(case, directory, *, detail=None, receipt=None):
    return inspect_with_documents(case,directory,detail=detail,receipt=receipt)[0]


def inspect_with_documents(case, directory, *, detail=None, receipt=None):
    directory = Path(directory)
    if (directory.resolve() != directory or not directory.is_dir()
            or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077
            or (detail is not None and detail == receipt)):
        raise ValueError("Se requiere una carpeta privada y documentos distintos.")
    if not (case.route in {("IVA","NACIONAL"),("IIBB","BUENOS AIRES"),("IIBB","COMARB"),("IIBB","CABA")}):
        return assess(case), {}
    text, documents = {}, {}
    for field, name in (("detail",detail),("receipt",receipt)):
        if name:
            # ARBA detail may have one verified activities annex; the separate
            # receipt and CM03 stay one page. Preserve actual page boundaries.
            annex = case.route == ("IIBB","BUENOS AIRES") and field == "detail"
            text[field], documents[field] = _read_pdf(
                directory, name, layout=case.route != ("IIBB","BUENOS AIRES"),
                max_pages=2 if annex else 1 if case.route in {("IIBB","BUENOS AIRES"),("IIBB","COMARB")} else 8,
                page_separator="\f" if annex else "\n")
    hashes = [sha256(raw).hexdigest() for raw in documents.values()]
    if len(hashes) != len(set(hashes)):
        raise ValueError("La DDJJ y el acuse no son documentos distintos.")
    return assess(case, hashes=hashes, **text), documents


def private_scope(directory, *, fixture=False):
    """Read one private, validated projection and its exact account/profile pins."""
    directory = Path(directory)
    if (not directory.is_absolute() or directory.resolve() != directory or not directory.is_dir()
            or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077):
        raise ValueError("Se requiere una carpeta de trabajo privada.")
    fd = os.open(directory / "alcance.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or not 0 < info.st_size <= 65536):
            raise ValueError("Alcance no admitido.")
        raw = stream.read(65537)
    return decode_scope(raw, fixture=fixture)


def decode_scope(raw, *, fixture=False):
    """Decode a single captured scope payload without re-reading the path.

    Caller must already have enforced private-file ownership/permissions; this
    is a projection validator, not a grant or authentication source.
    """
    if type(raw) is not bytes or not 0 < len(raw) <= 65536:
        raise ValueError("Alcance no admitido.")
    from am_hub_fiscal_intake import read_unique_json
    projection = read_unique_json(raw)
    fields = {"client","profile","cuit","card","period","route","reference","sequence",
              "clients","profiles","cards","reviewed_agenda_revision"}
    if (not isinstance(projection, dict) or set(projection) != fields or not isinstance(projection["route"], list)
            or not isinstance(projection["reviewed_agenda_revision"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", projection["reviewed_agenda_revision"])):
        raise ValueError("Alcance incompleto.")
    projection["route"] = tuple(projection["route"])
    case = select_case(**projection, fixture=fixture)
    profile = next(row for row in projection["profiles"] if row.get("id") == projection["profile"])
    return case, (projection["client"], projection["profile"], profile["cliente"])


def private_case(directory, *, fixture=False):
    """Read the same one-card scope as the supervised CLI, with no caller-supplied paths."""
    return private_scope(directory, fixture=fixture)[0]
