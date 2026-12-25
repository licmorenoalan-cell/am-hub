"""Private, offline documentary-to-notice review; never a mail authorization.

The same explicit card/period and already-issued evidence must survive both
the fiscal document review and the independent operator mailbox review.
No adapter is instantiated, no SQL, credentials, network or file writes.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import MappingProxyType
import json
import os
import re
import stat
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from am_hub_fiscal_dispatch import ART
from am_hub_fiscal_draft_pipeline import Evidence, ROUTE_LABELS, Scope, notice_from_evidence
from am_hub_fiscal_iva_local_check import field, normalized
from am_hub_fiscal_iva_payable import _private_json, review_bundle
from am_hub_fiscal_iibb_local_check import MONEY, money, arba_footer
from am_hub_fiscal_supervised_intake import _read_pdf, assess, private_scope
from am_hub_fiscal_supervised_observation import _amount
from am_hub_payment_notice import amount, body_html, calendar_attachments, notice_subject, validate

SOURCES = {("IVA", "NACIONAL"): "SCT", ("IIBB", "BUENOS AIRES"): "ARBA",
           ("IIBB", "COMARB"): "PROVINCIAL_ISSUERS"}
CCMA = {("MONOTRIBUTO", "NACIONAL"), ("AUTONOMOS", "NACIONAL")}
EMAIL = r"[A-Za-z0-9_.+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
FOLDER_SCOPE = "obligation_period_all_relevant_results"


@dataclass(frozen=True)
class Packet:
    """Private unsigned candidate, not a writer payload or approved order."""
    scope: Scope
    case_pin: str
    sender: str
    fields: object
    subject: str
    html: str
    attachments: tuple
    revision: str
    fiscal_hashes: tuple
    source_revision: str
    route: str


def _digest(raw):
    return sha256(raw).hexdigest()


def _seal(value):
    return _digest(json.dumps(value, sort_keys=True, separators=(",", ":"),
                              ensure_ascii=False).encode())


def scope_pin(case, pins):
    return _seal([case.card, case.cuit, case.period, case.route, case.reference,
                  case.sequence, case.legal_due.isoformat(), case.agenda_revision, pins])


def _fresh(value, now):
    if not isinstance(value, str):
        raise ValueError("Falta fecha y zona del operador.")
    seen = datetime.fromisoformat(value)
    if seen.utcoffset() is None:
        raise ValueError("Falta zona horaria del operador.")
    return timedelta(0) <= now - seen <= timedelta(minutes=15) and seen.astimezone(ART).date() == now.astimezone(ART).date()


def _optional_json(directory, name):
    try:
        return _private_json(directory, name)
    except FileNotFoundError:
        return None


def _read_png(directory, name):
    fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077
                or not 8 < info.st_size <= 2_000_000):
            raise ValueError("QR fuera de alcance.")
        raw = stream.read(2_000_001)
    if len(raw) > 2_000_000 or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("QR no reconocido.")
    return raw


def _file_hashes(documents):
    hashes = {k: _digest(v) for k, v in documents.items()}
    if len(set(hashes.values())) != len(hashes):
        raise ValueError("Respaldos duplicados.")
    return hashes


def _read_filing(case, directory, day):
    text, documents = {}, {}
    for label, filename in (("detail", "ddjj"), ("receipt", "acuse")):
        annex = case.route == ("IIBB", "BUENOS AIRES") and label == "detail"
        text[label], documents[filename] = _read_pdf(
            directory, filename + ".pdf", layout=case.route != ("IIBB", "BUENOS AIRES"),
            max_pages=8 if case.route[0] == "IVA" else 2 if annex else 1,
            page_separator="\f" if annex else "\n")
    hashes = _file_hashes(documents)
    report = assess(case, hashes=tuple(hashes.values()), observed_on=day, **text)
    return report, normalized(text["detail"]), documents, hashes


def _nonpayable(case, detail, filing, day):
    """Conservatively derive only supported, unambiguous final credit/zero rows."""
    if case.route == ("IVA", "NACIONAL"):
        if filing["reported_balance"] != "Saldo a favor informado":
            return None
        credit = amount(field(r"^[ \t]*saldo de libre disponibilidad a favor del contribuyente del periodo[ \t]*\$[ \t]*([0-9.]+,\d{2})[ \t]*$", detail))
        return "credit", credit, ()
    if case.route == ("IIBB", "BUENOS AIRES"):
        saldo, secondary_balance = arba_footer(detail,observed_on=day)[:2]
        if saldo > 0 or secondary_balance != 0:
            return None
        return ("credit", -saldo, ()) if saldo < 0 else ("zero", Decimal(0), ())
    if case.route == ("IIBB", "COMARB"):
        # Do not net jurisdictions or interpret unlabelled components as
        # credit. Only a completely zero reconciled monetary table qualifies.
        table = field(r"^[ \t]*jurisdicciones incluidas[ \t]*\n([\s\S]*?)(?=^[ \t]*total a pagar[ \t]*:)", detail)
        amounts = re.findall(MONEY, table)
        if not amounts or any(money(v) != 0 for v in amounts):
            return None
        # Independently pin every jurisdiction in the operator's SIFERE
        # observation. A zero total alone cannot establish inventory coverage.
        labels = tuple(match[0].strip() for match in
                       re.findall(r"(?m)^[ \t]*([a-z][a-z .-]*?)[ \t]+"+MONEY+r"[ \t]",table))
        if len(labels) < 2 or labels[-1] != "totales" or len(set(labels)) != len(labels):
            return None
        return "zero", Decimal(0), labels[:-1]
    return None


def _independent_no_debt(case, pin, directory, expected, hashes, day):
    if case.route == ("IIBB", "COMARB"):
        raise ValueError("Convenio requiere observación independiente por fisco.")
    row = _optional_json(directory, "saldo-review.json")
    if row is None:
        return "recover_independent_balance", None
    required = {"scope_sha256", "source", "observed_on", "balance_kind", "amount", "payment_status", "sha256"}
    if (not isinstance(row, dict) or set(row) != required or row["scope_sha256"] != pin
            or row["source"] != SOURCES[case.route]):
        raise ValueError("La observación de saldo no corresponde al alcance.")
    if row["observed_on"] != day.isoformat():
        return "review_balance_cutoff", None
    if (row["balance_kind"], _amount(row["amount"])) != expected[:2] or row["payment_status"] != "no_debt_observed":
        return "review_balance_conflict", None
    _, capture = _read_pdf(directory, "saldo.pdf", layout=True)
    fingerprint = _digest(capture)
    if fingerprint != row["sha256"] or fingerprint in hashes.values():
        raise ValueError("La constancia de saldo no coincide o duplica la DDJJ.")
    return "documentary_match", fingerprint


def _source_filing(case, pin, directory, day, *, diagnostics=None, fixture=False):
    if case.sequence != "original":
        return "review_sequence", None
    report, detail, documents, hashes = _read_filing(case, directory, day)
    if report["presentation"] != "document_match" or not report["totals_correlated"]:
        return "review_filing", None
    if case.route == ("IVA", "NACIONAL") and report["reported_balance"] == "Saldo a pagar informado":
        verified, matched = review_bundle(case, directory, as_of=day)
        if matched is None:
            return verified["state"], None
        if any(matched["attachments"][k] != v for k, v in documents.items()):
            raise ValueError("Los PDFs cambiaron durante el cotejo.")
        return "documentary_match", ("debt", matched["balance"], matched["attachments"],
                                      matched["vep_ref"], matched["vep_expires"], matched["source_sha256"],
                                      verified["revision"])
    final = _nonpayable(case, detail, report, day)
    if final is None:
        return "review_other_or_mixed_balance_layout", None
    if case.route == ("IIBB", "COMARB"):
        from am_hub_fiscal_comarb_review import review_observations
        observations = _optional_json(directory, "comarb-review.json")
        # No fallback to the former single SIFERE saldo-review.json, including
        # legacy packets: only separate issuer observations can reconcile.
        state, evidence, source = review_observations(
            case, pin, final[2], day, observations, hashes,
            lambda filename: _read_pdf(directory, filename, layout=True),
            filing_matched=True, fixture=fixture)
        if diagnostics is not None:
            diagnostics["comarb_evidence"] = evidence
        if _optional_json(directory, "comarb-review.json") != observations:
            raise ValueError("Observación de Convenio modificada durante el cotejo.")
    else:
        state, source = _independent_no_debt(case, pin, directory, final, hashes, day)
    if source is None:
        return state, None
    kind, value, inventory = final
    return "documentary_match", (kind, value, documents, "", None, source,
                                  _seal([pin, kind, str(value), inventory, hashes, source, day.isoformat()]))


def _source_ccma(case, pin, directory, day):
    from am_hub_fiscal_ccma_notice import prepare
    row = _optional_json(directory, "ccma-review.json")
    if row is None:
        return "recover_independent_ccma_observation", None
    if not isinstance(row, dict) or set(row) != {"scope_sha256", "observation", "components", "voucher"} or row["scope_sha256"] != pin:
        raise ValueError("Observación CCMA no corresponde a la tarjeta.")
    _, capture = _read_pdf(directory, "ccma.pdf", layout=True)
    if not isinstance(row["observation"], dict) or row["observation"].get("observed_on") != day.isoformat():
        return "review_balance_cutoff", None
    voucher = row["voucher"]
    if voucher is not None:
        if (not isinstance(voucher, dict) or set(voucher) !=
            {"reference", "cuit", "period", "tax", "amount", "network", "medium", "qr_sha256"}):
            raise ValueError("Metadatos del volante no admitidos.")
        _, raw = _read_pdf(directory, "vep.pdf", layout=True)
        qr = None
        if voucher["medium"] == "QR":
            try:
                qr = _read_png(directory, "qr.png")
            except FileNotFoundError:
                pass
        voucher = dict(voucher, pdf=raw, qr=qr)
    result = prepare(case, observation=row["observation"], ccma_capture=capture,
                     components=row["components"], voucher=voucher, as_of=day)
    if result.status["review"] != "existing_voucher_preview_only":
        return result.status["review"], None
    docs = {"vep": raw for name, raw in result.files if name == "vep-existente.pdf"}
    docs.update({"qr": raw for name, raw in result.files if name == "qr-del-mismo-vep.png"})
    observation = row["observation"]
    return "documentary_match", ("debt", _amount(observation["balance"]), docs,
                                  voucher["reference"], datetime.fromisoformat(observation["vep"]["expires_on"]).date(),
                                  _digest(capture), result.status["revision"])


def _target(directory, pin, now):
    row = _optional_json(directory, "notice-target.json")
    if row is None:
        return "review_recipient_and_mailbox", None
    if (not isinstance(row, dict) or set(row) != {"scope_sha256", "account_id", "sender", "recipient", "reviewed_at"}
            or row["scope_sha256"] != pin or not isinstance(row["account_id"], str)
            or not re.fullmatch(r"[0-9]{1,24}", row["account_id"])
            or any(not isinstance(row[k], str) or not re.fullmatch(EMAIL,row[k]) for k in ("sender", "recipient"))
            or row["sender"].casefold() == row["recipient"].casefold()):
        raise ValueError("Destinatario o buzón fuera del alcance revisado.")
    if not _fresh(row["reviewed_at"], now):
        return "review_recipient_cutoff", None
    return "target_reviewed", row


def _scope_fields(scope):
    return [scope.profile_id, scope.cuit, scope.period, scope.tax, scope.jurisdiction,
            scope.account_id, scope.email]


def _packet(case, pins, pin, target, source, now):
    kind, value, documents, ref, expires, source_hash, source_revision = source
    client, profile, label = pins
    scope = Scope(profile, case.cuit, case.period, target["account_id"], target["recipient"], *case.route)
    result = {"debt":"A pagar", "credit":"Saldo a favor", "zero":"Sin saldo"}[kind]
    cash = f"{value:.2f}".replace(".", ",")
    hashes = _file_hashes(documents)
    source_hashes = ({"source/" + name: digest for name, digest in source_hash.items()}
                     if isinstance(source_hash, dict) else {"source": source_hash})
    if (set(hashes).intersection(source_hashes) or set(hashes.values()).intersection(source_hashes.values())
            or len(set(source_hashes.values())) != len(source_hashes)):
        raise ValueError("La constancia de saldo no puede ser un adjunto fiscal reutilizado.")
    fiscal_hashes = tuple(sorted(dict(hashes, **source_hashes).items()))
    fields = dict(cliente=label, email=scope.email, resultado=result, monto=cash)
    day = now.astimezone(ART).date()
    route = "iva_pdf_candidate_only" if case.route[0] == "IVA" else "iibb_internal_candidate_writer_not_supported"
    if case.route in CCMA:
        # Keep the scoped CCMA capture private. Do not send account history.
        # The existing production writer does not support this CCMA/QR route.
        route = "ccma_internal_candidate_writer_not_supported"
        fields = validate(dict(fields, periodo=case.period, impuesto=ROUTE_LABELS[case.route],
            formato_aviso="tabla_vep", numero_vep=ref,
            vencimiento=min(case.legal_due,expires).strftime("%d/%m/%Y"),
            vencimiento_fiscal=case.legal_due.strftime("%d/%m/%Y"), expiracion_vep=expires.strftime("%d/%m/%Y"),
            marca_calendario=now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")))
    else:
        proof = Evidence(scope, case.reference, case.legal_due, cash if kind == "debt" else "0",
                         tuple(sorted(hashes.items())), True, vep_expires=expires,
                         vep_amount=cash if kind == "debt" else "", unpaid_verified_on=day if expires else None,
                         credit=cash if kind == "credit" else "0", vep_number=ref, reviewed_at=now if expires else None)
        fields, _ = notice_from_evidence(scope, proof, fields, documents, day)
    # Use actual shared renderer. Its final transport signature remains a
    # separate approved step; this is the unsigned preview only.
    subject, html = notice_subject(fields), body_html(fields)
    attachments = tuple((k.upper() + " " + case.period + (".png" if k == "qr" else ".pdf"), data)
                        for k,data in sorted(documents.items()))
    attachments += tuple(calendar_attachments(fields))
    revision = _seal([pin, _scope_fields(scope), target["sender"],
                      fields, subject, html, [(n,_digest(v)) for n,v in attachments],
                      source_revision, fiscal_hashes, route])
    return Packet(scope, pin, target["sender"], MappingProxyType(fields), subject, html,
                  attachments, revision, fiscal_hashes, source_revision, route)


def _mailbox_gate(packet, directory, now):
    reviewed = _optional_json(directory, "mailbox-review.json")
    if reviewed is None:
        return "review_drafts_and_sent", None
    if (not isinstance(reviewed, dict) or set(reviewed) != {"scope_sha256", "content_revision", "account_id",
            "sender", "recipient", "reviewed_at", "drafts", "sent"}
            or (reviewed["scope_sha256"], reviewed["content_revision"], reviewed["account_id"],
                reviewed["sender"], reviewed["recipient"])
            != (packet.case_pin, packet.revision, packet.scope.account_id, packet.sender, packet.scope.email)):
        raise ValueError("La revisión del buzón pertenece a otra revisión o destinatario.")
    if not _fresh(reviewed["reviewed_at"], now):
        return "review_mailbox_cutoff", None
    fingerprints = {h for _, h in packet.fiscal_hashes} | {_digest(v) for _, v in packet.attachments}
    matches = {}
    for label in ("drafts", "sent"):
        row = reviewed[label]
        if (not isinstance(row, dict) or set(row) != {"scope", "complete", "possible_matches", "sha256"}
                or row["scope"] != FOLDER_SCOPE or type(row["complete"]) is not bool
                or not isinstance(row["possible_matches"], list)
                or any(not isinstance(i, str) or not re.fullmatch(r"[0-9]{1,24}",i) for i in row["possible_matches"])
                or len(set(row["possible_matches"])) != len(row["possible_matches"])):
            raise ValueError("Revisión de carpeta fuera de alcance.")
        _, capture = _read_pdf(directory, label + "-review.pdf", layout=True)
        digest = _digest(capture)
        if digest != row["sha256"] or digest in fingerprints:
            raise ValueError("El respaldo del buzón no corresponde o está duplicado.")
        fingerprints.add(digest)
        matches[label] = row["possible_matches"]
    if matches["sent"]:
        return "possible_prior_sent_reconcile_only", None
    if len(matches["drafts"]) > 1:
        return "ambiguous_prior_drafts_reconcile_only", None
    if matches["drafts"]:
        return "existing_draft_reconcile_only", None
    if not all(reviewed[k]["complete"] for k in ("drafts", "sent")):
        return "partial_mailbox_review", None
    return "absence_operator_observed", _seal(reviewed)


def review(directory, *, now, fixture=False):
    """Read private archive only. Report excludes identity, amounts, message IDs and raw bytes."""
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Fecha y zona de revisión exactas requeridas.")
    directory = Path(directory)
    case, pins = private_scope(directory, fixture=fixture)
    pin = scope_pin(case, pins)
    day = now.astimezone(ART).date()
    base = dict(route=list(case.route), scope_sha256=pin, fiscal="not_verified",
                mailbox="not_verified", draft="not_authorized", new_draft_allowed=False,
                new_vep_allowed=False, new_ddjj_allowed=False, write_attempted=False)
    def state(label, packet=None, **details):
        if private_scope(directory, fixture=fixture) != (case,pins):
            raise ValueError("La tarjeta o alcance cambió durante la revisión.")
        return dict(base, state=label, **details), packet
    if day > case.legal_due:
        return state("review_legal_deadline")
    if case.route in SOURCES:
        result, source = _source_filing(case,pin,directory,day,diagnostics=base,fixture=fixture)
    elif case.route in CCMA:
        result, source = _source_ccma(case,pin,directory,day)
    else:
        return state("unsupported_document_layout")
    if source is None:
        return state(result)
    base["fiscal"] = "documentary_match_operator_observed"
    result, target = _target(directory,pin,now)
    if target is None:
        return state(result)
    # Pin calendar and content to the independently reviewed timestamp, not
    # the wall-clock second of each repeated review.
    packet = _packet(case,pins,pin,target,source,datetime.fromisoformat(target["reviewed_at"]))
    result, seal = _mailbox_gate(packet,directory,now)
    if _optional_json(directory,"notice-target.json") != target:
        raise ValueError("El destinatario o buzón cambió durante la revisión.")
    base["mailbox"] = result
    if result == "review_drafts_and_sent":
        return state(result, packet, content_revision=packet.revision, candidate_route=packet.route)
    if result != "absence_operator_observed":
        return state(result)
    ready = ("review_packet_ready_for_separate_draft_approval" if packet.route == "iva_pdf_candidate_only"
             else "review_packet_ready_for_writer_scope_review")
    return state(ready,packet,content_revision=packet.revision,
                 mailbox_revision=seal,candidate_route=packet.route)


def private_archive(status, packet):
    """A review ZIP, never an .eml or signed/transport order. No disk writes."""
    if (not isinstance(packet, Packet) or status.get("state") not in {
            "review_drafts_and_sent", "review_packet_ready_for_separate_draft_approval",
            "review_packet_ready_for_writer_scope_review"}
            or (status.get("scope_sha256"), status.get("content_revision"), status.get("candidate_route"))
            != (packet.case_pin, packet.revision, packet.route)
            or any(status.get(key) is not False for key in
                   ("new_draft_allowed","new_vep_allowed","new_ddjj_allowed","write_attempted"))):
        raise ValueError("La revisión no habilita una vista privada.")
    fields = dict(packet.fields)
    if (fields.get("email") != packet.scope.email or fields.get("periodo") != packet.scope.period
            or fields.get("impuesto") != ROUTE_LABELS[(packet.scope.tax,packet.scope.jurisdiction)]
            or notice_subject(fields) != packet.subject or body_html(fields) != packet.html):
        raise ValueError("El aviso cambió desde la revisión.")
    hashes = [(name,_digest(data)) for name,data in packet.attachments]
    recomputed = _seal([packet.case_pin, _scope_fields(packet.scope), packet.sender,
                        fields,packet.subject,packet.html,hashes,packet.source_revision,packet.fiscal_hashes,packet.route])
    if recomputed != packet.revision:
        raise ValueError("Adjuntos o destinatario modificados desde la revisión.")
    expected = {name: digest for name, digest in packet.fiscal_hashes
                if name != "source" and not name.startswith("source/")}
    files = {}
    for name, raw in packet.attachments:
        if name in files or Path(name).name != name:
            raise ValueError("Nombre de respaldo no admitido.")
        files[name] = raw
    if dict(calendar_attachments(fields)) != {n:v for n,v in files.items() if n.endswith(".ics")}:
        raise ValueError("Calendario no coincide con el contenido.")
    fiscal = {name.split(" ")[0].lower():_digest(raw) for name,raw in files.items() if not name.endswith(".ics")}
    if fiscal != expected:
        raise ValueError("Respaldos no corresponden a los cotejados.")
    manifest = dict(mode="PRIVATE_REVIEW_ONLY", send_allowed=False, draft_allowed=False,
                    status=status, subject=packet.subject, recipient=packet.scope.email, sender=packet.sender,
                    account_id=packet.scope.account_id, unsigned_html_sha256=_digest(packet.html.encode()),
                    attachment_sha256=hashes, fiscal_evidence_sha256=dict(packet.fiscal_hashes),
                    source_revision=packet.source_revision)
    files["revision-aviso.json"] = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode()
    files["vista-aviso-no-enviar.html"] = (
        "<!doctype html><html lang='es'><meta charset='utf-8'><title>Revisión privada</title>"
        "<h1>Vista de revisión privada · NO ENVIAR</h1><p>Sin firma ni autorización de correo.</p>" +
        packet.html + "</html>").encode()
    archive = BytesIO()
    with ZipFile(archive,"w") as out:
        for name,raw in sorted(files.items()):
            info = ZipInfo(name)
            info.external_attr = 0o600 << 16
            out.writestr(info,raw,compress_type=ZIP_DEFLATED)
    return archive.getvalue()
