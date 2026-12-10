"""Transactional tracking notices. No credentials, recipients or transport defaults.

The host installs a MailPolicy on the repository. Until then sharing still works,
but no delivery is possible. No scanning of already-shared cards/backfill.
"""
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


def enqueue(repo, conn, ident, version, doc):
    """Runs in the share transaction, exactly once per explicit version."""
    policy = getattr(repo, 'tracking_mail', None)
    event = str(uuid5(NAMESPACE_URL, f'{repo.client}/{ident}/{version}'))
    draft = doc['shared']
    # Content-request description is shown by the client renderer only once accepted.
    proposal = draft.get('content_request') or {}
    description = proposal.get('detail', '')
    public = {k: str(draft.get(k) or '') for k in ('title', 'step', 'request_text')}
    public['description'] = description
    notice = dict(task=ident, version=version, actor=repo.access.name, at=now().isoformat(),
                  public=public, deliveries={}, status='disabled')
    if isinstance(policy, MailPolicy) and policy.enabled:
        try:
            parsed = urlsplit(policy.base_url)
            if ((parsed.scheme != 'https' and not (policy.loopback_trial and parsed.scheme == 'http' and parsed.hostname == '127.0.0.1'))
                    or not parsed.netloc or parsed.query or parsed.fragment or parsed.username):
                raise ValueError('Invalid authenticated portal origin')
            notice['url'] = policy.base_url.rstrip('/')+'/?'+urlencode({'tracking_client':repo.client,'tracking_card':ident})
            notice['deliveries'] = {address:dict(subject=subject, status='pending')
                                    for address,subject in recipients(policy,conn,repo.client).items()}
            notice['status'] = 'queued' if notice['deliveries'] else 'no_authorized_internal_recipient'
        except Exception:
            # Provider failure cannot lose or roll back the shared version; no PII/error text.
            notice['status'] = 'configuration_unavailable'
    repo._save(conn, 'tracking_mail', event, 0, notice)
    return event


def dispatch(repo, event):
    """Only explicit queued event, never list/backfill. At most one transport attempt.

    A durable `sending` claim prevents duplicate delivery after response loss/crash.
    Uncertain attempts are held for provider reconciliation, never blindly resent.
    Mail errors cannot escape to the successful sharing action.
    """
    policy = getattr(repo, 'tracking_mail', None)
    if not isinstance(policy, MailPolicy) or not policy.enabled:
        return
    try:
        repo._staff()
        with repo.engine.connect() as conn:
            _, notice = repo._read(conn, 'tracking_mail', event)
        if not notice or notice['status'] != 'queued':
            return
        for address in notice['deliveries']:
            try:
                with repo.engine.begin() as conn:
                    rev, current = repo._read(conn, 'tracking_mail', event)
                    delivery = current['deliveries'][address]
                    if delivery['status'] != 'pending':
                        continue
                    allowed = recipients(policy, conn, repo.client)
                    if allowed.get(address) != delivery['subject']:
                        delivery['status'] = 'revoked'
                        repo._save(conn, 'tracking_mail', event, rev, current)
                        continue
                    delivery['status'] = 'sending'
                    repo._save(conn, 'tracking_mail', event, rev, current)
                key = sha256((repo.client+'|'+event+'|'+address).encode()).hexdigest()
                try:
                    receipt = policy.sender(message(current['public'], address, current['url']), key)
                    status = 'sent' if receipt else 'uncertain'
                except Exception:
                    status = 'uncertain'
                with repo.engine.begin() as conn:
                    rev, current = repo._read(conn, 'tracking_mail', event)
                    current['deliveries'][address]['status'] = status
                    repo._save(conn, 'tracking_mail', event, rev, current)
            except Exception:
                # Includes CAS conflict: losing dispatcher does not call transport.
                continue
    except Exception:
        return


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
    import smtplib
    import ssl
    from email.message import EmailMessage
    mapping = json.loads(os.environ.get('AMHUB_TRACKING_MAIL_RECIPIENTS', '{}'))
    allowed = frozenset({'contabilidad@amconsultora.ar'})
    def resolve(conn, client):
        return [Recipient(user, address, profile['cliente'], True, True)
                for user, profile in active_users().items()
                if profile.get('role') == 'cliente' and profile.get('cliente') == client
                for address in [mapping.get(user, '')] if address in allowed]
    def send(payload, key):
        # Standard submission transport, only after explicit test configuration.
        # No automatic retries after SMTP acceptance/unknown response.
        msg = EmailMessage()
        msg['From'] = os.environ['AMHUB_TRACKING_MAIL_FROM']
        msg['To'] = payload['to']
        msg['Subject'] = payload['subject']
        msg['Message-ID'] = '<'+key+'@am-hub.internal>'
        msg.set_content('Hay una actualización compartida en AM Hub. Abrí la versión HTML para acceder.')
        msg.add_alternative(payload['html'], subtype='html')
        with smtplib.SMTP_SSL(os.environ['AMHUB_TRACKING_SMTP_HOST'],
                              int(os.environ.get('AMHUB_TRACKING_SMTP_PORT', '465')),
                              context=ssl.create_default_context(), timeout=20) as smtp:
            smtp.login(os.environ['AMHUB_TRACKING_SMTP_USER'], os.environ['AMHUB_TRACKING_SMTP_PASSWORD'])
            if smtp.send_message(msg):
                raise RuntimeError('Delivery not confirmed')
        return key
    repo.tracking_mail = MailPolicy(resolve, send, os.environ['AMHUB_TRACKING_PORTAL_URL'], allowed, True)
