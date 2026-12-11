"""Host-only Méndez → Alan pilot. Not wired into production; disabled by default.

Providers are trusted server capabilities, never request JSON or widget values.
No secret is accepted here; the transport callback owns its secure configuration.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from am_hub_tracking_mail import MailPolicy, Recipient
from am_hub_review_digest import authorize_read, SENDER, SUBJECT

CLIENT = 'Estudio Méndez & Asociados'
ADDRESS = 'alanmoreno@amconsultora.ar'
OFF = 'Prueba interna apagada. No se habilitaron correos a clientes.'
READY = 'Prueba interna Méndez → Alan. No usa ni modifica el contacto del cliente.'

@dataclass(frozen=True)
class PilotBinding:
    actor: str
    authorization_id: str
    expires_at: datetime

@dataclass(frozen=True)
class PilotTransport:
    # Host-owned capability, no caller-provided URL/credential/recipient.
    send: object
    ready: object


def configure_pilot(repo, binding_provider=None, transport=None, *, enabled=False):
    repo.tracking_mail = None
    repo.review_mail_status = OFF
    if enabled is not True or repo.client != CLIENT:
        return OFF
    if not callable(binding_provider) or not isinstance(transport, PilotTransport):
        return OFF
    if not callable(transport.send) or not callable(transport.ready):
        return OFF
    def binding():
        try:
            authorize_read(repo)
            value = binding_provider()
            if (not isinstance(value, PilotBinding) or value.actor != repo.access.name
                    or not value.actor or not value.authorization_id
                    or value.expires_at.tzinfo is None
                    or value.expires_at <= datetime.now(timezone.utc)
                    or repo.client != CLIENT or transport.ready() is not True):
                return None
            return value
        except Exception:
            return None
    initial = binding()
    if initial is None:
        return OFF
    def current():
        return binding() == initial
    def resolve(conn, client):
        if client != CLIENT or not current():
            return []
        # A distinct internal test identity, NOT a client account or ficha override.
        return [Recipient('internal-pilot:'+initial.authorization_id, ADDRESS, CLIENT, True, True, 'Alan')]
    def send(payload, key):
        if (not current() or payload.get('to') != ADDRESS
                or payload.get('sender') != SENDER or payload.get('subject') != SUBJECT
                or payload.get('recipient_subject') != 'internal-pilot:'+initial.authorization_id):
            raise PermissionError('Prueba interna revocada o destinatario inválido.')
        return transport.send(payload, key)
    repo.tracking_mail = MailPolicy(resolve, send, 'https://amconsultora.streamlit.app',
                                   frozenset({ADDRESS}), enabled=True, ready=current)
    repo.review_mail_status = READY
    return READY
