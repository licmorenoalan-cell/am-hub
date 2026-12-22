"""Explicit administrative record of an externally verified approval; no impersonation."""
from datetime import date
from am_hub_editorial import Conflict, now
from am_hub_editorial_weekly import can_manage_calendar
from am_hub_editorial_internal_review import requires_portal_approval


def eligible(piece):
    if requires_portal_approval(piece):
        return False
    return bool(piece.get('shared') and piece.get('state') == 'Enviado'
                and piece.get('channel') == 'Instagram' and piece.get('format') == 'Feed')


def register(repo, ident, expected, version, *, approved_on, source, reference, confirmed=False):
    def authorize():
        if not can_manage_calendar(repo):
            raise PermissionError('Solo administración general puede registrar una aprobación externa.')
    authorize()
    if not confirmed:
        raise ValueError('Confirmá que la evidencia corresponde exactamente a esta versión.')
    if type(approved_on) is not date or approved_on > now().date():
        raise ValueError('Indicá la fecha real del visto bueno, no futura.')
    if source != 'WhatsApp' or not isinstance(reference, str) or not reference.strip() or len(reference) > 1000:
        raise ValueError('Indicá WhatsApp y una referencia verificable de hasta 1.000 caracteres.')
    with repo.engine.begin() as conn:
        revision, doc = repo._read(conn, 'piece', ident)
        if not doc or not expected or revision != expected:
            raise Conflict('La pieza cambió. Volvé a abrirla y verificá su versión.')
        piece = doc['versions'][-1]
        if piece['number'] != version or not eligible(piece):
            raise Conflict('Solo se registra la versión vigente compartida de Instagram Feed pendiente de autorizar.')
        authorize()  # Revalidate current host identity/scope immediately before writing.
        stamp = now().isoformat(timespec='seconds')
        external = dict(source=source, approved_on=approved_on.isoformat(),
                        reference=reference.strip(), recorded_by=repo.access.name, recorded_at=stamp)
        piece.update(state='Aprobado', approved=True, approved_at=stamp, external_approval=external)
        event = repo._event(version, 'Aprobación externa registrada')
        event.update(at=stamp, external_approval=external)
        doc['history'].append(event)
        repo._save(conn, 'piece', ident, revision, doc)
    return external


def form(repo, piece, ui, attempt):
    if not can_manage_calendar(repo) or not eligible(piece):
        return
    with ui.expander('Registrar aprobación externa'):
        ui.caption(f"Solo esta pieza · v{piece['number']}. No es una acción realizada por el cliente.")
        with ui.form(f"external_approval_{repo.client}_{piece['id']}_{piece['revision']}"):
            day = ui.date_input('Fecha del visto bueno', value=None, max_value=now().date())
            ui.caption('Fuente: WhatsApp. Referencia visible en el historial del equipo y del cliente; no incluir datos privados.')
            reference = ui.text_area('Referencia de la aprobación', max_chars=1000)
            confirmed = ui.checkbox('Verifiqué que el visto bueno incluye exactamente esta pieza y esta versión, sin cambios pendientes.')
            if ui.form_submit_button('Registrar aprobación externa'):
                attempt(lambda: register(repo, piece['id'], piece['revision'], piece['number'],
                       approved_on=day, source='WhatsApp', reference=reference, confirmed=confirmed))
