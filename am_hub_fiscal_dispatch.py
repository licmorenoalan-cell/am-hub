"""Private IVA queue for a reviewed, already filed obligation."""
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, date
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from am_hub_fiscal_draft_pipeline import (
    FixtureMailbox, _fixture_scope, document_bytes_allowed, fixture_qr_allowed, obligation_id, run, source_documents,
)

ART = ZoneInfo("America/Argentina/Buenos_Aires")


@dataclass(frozen=True)
class FixtureDispatchOrder:
    card: str
    card_revision: str
    obligation: str
    approved_content: str
    agenda: int


def _fixture_gate(db, order, now, proof):
    """Read current server-side rows under the same lock as the queue claim."""
    card = db.execute("SELECT revision,obligation,state FROM fixture_current_card WHERE id=?",
                      (order.card,)).fetchone()
    if not card or card[:2] != (order.card_revision,order.obligation):
        return "Bloqueado: tarjeta o revisión vigente distinta"
    if card[2] not in {"Pendiente","En curso","En revisión"}:
        return "Bloqueado: tarjeta cerrada o no habilitada"
    approval = db.execute("SELECT card,card_revision,content,agenda,opens_at,ends_at,revoked "
                          "FROM fixture_current_approval WHERE obligation=?",
                          (order.obligation,)).fetchone()
    if (not approval or approval[:4] != (order.card,order.card_revision,order.approved_content,order.agenda)
            or approval[6] != 0
            or not datetime.fromisoformat(approval[4]) <= now < datetime.fromisoformat(approval[5])):
        return "Bloqueado: aprobación exacta no vigente"
    day = now.astimezone(ART).date()
    if day > proof.due:
        return "Bloqueado: vencimiento legal superado"
    if proof.vep_expires is not None and day >= proof.vep_expires:
        return "Bloqueado: expiración del VEP requiere revisión"
    return None


class Queue:
    def __init__(self, directory):
        self.root = Path(directory)
        if (not self.root.is_absolute() or self.root.resolve() != self.root
                or not self.root.is_dir() or self.root.stat().st_mode & 0o077):
            raise ValueError("Directorio privado requerido.")
        self.path = self.root / "dispatch.sqlite3"
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        os.close(fd)
        if not self.path.is_file() or self.path.stat().st_mode & 0o077:
            raise ValueError("Diario no privado.")
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute("CREATE TABLE IF NOT EXISTS job(id TEXT PRIMARY KEY, binding TEXT, at TEXT, state TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS artifact(job TEXT, kind TEXT, data BLOB, PRIMARY KEY(job,kind))")
            c.execute("""CREATE TABLE IF NOT EXISTS agenda_revision (
                      job TEXT NOT NULL, revision INTEGER NOT NULL, previous_at TEXT,
                      scheduled_at TEXT NOT NULL, changed_at TEXT NOT NULL,
                      PRIMARY KEY(job,revision))""")

    @staticmethod
    def _binding(scope, proof, fields):
        return sha256(json.dumps([asdict(scope),asdict(proof),fields],default=str,sort_keys=True).encode()).hexdigest()

    @staticmethod
    def _id(scope):
        return obligation_id(scope)

    def stage(self, scope, proof, fields, documents, at):
        if at.utcoffset() is None or scope != proof.scope or not proof.accepted:
            raise ValueError("Falta alcance, horario con zona o revisión del expediente.")
        required = source_documents(scope)
        allowed = required | ({"vep","qr"} if fixture_qr_allowed(scope) and "vep" in documents else {"vep"})
        if (not required <= set(documents) <= allowed
                or any(not document_bytes_allowed(scope,k,v) for k,v in documents.items())
                or tuple(sorted((k,sha256(v).hexdigest()) for k,v in documents.items())) != proof.reviewed_hashes):
            raise ValueError("Documentación distinta de la revisión.")
        ident=self._id(scope)
        pin=self._binding(scope,proof,fields)
        scheduled=at.astimezone(ART).isoformat()
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            old=c.execute("SELECT binding,at FROM job WHERE id=?", (ident,)).fetchone()
            if old and old != (pin,scheduled):
                raise ValueError("El expediente ya existe con una revisión u horario distintos.")
            if not old:
                c.execute("INSERT INTO job VALUES (?,?,?,'scheduled')", (ident,pin,scheduled))
                c.executemany("INSERT INTO artifact VALUES (?,?,?)",
                              ((ident,k,v) for k,v in documents.items()))
        return ident

    def reschedule(self, scope, proof, fields, at, *, expected_revision, now):
        """Change only the execution time of an unclaimed job; retain content approval."""
        if (at.utcoffset() is None or now.utcoffset() is None or at <= now
                or type(expected_revision) is not int or expected_revision < 1):
            raise ValueError("Fecha o revisión de agenda inválida.")
        ident, pin = self._id(scope), self._binding(scope,proof,fields)
        scheduled = at.astimezone(ART).isoformat()
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            current = c.execute("SELECT binding,at,state FROM job WHERE id=?", (ident,)).fetchone()
            revision = self._agenda_revision(c, ident)
            if not current or current[0] != pin or current[2] != "scheduled" or revision != expected_revision:
                raise ValueError("El contenido, estado o revisión de agenda ya no coincide.")
            if current[1] == scheduled:
                return revision
            revision += 1
            c.execute("UPDATE job SET at=? WHERE id=?", (scheduled,ident))
            c.execute("INSERT INTO agenda_revision VALUES (?,?,?,?,?)",
                      (ident,revision,current[1],scheduled,now.astimezone(ART).isoformat()))
            return revision

    @staticmethod
    def _agenda_revision(c, ident):
        return c.execute("SELECT COALESCE(MAX(revision),1) FROM agenda_revision WHERE job=?",
                         (ident,)).fetchone()[0]

    def resume_fixture_plan(self, scope, proof, fields, now, *, verified_due, approval_until,
                            approved, agenda_revision):
        """Inspect the existing journal after a Mac restart; never dispatch."""
        if (not scope.profile_id.startswith("DEMO-") or not scope.cuit.startswith("00")
                or scope.email != "fixture@example.com"):
            raise ValueError("Solo se admite planificación ficticia.")
        if now.utcoffset() is None or approval_until.utcoffset() is None:
            raise ValueError("Horario sin zona.")
        ident, pin = self._id(scope), self._binding(scope, proof, fields)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as c:
            c.execute("BEGIN")
            row = c.execute("SELECT binding,at,state FROM job WHERE id=?", (ident,)).fetchone()
            if not row or row[0] != pin or approved != pin:
                return "scope_unverified"
            if type(agenda_revision) is not int or self._agenda_revision(c, ident) != agenda_revision:
                return "schedule_superseded"
            if row[2] != "scheduled":
                return "reconcile_only"
            local_now = now.astimezone(ART)
            if verified_due is None or verified_due != proof.due:
                return "official_deadline_unverified"
            if local_now >= approval_until:
                return "approval_expired"
            if local_now.date() > verified_due:
                return "legal_deadline_missed"
            if proof.vep_expires and local_now.date() >= proof.vep_expires:
                return "voucher_expiry_requires_review"
            if local_now < datetime.fromisoformat(row[1]):
                return "waiting_for_schedule"
            return "ready_for_offline_review"

    def record_fixture_wake(self, scope, proof, fields, *, agenda_revision):
        """Only an offline review marker. Must never be consumed as approval."""
        if (not scope.profile_id.startswith("DEMO-") or not scope.cuit.startswith("00")
                or scope.email != "fixture@example.com"):
            raise ValueError("Solo se admite planificación ficticia.")
        ident, pin = self._id(scope), self._binding(scope, proof, fields)
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT binding,state FROM job WHERE id=?", (ident,)).fetchone()
            if (row != (pin,"scheduled") or type(agenda_revision) is not int
                    or self._agenda_revision(c, ident) != agenda_revision):
                return "reconcile_only"
            c.execute("CREATE TABLE IF NOT EXISTS fixture_wake(job TEXT, agenda INTEGER,"
                      "binding TEXT, PRIMARY KEY(job,agenda,binding))")
            changed = c.execute("INSERT OR IGNORE INTO fixture_wake VALUES (?,?,?)",
                                (ident,agenda_revision,pin)).rowcount
            return "offline_review_recorded" if changed else "offline_review_already_recorded"

    def tick(self, scope, proof, fields, mailbox, now, *, approved=None, existing_id=None,
             absence_reviewed=False, agenda_revision=1, _fixture_order=None):
        # The caller must obtain a current approval for this exact obligation
        # and permission to create a draft separately from fiscal review.
        if now.utcoffset() is None:
            raise ValueError("Reloj sin zona.")
        pin=self._binding(scope,proof,fields)
        if not approved or approved != pin:
            return "Bloqueado: falta autorización vigente para esta revisión"
        ident=self._id(scope)
        if _fixture_order is not None and (
                type(mailbox) is not FixtureMailbox or not scope.profile_id.startswith("DEMO-")
                or not scope.cuit.startswith("00") or scope.email != "fixture@example.com"
                or type(_fixture_order) is not FixtureDispatchOrder or not _fixture_order.card.startswith("DEMO-")
                or (_fixture_order.obligation,_fixture_order.approved_content,_fixture_order.agenda)
                != (ident,pin,agenda_revision)):
            return "Bloqueado: orden de prueba fuera de alcance"
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT binding,at,state FROM job WHERE id=?", (ident,)).fetchone()
            if not row or row[0]!=pin:
                return "Bloqueado: expediente no programado o fuera de alcance"
            if type(agenda_revision) is not int or self._agenda_revision(c, ident) != agenda_revision:
                return "Bloqueado: revisión de agenda reemplazada"
            if (_fixture_scope(scope)
                and c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fixture_batch_member'").fetchone()
                and c.execute("SELECT 1 FROM fixture_batch_member WHERE obligation=?", (ident,)).fetchone()):
                return "Bloqueado: obligación reservada por un lote"
            if now.astimezone(ART) < datetime.fromisoformat(row[1]):
                return "Programado"
            if _fixture_order is not None:
                try:
                    blocked = _fixture_gate(c,_fixture_order,now,proof)
                except (sqlite3.Error, ValueError, TypeError):
                    return "Bloqueado: verificación vigente no disponible"
                if blocked:
                    return blocked
                if row[2] != "scheduled":
                    # When the prior attempt is uncertain, replay can only
                    # reconcile a known ID or stop. Never authorize a new save.
                    absence_reviewed = False
            documents=dict(c.execute("SELECT kind,data FROM artifact WHERE job=?", (ident,)))
            # Fence the schedule before I/O. Restart may reconcile via the draft journal,
            # but cannot move the job after dispatch has been claimed.
            c.execute("UPDATE job SET state='dispatching' WHERE id=? AND state='scheduled'", (ident,))
        # Draft journal claims atomically across concurrent ticks and restarts.
        try:
            status=run(self.root/"fiscal-draft-journal.sqlite3",scope,proof,fields,documents,mailbox,
                       now.astimezone(ART).date(),existing_id=existing_id,
                       absence_reviewed=absence_reviewed,allow_submit=absence_reviewed)
        except ValueError:
            status="Revisión humana: expediente o vigencia no verificables"
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute("UPDATE job SET state=? WHERE id=? AND (state!='verified' OR ?='verified')",
                      ("verified" if status.startswith("Borrador verificado") else "review",ident,
                       "verified" if status.startswith("Borrador verificado") else "review"))
        return status
