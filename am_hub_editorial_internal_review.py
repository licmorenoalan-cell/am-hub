"""Opt-in internal editorial review for one account; no external side effects."""
from dataclasses import dataclass

from am_hub_editorial import ASSETS, MEDIA_TYPES, Conflict, _scope, valid_url
from sqlalchemy import select

REQUESTED = "En revisión interna"
CHANGES = "Cambios internos solicitados"
READY = "Lista para compartir"


def identity(value):
    return str(value or "").strip().casefold()


@dataclass(frozen=True)
class Policy:
    reviewer: str
    editor: str
    live_check: object

    def can_review(self, actor):
        return bool(self.reviewer and identity(actor) == identity(self.reviewer) and self.live_check("review"))

    def can_edit(self, actor):
        return bool(self.editor and identity(actor) == identity(self.editor) and self.live_check("edit"))


def policy_for(repo):
    return getattr(repo, "internal_review_policy", None)


def can_handoff(repo):
    policy = policy_for(repo)
    return bool(repo.access.role == "staff" and (not policy or policy.can_review(repo.access.name)))


def can_edit_piece(repo):
    policy = policy_for(repo)
    return bool(repo.access.role == "staff" and (
        not policy or policy.can_edit(repo.access.name) or policy.can_review(repo.access.name)
    ))


def ready_to_share(repo, piece):
    policy = policy_for(repo)
    return can_handoff(repo) and piece["state"] == "Borrador" and (
        not policy or piece.get("internal_review", {}).get("status") == READY
    )


def requires_portal_approval(piece):
    # On already-reviewed new versions preserve the stricter rule even if configuration changes.
    return bool(piece.get("shared") and piece.get("internal_review", {}).get("status") == READY)


def _clean(text, label, max_length, *, required=True):
    value = str(text or "").strip()
    if len(value) > max_length or (required and not value):
        raise ValueError(f"Completá {label} (hasta {max_length} caracteres).")
    return value


def _load(repo, conn, ident, expected, *, action):
    repo._staff()
    policy = policy_for(repo)
    if not policy or not action(policy, repo.access.name):
        raise PermissionError("No tenés permiso para esta etapa interna.")
    rev, doc = repo._read(conn, "piece", ident)
    if not doc or not expected or expected != rev:
        raise Conflict("La pieza cambió. Volvé a abrir la versión vigente.")
    piece = doc["versions"][-1]
    if piece["state"] != "Borrador" or piece.get("shared"):
        raise ValueError("Solo se revisan internamente borradores no compartidos.")
    return rev, doc, piece


def set_brief(repo, ident, expected, brief):
    brief = _clean(brief, "el briefing", 4000)
    with repo.engine.begin() as conn:
        rev, doc, piece = _load(repo, conn, ident, expected, action=Policy.can_review)
        if doc.get("briefing") == brief:
            return
        doc["briefing"] = brief
        # Altering the brief after submission requires checking the current version again.
        piece.pop("internal_review", None)
        doc["history"].append(repo._event(piece["number"], "Briefing interno actualizado"))
        repo._save(conn, "piece", ident, rev, doc)


def fixed_asset(repo, conn, ident, piece):
    number = piece["number"]
    if piece.get("asset") != number:
        return False
    return conn.execute(select(ASSETS.c.mime).where(
        _scope(ASSETS, repo.client, piece=ident, version=number)
    )).scalar() in MEDIA_TYPES


def review_material_ready(repo, conn, ident, piece):
    if fixed_asset(repo, conn, ident, piece):
        return True
    if (piece.get("channel"), piece.get("format")) != ("Web", "Novedad"):
        return False
    if piece.get("url") and valid_url(piece["url"]):
        return True
    from am_hub_editorial_review_documents import PDF
    return any(conn.execute(select(ASSETS.c.mime).where(
        _scope(ASSETS, repo.client, piece=item["id"], version=1)
    )).scalar() == PDF for item in piece.get("review_documents", ()))


def _require_review_material(repo, conn, ident, piece):
    if piece["format"] != "Story" and not str(piece["copy"]).strip():
        raise ValueError("Cargá el copy de esta versión antes de solicitar revisión.")
    if not review_material_ready(repo, conn, ident, piece):
        if (piece["channel"], piece["format"]) == ("Web", "Novedad"):
            raise ValueError("Adjuntá el PDF o la creatividad de esta versión, o cargá un enlace HTTPS.")
        raise ValueError("Adjuntá el PNG, JPG, MP4 o MOV final de esta versión, no un archivo anterior.")


def approve_draft_as_reviewer(repo, ident, expected):
    """The assigned reviewer may explicitly approve a complete unsubmitted draft.

    This is an internal decision only. A separate transition must share it with
    the client; neither client approval nor scheduling is granted. Existing
    editor submissions and change requests still use the normal review flow.
    """
    with repo.engine.begin() as conn:
        rev, doc, piece = _load(repo, conn, ident, expected, action=Policy.can_review)
        if piece.get("internal_review", {}).get("status") is not None:
            raise Conflict("Esta versión ya tiene una revisión interna. Usá el circuito vigente.")
        _require_review_material(repo, conn, ident, piece)
        stamp = repo._event(piece["number"], READY)
        piece["internal_review"] = dict(status=READY, actor=stamp["actor"], at=stamp["at"], note="")
        doc["history"].append(stamp)
        repo._save(conn, "piece", ident, rev, doc)


def request(repo, ident, expected):
    with repo.engine.begin() as conn:
        rev, doc, piece = _load(repo, conn, ident, expected, action=Policy.can_edit)
        if not doc.get("briefing"):
            raise ValueError("Primero se necesita el briefing de esta pieza.")
        _require_review_material(repo, conn, ident, piece)
        if piece.get("internal_review", {}).get("status") not in (None, CHANGES):
            raise Conflict("Esta versión ya fue presentada a revisión interna.")
        stamp = repo._event(piece["number"], REQUESTED)
        piece["internal_review"] = dict(status=REQUESTED, actor=stamp["actor"], at=stamp["at"])
        doc["history"].append(stamp)
        repo._save(conn, "piece", ident, rev, doc)


def decide(repo, ident, expected, *, approve, note=""):
    note = _clean(note, "el motivo", 2000, required=not approve)
    with repo.engine.begin() as conn:
        rev, doc, piece = _load(repo, conn, ident, expected, action=Policy.can_review)
        if piece.get("internal_review", {}).get("status") != REQUESTED:
            raise Conflict("La versión vigente todavía no está en revisión interna.")
        state = READY if approve else CHANGES
        stamp = repo._event(piece["number"], state, note)
        piece["internal_review"] = dict(status=state, actor=stamp["actor"], at=stamp["at"], note=note)
        doc["history"].append(stamp)
        repo._save(conn, "piece", ident, rev, doc)
