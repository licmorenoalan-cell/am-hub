"""Offline combined fiscal notices using the existing scheduler's private journal."""
from contextlib import closing
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re
import sqlite3

from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import FixtureMailbox, _fixture_scope, _prepare, obligation_id
from am_hub_payment_notice import body_html, calendar_outputs, is_payable, notice_items
from am_hub_zoho_drafts import ZohoDraftError


@dataclass(frozen=True)
class Member:
    scope: object
    proof: object
    fields: dict
    documents: dict
    # Supplied by the independent fiscal/evidence reviewer; never a mail state.
    blocked_reason: str = ""
    card_id: str = ""


def _seal(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def preview(members, start, end, prepared_on):
    """Derive a stable manifest; a blocked member stays visible, never silently dropped."""
    if not members or not start <= end or len(members) > 10:
        raise ValueError("Selección o ventana inválida.")
    first = members[0].scope
    identity = lambda s: (s.profile_id, s.cuit, s.account_id)
    window = (*identity(first), start, end)
    key_for_window = _seal(["fixture-draft-batch", window])
    result = {"blocked": {}, "ready": [], "batch": None, "id": key_for_window}
    notices, manifest, files, vouchers = [], [], [], []
    ids = [obligation_id(m.scope) for m in members]
    if len(set(ids)) != len(ids):
        raise ValueError("Hay obligaciones repetidas en el lote.")
    for member in sorted(members, key=lambda m: (m.proof.due, obligation_id(m.scope))):
        scope, proof = member.scope, member.proof
        key = obligation_id(scope)
        if (not _fixture_scope(scope) or scope.account_id != "1" or identity(scope) != identity(first)
                or scope.email != first.email):
            raise ValueError("Solo se admite un cliente, buzón y destinatario ficticios por lote.")
        if not start <= proof.due <= end:
            result["blocked"][key] = "Vencimiento legal fuera de ventana"
            continue
        if member.blocked_reason:
            result["blocked"][key] = member.blocked_reason
            continue
        try:
            if member.fields.get("cliente") != members[0].fields.get("cliente"):
                raise ValueError("Etiqueta de cliente distinta.")
            _, version, notice, pdfs = _prepare(scope, proof, member.fields, member.documents, prepared_on)
        except (ValueError, KeyError, TypeError):
            result["blocked"][key] = "Falta revisión de expediente, saldo o vigencia"
            continue
        result["ready"].append(key)
        notices.append(notice)
        files.extend(pdfs)
        if proof.vep_number:
            vouchers.append(proof.vep_number)
        manifest.append({"id": key, "card": member.card_id, "scope": asdict(scope), "version": version,
                         "evidence": asdict(proof)})
    if result["blocked"] or not notices:
        return result
    if len(vouchers) != len(set(vouchers)):
        raise ValueError("Más de una obligación reclama el mismo VEP; revisar los alcances.")
    if len(files) > 10 or sum(len(data) for _, data in files) > 25 * 1024 * 1024:
        raise ValueError("El lote supera el límite de adjuntos; requiere una selección independiente.")
    artifact_hashes = [(name, sha256(data).hexdigest()) for name, data in files]
    if len({name for name, _ in files}) != len(files) or len({digest for _, digest in artifact_hashes}) != len(files):
        raise ValueError("Respaldo repetido; requiere revisión del lote.")
    fields = dict(cliente=members[0].fields["cliente"], email=first.email,
                  formato_aviso="tabla_vep", avisos=notices)
    links = [calendar_outputs(n)[0] if is_payable(n) else None for n in notice_items(fields)]
    result["batch"] = {
        "id": key_for_window,
        "revision": _seal([window, prepared_on, manifest, first.email, body_html(fields), links,
                           artifact_hashes]),
        "manifest": manifest, "links": links, "fields": fields, "files": files,
    }
    return result


def stage(queue: Queue, members, start, end, prepared_on, scheduled, *, replaces=None):
    """Freeze the current revision; replacing it is explicit and compare-and-swap."""
    if type(queue) is not Queue or scheduled.utcoffset() is None:
        raise ValueError("Solo programador de prueba con zona horaria.")
    proposal = preview(members, start, end, prepared_on)
    batch = proposal["batch"]
    if not batch:
        if replaces is None:
            raise ValueError("Lote bloqueado: revisar miembros por separado.")
        # A correction can remove eligibility. Invalidate the old approved
        # manifest even if the corrected one cannot be armed yet.
        revision = "blocked"
    else:
        revision = approval(batch, scheduled)
    with closing(sqlite3.connect(queue.path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _tables(db)
        key = proposal["id"]
        old = db.execute("SELECT revision,pin FROM fixture_batch_plan WHERE id=?", (key,)).fetchone()
        if old and old[0] == revision:
            return old[1]
        if ((old and old[1] != replaces) or (not old and replaces is not None)
                or db.execute("SELECT 1 FROM fixture_batch_claim WHERE id=?", (key,)).fetchone()):
            raise ValueError("La revisión original cambió o el lote ya fue intentado.")
        pin = _seal([revision,replaces])
        db.execute("INSERT INTO fixture_batch_plan VALUES (?,?,?) ON CONFLICT(id) "
                   "DO UPDATE SET revision=excluded.revision,pin=excluded.pin", (key,revision,pin))
    return pin


def _tables(db):
    db.execute("CREATE TABLE IF NOT EXISTS fixture_batch_plan("
               "id TEXT PRIMARY KEY, revision TEXT NOT NULL, pin TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS fixture_batch_claim("
               "id TEXT PRIMARY KEY, approval TEXT NOT NULL, message TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS fixture_batch_member("
               "obligation TEXT PRIMARY KEY, batch TEXT NOT NULL)")


def dispatch(queue: Queue, members, start, end, prepared_on, scheduled, now, mailbox, *, approved=None,
             absence_reviewed=False):
    """Single batch claim, then only read back an ID once it is known."""
    if (type(queue) is not Queue or type(mailbox) is not FixtureMailbox
            or mailbox.config.account_id != "1"):
        raise ValueError("Solo programador y buzón de prueba exactos.")
    if scheduled.utcoffset() is None or now.utcoffset() is None:
        raise ValueError("Falta zona horaria.")
    proposal = preview(members, start, end, prepared_on)
    batch = proposal["batch"]
    if not batch:
        return "Lote bloqueado: revisar miembros por separado"
    batch_id = batch["id"]
    # Agenda itself is part of this fixture approval; not an individual pin.
    current_revision = approval(batch, scheduled)
    ids = proposal["ready"]
    with closing(sqlite3.connect(queue.path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _tables(db)
        plan = db.execute("SELECT revision,pin FROM fixture_batch_plan WHERE id=?", (batch_id,)).fetchone()
        if not plan or plan[0] != current_revision:
            return "Revisión humana: lote sin armar o revisión reemplazada"
        current_approval = plan[1]
        if approved != current_approval:
            return "Falta aprobación exacta del lote"
        if now < scheduled:
            return "Lote programado"
        previous = db.execute("SELECT approval,message FROM fixture_batch_claim WHERE id=?", (batch_id,)).fetchone()
        if previous:
            if previous[0] != current_approval or not previous[1]:
                return "Revisión humana: lote intentado o resultado incierto; no recrear"
            message = previous[1]
        else:
            if not absence_reviewed or now.astimezone(ART).date() != prepared_on:
                return "Revisión humana: falta vigencia o ausencia revisada"
            for ident in ids:
                if (db.execute("SELECT 1 FROM fixture_batch_member WHERE obligation=?", (ident,)).fetchone()
                        or db.execute("SELECT 1 FROM job WHERE id=? AND state!='scheduled'", (ident,)).fetchone()):
                    return "Revisión humana: obligación atendida por otro aviso"
            db.execute("INSERT INTO fixture_batch_claim VALUES (?,?,NULL)", (batch_id,current_approval))
            db.executemany("INSERT INTO fixture_batch_member VALUES (?,?)", ((i,batch_id) for i in ids))
            message = None
    try:
        if message is None:
            message = mailbox.create_draft(batch["fields"], batch["files"])["message_id"]
            if not isinstance(message, str) or not re.fullmatch(r"[0-9]{1,24}", message):
                raise ZohoDraftError("ID de borrador no verificable.")
            with closing(sqlite3.connect(queue.path)) as db, db:
                db.execute("UPDATE fixture_batch_claim SET message=? WHERE id=? AND approval=? AND message IS NULL",
                           (message,batch_id,current_approval))
        mailbox.verify_draft(message,batch["fields"],batch["files"])
    except (ZohoDraftError, KeyError):
        return "Revisión humana: resultado incierto; no recrear"
    return "Borrador de lote verificado · no enviado"


def approval(batch, scheduled):
    """Fixture approval reference only; not authentication or signing."""
    return _seal(["aprobar_lote_fixture", batch["id"], batch["revision"], scheduled.astimezone(ART).isoformat()])
