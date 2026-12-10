"""Shared mail policy/projection; automatic per-card enqueue/dispatch retired."""
from dataclasses import dataclass
from hashlib import sha256
from html import escape
from urllib.parse import urlencode, urlsplit
from uuid import uuid5, NAMESPACE_URL
import re

from am_hub_editorial import Conflict, now


@dataclass(frozen=True)
class Recipient:
    subject: str
    email: str
    client: str
    active: bool
    authorized: bool


@dataclass(frozen=True)
class MailPolicy:
    recipients: object  # host callback(conn, client), not caller data
    sender: object  # host transport(message, idempotency_key)
    base_url: str
    internal_allowlist: frozenset
    enabled: bool = False
    loopback_trial: bool = False
    # External delivery is deliberately unsupported in this release.


def recipients(policy, conn, client):
    result = {}
    for r in policy.recipients(conn, client):
        if not isinstance(r, Recipient) or not r.active or not r.authorized or r.client != client:
            continue
        address = r.email.strip().lower()
        if (not r.subject or not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', address)
                or address not in policy.internal_allowlist):
            continue
        result.setdefault(address, r.subject)
    return result


def message(public, recipient, url):
    # Only a projection of the client-shared snapshot, never resources/internal notes.
    fields = [('Título', public['title']), ('Descripción compartida', public.get('description', '')),
              ('Estado', 'En revisión'), ('Actualización visible', public.get('step', '')),
              ('Acción esperada', public.get('request_text', ''))]
    body = ''.join('<p><strong>'+escape(k)+'</strong><br>'+escape(v).replace('\n','<br>')+'</p>'
                   for k,v in fields if v)
    return dict(to=recipient, subject='AM Hub: actualización para revisar',
                html=body+'<p><a href="'+escape(url, quote=True)+'">Ver y responder en AM Hub</a></p>')


def enqueue(*args, **kwargs):
    raise RuntimeError('Avisos automáticos retirados; usar resumen manual.')


def dispatch(*args, **kwargs):
    # Never drain historical per-card queues, including explicit retries.
    return None


def client_destination(params, client):
    """Routing hint only. Normal authenticated repo and shared-row checks still apply."""
    card = params.get('tracking_card', '')
    if params.get('tracking_client') != client or not re.fullmatch(r'trk-[a-f0-9]{32}', card):
        return None
    return card


def configure_tracking_mail(repo, active_users):
    """Optional host setup. Off by default; only the approved internal mailbox.

    Explicit recipient mapping is necessary: usernames are not email addresses,
    and fiscal contact fields are NOT an editorial permission source.
    """
    import os
    if os.environ.get('AMHUB_TRACKING_MAIL_MODE') != 'internal-test':
        return
    import json
    mapping = json.loads(os.environ.get('AMHUB_TRACKING_MAIL_RECIPIENTS', '{}'))
    allowed = frozenset({'alanmoreno@amconsultora.ar'})
    def resolve(conn, client):
        from am_hub_review_contact import resolve_contact
        return resolve_contact(repo, conn, active_users, mapping)
    def send(payload, key):
        from am_hub_zoho_review_transport import send_zoho
        return send_zoho(payload, key, os.environ)
    repo.tracking_mail = MailPolicy(resolve, send, os.environ['AMHUB_TRACKING_PORTAL_URL'], allowed, True)
