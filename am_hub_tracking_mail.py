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
    name: str = ""  # supplied only by the verified host recipient resolver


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


def recipient_details(policy, conn, client):
    result = {}
    for r in policy.recipients(conn, client):
        if not isinstance(r, Recipient) or not r.active or not r.authorized or r.client != client:
            continue
        address = r.email.strip().lower()
        if (not r.subject or not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', address)
                or address not in policy.internal_allowlist):
            continue
        if address in result and result[address] != r:
            raise PermissionError('Destinatario ambiguo; verificá la ficha.')
        result.setdefault(address, r)
    return result


def recipients(policy, conn, client):
    return {address: r.subject for address, r in recipient_details(policy, conn, client).items()}

def brief_description(value, limit=280):
    """Plain shared text only; whitespace-normalized and visibly truncated."""
    value = ' '.join(str(value or '').split())
    if len(value) <= limit:
        return value
    prefix = value[:limit - 1]
    if ' ' in prefix:
        prefix = prefix.rsplit(' ', 1)[0]
    return prefix.rstrip() + '…'


def message(public, recipient, url):
    # Caller supplies only the approved projection of the client-shared snapshot.
    title = str(public['title'])
    description = brief_description(public.get('description', ''))
    body = '<section><h2>' + escape(title) + '</h2>'
    plain = [title]
    if description:
        body += '<p>' + escape(description) + '</p>'
        plain.append(description)
    links = public.get('links', [])
    if links:
        body += '<ul>' + ''.join(
            '<li><a href="' + escape(link['url'], quote=True) + '">' +
            escape(link['label']) + '</a></li>' for link in links) + '</ul>'
        plain.extend(link['label'] + ': ' + link['url'] for link in links)
    return dict(to=recipient, subject='AM Hub: actualización para revisar',
                html=body + '</section>', text='\n'.join(plain))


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


def configure_tracking_mail(repo, active_users, config_provider=None, *,
                            allow_internal_pilot=False, pilot_binding_provider=None,
                            pilot_transport=None):
    """Fail closed; host injects its secure configuration provider, never UI input."""
    if allow_internal_pilot is True:
        from am_hub_review_pilot import configure_pilot
        return configure_pilot(repo, pilot_binding_provider, pilot_transport, enabled=True)
    from am_hub_review_mail_config import configure
    return configure(repo, active_users, config_provider)
