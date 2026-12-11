"""Client decisions on a shared tracking review, never calendar publication."""
from am_hub_editorial import Conflict, now
from sqlalchemy.exc import SQLAlchemyError

ACTIONS = {'Devolución': None, 'Pedir cambios': 'Cambios solicitados', 'Autorizar': 'Autorizado'}


def authorize(repo):
    check = getattr(repo, 'tracking_actor_check', None)
    try:
        active = callable(check) and check() is True
    except Exception:
        active = False
    if (repo.access.role != 'cliente' or not repo.access.name
            or repo.client not in repo.access.clients or not active):
        raise PermissionError('Se requiere una cuenta cliente activa con acceso vigente.')


def review_tracking(repo, ident, expected, action, note=''):
    authorize(repo)
    if action not in ACTIONS or not isinstance(note, str):
        raise ValueError('Elegí una acción de revisión válida.')
    note = note.strip()
    if len(note) > 2000 or (action != 'Autorizar' and not note):
        raise ValueError('Escribí una devolución de hasta 2.000 caracteres.')
    with repo.engine.begin() as conn:
        rev, doc = repo._read(conn, 'tracking', ident)
        shared = (doc or {}).get('shared')
        if rev != expected or not shared or shared.get('state') != 'En revisión':
            raise Conflict('La revisión cambió o ya fue respondida. Volvé a abrir la tarjeta.')
        version = doc.get('review_version') or shared.get('updated')
        if not version:
            raise Conflict('No se pudo identificar la versión compartida.')
        event = dict(actor=repo.access.name, at=now().isoformat(), version=version,
                     revision=rev, action=action, note=note)
        doc.setdefault('review_history', []).append(event)
        target = ACTIONS[action]
        if target:
            doc['review_decision'] = dict(event, previous_state=shared['state'])
            doc['shared'] = dict(shared, state=target)
        authorize(repo)
        # CAS and history commit together. Draft/resources/Calendar remain untouched.
        repo._save(conn, 'tracking', ident, rev, doc)


def render_feedback(st, repo, row, scope):
    if repo.access.role == 'cliente' and row['state'] == 'En revisión':
        key = f"review_{scope}_{repo.client}_{repo.access.name}_{row['id']}_{row['revision']}"
        with st.form(key):
            note = st.text_area('Devolución', max_chars=2000, height=140,
                                help='Indicá los cambios que necesitás o autorizá esta versión.')
            comment = st.form_submit_button('Registrar devolución')
            changes = st.form_submit_button('Pedir cambios')
            approve = st.form_submit_button('Autorizar')
        action = 'Devolución' if comment else 'Pedir cambios' if changes else 'Autorizar' if approve else None
        if action:
            try:
                review_tracking(repo, row['id'], row['revision'], action, note)
            except (ValueError, PermissionError) as exc:
                st.warning(str(exc))
            except SQLAlchemyError:
                st.warning("No se pudo confirmar la devolución. Volvé a abrir la tarjeta antes de intentar otra vez.")
            else:
                st.rerun()
    history = row.get('review_history', [])
    if history:
        st.caption('Historial de revisión del cliente')
        for event in reversed(history):
            st.text(f"{event['at']} · {event['actor']} · Versión {event['version']} · {event['action']}")
            if event.get('note'):
                st.text(event['note'])
