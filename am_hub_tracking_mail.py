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
    ready: object = None  # trusted host check, revalidated before claim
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
    links=public.get('links', [])
    if links:
        body += '<p><strong>Enlaces compartidos</strong></p><ul>'+''.join(
            '<li><a href="'+escape(link['url'],quote=True)+'">'+escape(link['label'])+'</a>'+
            (' (vista de lectura)' if link['view_only'] else '')+'</li>' for link in links)+'</ul>'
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


def configure_tracking_mail(repo, active_users, config_provider=None):
    """Fail closed; host injects its secure configuration provider, never UI input."""
    from am_hub_review_mail_config import configure
    return configure(repo, active_users, config_provider)
