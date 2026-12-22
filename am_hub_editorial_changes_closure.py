"""Explicit internal closure of applied changes; never a client approval."""
from am_hub_editorial import Conflict, now
from am_hub_editorial_weekly import can_manage_calendar
from am_hub_editorial_internal_review import requires_portal_approval

STATE = "Aprobada con cambios"
EVENT = "Cierre interno por cambios aplicados"


def eligible(piece):
    if requires_portal_approval(piece):
        return False
    return bool(piece.get("shared") and piece.get("state") in ("Enviado", "Cambios solicitados"))


def register(repo, ident, expected, version, *, reason, confirmed=False):
    def authorize():
        if not can_manage_calendar(repo):
            raise PermissionError("Solo administración autorizada puede cerrar cambios aplicados.")
    authorize()
    if confirmed is not True or not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise ValueError("Indicá el motivo (hasta 2.000 caracteres) y confirmá esta versión.")
    with repo.engine.begin() as conn:
        revision, doc = repo._read(conn, "piece", ident)
        if not doc or not expected or revision != expected:
            raise Conflict("La pieza cambió. Volvé a abrirla y verificá su versión.")
        piece = doc["versions"][-1]
        if piece["number"] != version or not eligible(piece):
            raise Conflict("Solo se cierran cambios de la versión vigente compartida pendiente de revisión.")
        authorize()
        stamp = now().isoformat(timespec="seconds")
        piece.update(state=STATE, approved=True, approved_at=stamp,
                     internal_closure=dict(actor=repo.access.name, at=stamp, version=version, reason=reason.strip()))
        event = repo._event(version, EVENT, reason.strip())
        event["at"] = stamp
        doc["history"].append(event)
        repo._save(conn, "piece", ident, revision, doc)


def form(repo, piece, ui, attempt):
    if not can_manage_calendar(repo) or not eligible(piece):
        return
    with ui.expander("Cerrar cambios aplicados"):
        ui.caption(f"Solo esta pieza · v{piece['number']}. Cierre interno: no registra un nuevo OK del cliente ni publica en redes.")
        with ui.form(f"changes_closure_{repo.client}_{piece['id']}_{piece['revision']}"):
            reason = ui.text_area("Motivo del cierre", max_chars=2000,
                                  help="Visible para equipo y cliente. No incluir notas privadas.")
            confirmed = ui.checkbox("Confirmo que los cambios están aplicados en esta versión.")
            if ui.form_submit_button("Marcar Aprobada con cambios"):
                attempt(lambda: register(repo, piece['id'], piece['revision'], piece['number'],
                                         reason=reason, confirmed=confirmed))
