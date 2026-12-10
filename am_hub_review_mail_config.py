"""Host-only manual digest configuration. No automatic delivery or startup network."""
from urllib.parse import urlsplit
from am_hub_tracking_mail import MailPolicy

OFF = 'Envíos a clientes apagados. Canal interno desactivado.'
INCOMPLETE = 'Envíos a clientes apagados. Falta configuración válida del canal interno.'
READY = 'Envíos a clientes apagados. Canal disponible sólo para prueba interna confirmada.'


def read_config(provider):
    if not callable(provider):
        return OFF, None
    try:
        raw = provider()
        if raw.get('mode', 'disabled') != 'internal-test':
            return OFF, None
        # External delivery cannot be enabled by configuration in this release.
        if raw.get('clients_enabled', False) is not False:
            return INCOMPLETE, None
        base = raw.get('portal_url', '')
        url = urlsplit(base)
        if (url.scheme != 'https' or url.hostname != 'amconsultora.streamlit.app'
                or url.username or url.password or url.port not in (None, 443)
                or url.path not in ('', '/') or url.query or url.fragment):
            return INCOMPLETE, None
        mapping = raw.get('recipients', {})
        if (not isinstance(mapping, dict) and not hasattr(mapping, 'items')):
            return INCOMPLETE, None
        mapping = dict(mapping)
        if not mapping or any(not isinstance(k, str) or not k or v != 'alanmoreno@amconsultora.ar' for k,v in mapping.items()):
            return INCOMPLETE, None
        user, password = raw.get('smtp_user'), raw.get('smtp_password')
        if not isinstance(user, str) or not user.strip() or not isinstance(password, str) or not password:
            return INCOMPLETE, None
        return READY, dict(base=base, mapping=mapping, transport={
            'AMHUB_TRACKING_CREDENTIAL_PURPOSE':'amhub-exclusive',
            'AMHUB_TRACKING_MAIL_FROM':'avisos@amconsultora.ar',
            'AMHUB_TRACKING_TRANSPORT':'zeptomail-smtp',
            'AMHUB_TRACKING_SMTP_HOST':'smtp.zeptomail.com',
            'AMHUB_TRACKING_SMTP_PORT':'465',
            'AMHUB_TRACKING_SMTP_USER':user,
            'AMHUB_TRACKING_SMTP_PASSWORD':password})
    except Exception:
        return INCOMPLETE, None


def configure(repo, active_users, provider, *, allow_internal_delivery=False):
    repo.tracking_mail = None
    # Release gate: production host does not opt in. Do not even read SMTP secrets.
    if allow_internal_delivery is not True:
        repo.review_mail_status = OFF
        return OFF
    status, config = read_config(provider)
    repo.review_mail_status = status
    if config is None:
        return status
    def current():
        _, value = read_config(provider)
        # Reconfiguration invalidates a prepared operation; no silent recipient swap.
        return value if value == config else None
    def resolve(conn, client):
        from am_hub_review_contact import resolve_contact
        value = current()
        return resolve_contact(repo, conn, active_users, value['mapping']) if value else []
    def send(payload, key):
        from am_hub_zoho_review_transport import send_zoho
        value = current()
        if value is None:
            raise PermissionError('Canal interno revocado.')
        return send_zoho(payload, key, value['transport'])
    repo.tracking_mail = MailPolicy(resolve, send, config['base'],
        frozenset({'alanmoreno@amconsultora.ar'}), enabled=True, ready=lambda:current() is not None)
    return status
