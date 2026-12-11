"""Private review-contact configuration; never an access grant."""
import re
from am_hub_editorial import Conflict
from am_hub_tracking_mail import Recipient


def email(value):
    value = value.strip().lower()
    if value and (len(value) > 254 or not re.fullmatch(r'[A-Za-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', value)):
        raise ValueError('Ingresá un único correo válido, sin nombres ni separadores.')
    return value


def candidates(repo, users):
    repo._staff()
    return {u: p for u,p in users().items()
            if p.get('role') == 'cliente' and p.get('cliente') == repo.client}


def read_contact(repo):
    repo._staff()
    with repo.engine.connect() as conn:
        return repo._read(conn, 'review_contact', 'primary')


def save_contact(repo, address, subject, expected, users):
    repo._staff()
    address = email(address)
    if subject and subject not in candidates(repo, users):
        raise PermissionError('La cuenta ya no tiene acceso activo a este cliente.')
    with repo.engine.begin() as conn:
        revision, old = repo._read(conn, 'review_contact', 'primary')
        if revision != expected:
            raise Conflict('La ficha cambió. Volvé a abrirla.')
        repo._save(conn, 'review_contact', 'primary', revision,
                   dict(email=address, subject=subject if address else '', actor=repo.access.name))


def resolve_contact(repo, conn, users, verified_addresses):
    """verified_addresses is host evidence, never a field editable in the ficha."""
    repo._staff()
    _, doc = repo._read(conn, 'review_contact', 'primary')
    if not doc or not doc.get('email'):
        return []
    subject = doc.get('subject', '')
    active = candidates(repo, users)
    if subject not in active:
        return []
    if verified_addresses.get(subject) != doc['email']:
        return []
    return [Recipient(subject, doc['email'], repo.client, True, True, active[subject].get('name', ''))]


def render_contact(st, repo, users, verified_addresses):
    repo._staff()
    revision, doc = read_contact(repo)
    doc = doc or {}
    active = candidates(repo, users)
    options = [''] + sorted(active)
    selected = doc.get('subject', '')
    key = 'review_contact_' + repo.client + '_' + repo.access.name + '_' + str(revision)
    st.caption('Opcional. No concede acceso ni envía avisos anteriores. Sólo se usa una cuenta activa vinculada de este cliente.')
    with st.form(key):
        address = st.text_input('Correo para avisos de revisión', value=doc.get('email', ''))
        subject = st.selectbox('Cuenta con acceso vigente', options,
                               index=options.index(selected) if selected in options else 0,
                               format_func=lambda x: x or 'Sin vincular')
        save = st.form_submit_button('Guardar correo de revisión')
    if save:
        try:
            save_contact(repo, address, subject, revision, users)
        except (ValueError, PermissionError, Conflict) as exc:
            st.error(str(exc))
        else:
            st.success('Correo guardado. No se enviaron mensajes ni se cambiaron accesos.')
            st.rerun()
    if doc.get('email'):
        with repo.engine.connect() as conn:
            linked = resolve_contact(repo, conn, users, verified_addresses)
        if linked:
            st.info('Cuenta vinculada. El envío depende del canal institucional habilitado; los envíos externos siguen desactivados.')
        else:
            st.warning('Falta vincular este correo a una cuenta activa con acceso al cliente. No se enviarán avisos.')
