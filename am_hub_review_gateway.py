"""Bounded WSGI entry point. No default identity, DB configuration or transport.

Only the trusted deployment constructs the callbacks. HTTP callers provide references,
never a principal, database URL, recipient or message body. Not mounted by app.py.
"""
import json
import re
from copy import copy
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from uuid import UUID
from am_hub_editorial import Conflict, now
from am_hub_review_digest import authorize, build, choices, confirm, fingerprint



@dataclass(frozen=True)
class Operator:
    subject: str
    expires: datetime


class ReviewGateway:
    def __init__(self, authenticate=None, permitted=None, repository=None):
        self.authenticate = authenticate
        self.permitted = permitted
        self.repository = repository

    def _context(self, authorization, client_id, action):
        if not all(callable(p) for p in (self.authenticate, self.permitted, self.repository)):
            raise PermissionError('Operador no configurado.')
        # The opaque credential goes only to the host's verifier, never into storage/logs.
        actor = self.authenticate(authorization)
        if (not isinstance(actor, Operator) or not isinstance(actor.subject, str) or not actor.subject or
                not isinstance(actor.expires, datetime) or actor.expires.tzinfo is None or actor.expires <= now()):
            raise PermissionError('Identidad no vigente.')
        if not isinstance(client_id, str) or str(UUID(client_id)) != client_id:
            raise ValueError('Se requiere ID canónico de cliente.')
        if self.permitted(actor.subject, client_id, action) is not True:
            raise PermissionError('Operación fuera de alcance.')
        # Registry must resolve exactly one stable client ID to its canonical DB partition.
        repo = self.repository(actor.subject, client_id)
        if repo is None or repo.access.name != actor.subject:
            raise PermissionError('Vínculo de operador/cliente no verificado.')
        repo = copy(repo)
        existing_check = getattr(repo, 'review_actor_check', None)
        def still_authorized():
            current = self.authenticate(authorization)
            return (isinstance(current, Operator) and current.subject == actor.subject and
                    isinstance(current.expires, datetime) and current.expires.tzinfo is not None and
                    current.expires > now() and actor.expires > now() and
                    self.permitted(actor.subject, client_id, action) is True and
                    callable(existing_check) and existing_check())
        repo.review_actor_check = still_authorized
        authorize(repo)
        return actor, repo

    @staticmethod
    def _response(ident, doc):
        p = doc['payload']
        return dict(preview_id=ident, client_id=doc['host_client_id'],
                    expires=doc['expires'], status=doc['status'],
                    fingerprint=fingerprint(p), preview=p)

    def preview(self, authorization, client_id, request_id):
        actor, repo = self._context(authorization, client_id, 'review.preview')
        if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,80}', request_id):
            raise ValueError('Clave idempotente inválida.')
        ident = str(UUID(hex=sha256(json.dumps([actor.subject, client_id, request_id]).encode()).hexdigest()[:32]))
        with repo.engine.begin() as conn:
            _, old = repo._read(conn, 'review_digest', ident)
            if old:
                if old.get('host_client_id') != client_id or old['actor'] != actor.subject:
                    raise PermissionError('Vista previa ajena.')
                if old['status'] != 'preview' or datetime.fromisoformat(old['expires']) <= now():
                    raise Conflict('Operación ya reclamada o vencida. Consultá su resultado.')
                if build(repo, conn, old['selection']) != old['payload']:
                    raise Conflict('Vista previa cambió; usá una solicitud nueva.')
                return self._response(ident, old)
            # Same service and client visibility as Seguimiento. Already claimed versions
            # are excluded; old automatic queues are never inspected or dispatched.
            selection = sorted((i, v) for i, v, title, status in choices(repo) if not status)
            payload = build(repo, conn, selection)  # empty/ambiguous contacts fail closed
            doc = dict(actor=actor.subject, host_client_id=client_id, selection=selection,
                       payload=payload, status='preview',
                       expires=(now()+timedelta(minutes=15)).isoformat(),
                       origin='review-gateway-v1', prepared_at=now().isoformat())
            repo._save(conn, 'review_digest', ident, 0, doc)
            return self._response(ident, doc)

    def execute(self, authorization, client_id, preview_id, accepted_fingerprint):
        actor, repo = self._context(authorization, client_id, 'review.send')
        if not isinstance(accepted_fingerprint, str) or not re.fullmatch(r'[0-9a-f]{64}', accepted_fingerprint):
            raise ValueError('Huella de aprobación requerida.')
        self._owned(repo, actor, client_id, preview_id)
        # The service validates the hash inside the same transaction as the claim.
        return dict(preview_id=preview_id, status=confirm(repo, preview_id,
                    expected_fingerprint=accepted_fingerprint))

    def _owned(self, repo, actor, client_id, ident):
        if not isinstance(ident, str) or str(UUID(ident)) != ident:
            raise ValueError('Referencia inválida.')
        with repo.engine.connect() as conn:
            _, doc = repo._read(conn, 'review_digest', ident)
        if not doc or doc['actor'] != actor.subject or doc.get('host_client_id') != client_id:
            raise PermissionError('Operación ajena o inexistente.')
        return doc

    def outcome(self, authorization, client_id, preview_id):
        actor, repo = self._context(authorization, client_id, 'review.outcome')
        doc = self._owned(repo, actor, client_id, preview_id)
        return dict(preview_id=preview_id, status=doc['status'])

    def __call__(self, environ, start_response):
        """POST /review/{preview,confirm,outcome}; TLS/auth terminated by trusted host.
        Authentication headers must not be logged by that host. No SQL or arbitrary URLs.
        """
        try:
            if environ.get('REQUEST_METHOD') != 'POST':
                return self._json(start_response, '405 Method Not Allowed', {'error':'POST requerido.'})
            if environ.get('CONTENT_TYPE', '').split(';')[0] != 'application/json':
                raise ValueError('JSON requerido.')
            length = int(environ.get('CONTENT_LENGTH') or 0)
            if not 0 < length <= 4096:
                raise ValueError('Solicitud inválida.')
            data = json.loads(environ['wsgi.input'].read(length))
            path = environ.get('PATH_INFO')
            fields = {'/review/preview': {'client_id','request_id'},
                      '/review/confirm': {'client_id','preview_id','fingerprint','confirm'},
                      '/review/outcome': {'client_id','preview_id'}}
            if path not in fields or not isinstance(data, dict) or set(data) != fields[path]:
                raise ValueError('Contrato inválido.')
            auth = environ.get('HTTP_AUTHORIZATION', '')
            if path == '/review/preview':
                result = self.preview(auth, data['client_id'], data['request_id'])
            elif path == '/review/confirm':
                if data['confirm'] is not True:
                    raise ValueError('Confirmación explícita requerida.')
                result = self.execute(auth, data['client_id'], data['preview_id'], data['fingerprint'])
            else:
                result = self.outcome(auth, data['client_id'], data['preview_id'])
            return self._json(start_response, '200 OK', result)
        except PermissionError:
            return self._json(start_response, '403 Forbidden', {'error':'Identidad o permiso no vigente.'})
        except Conflict:
            return self._json(start_response, '409 Conflict', {'error':'La operación cambió o ya fue reclamada; no reenviar a ciegas.'})
        except (ValueError, TypeError, KeyError):
            return self._json(start_response, '400 Bad Request', {'error':'Solicitud inválida.'})
        except Exception:
            # Never echo provider exceptions, credentials or DB URLs. A 503 after send
            # can mean lost acknowledgement: callers must query outcome, never retry send.
            return self._json(start_response, '503 Service Unavailable', {'error':'Resultado no comprobado. Consultá outcome antes de continuar.'})

    @staticmethod
    def _json(start_response, status, payload):
        body=json.dumps(payload, ensure_ascii=False).encode()
        start_response(status, [('Content-Type','application/json; charset=utf-8'),
                                ('Cache-Control','no-store'), ('Content-Length',str(len(body)))])
        return [body]
