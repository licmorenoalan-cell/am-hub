"""BI service entitlements and scoped storage. No demo, AI or network integrations."""
from contextlib import contextmanager
from hashlib import sha256
import json
from datetime import datetime, timezone
from sqlalchemy import select
from am_hub_editorial import DOCS, Access, Editorial, Conflict, valid_url

SERVICE = 'Business Intelligence + IA'
ADMINS = ('admin', 'admin_general')


def namespace(client, site):
    return 'bi:' + sha256(json.dumps([client, site], ensure_ascii=False).encode()).hexdigest()


class BI:
    def __init__(self, engine, identity, client):
        # identity is a host callback that rereads active users, never form input.
        self.engine, self.identity, self.client = engine, identity, client

    def actor(self):
        user = self.identity()
        if not user or not user.get('username'):
            raise PermissionError('La sesión ya no está vigente.')
        if user.get('role') not in ADMINS and not (user.get('role') == 'cliente' and user.get('cliente') == self.client):
            raise PermissionError('Cliente fuera de alcance.')
        return user

    def registry(self, conn, lock=False):
        query = select(DOCS.c.revision, DOCS.c.body).where(
            DOCS.c.client == self.client, DOCS.c.kind == 'bi_service', DOCS.c.id == 'config')
        if lock: query = query.with_for_update(read=True)
        row = conn.execute(query).first()
        return (row[0], json.loads(row[1])) if row else (0, {'enabled': False, 'sites': [], 'history': []})

    def configuration(self):
        self.actor()
        with self.engine.connect() as conn: return self.registry(conn)

    def configure(self, enabled, sites, expected):
        actor = self.actor()
        if actor['role'] not in ADMINS: raise PermissionError('Solo administración asigna servicios.')
        if not sites or len(sites) > 50: raise ValueError('Definí al menos una sede.')
        cleaned = []
        for site in sites:
            name = str(site['name']).strip()
            members = site['members']
            if not name or len(name) > 100 or not isinstance(members, list): raise ValueError('Sede inválida.')
            cleaned.append({'name': name, 'members': sorted(set(str(u) for u in members if u))})
        if len({s['name'] for s in cleaned}) != len(cleaned): raise ValueError('Sedes repetidas.')
        repo = Editorial(self.engine, Access(actor['username'], 'staff', (self.client,)), self.client)
        with self.engine.begin() as conn:
            rev, old = self.registry(conn)
            if rev != expected: raise Conflict('La asignación cambió. Volvé a abrirla.')
            history = old.get('history', []) + [{'actor': actor['username'], 'at': datetime.now(timezone.utc).isoformat(), 'enabled': bool(enabled)}]
            repo._save(conn, 'bi_service', 'config', rev, {'enabled': bool(enabled), 'sites': cleaned, 'history': history})

    def sites(self):
        actor = self.actor()
        _, cfg = self.configuration()
        if not cfg['enabled']: return []
        return [s['name'] for s in cfg['sites'] if actor['role'] in ADMINS or actor['username'] in s['members']]

    def authorize(self, conn, site):
        actor = self.actor()
        _, cfg = self.registry(conn, lock=conn.in_transaction())
        matched = [s for s in cfg['sites'] if s['name'] == site]
        if not cfg['enabled'] or len(matched) != 1 or (actor['role'] not in ADMINS and actor['username'] not in matched[0]['members']):
            raise PermissionError('Servicio o sede no habilitados. Actualizá la pantalla.')
        return actor

    def repository(self, site):
        with self.engine.connect() as conn: actor = self.authorize(conn, site)
        scoped = namespace(self.client, site)
        def check(conn):
            current = self.authorize(conn, site)
            if (current['username'], current['role']) != (actor['username'], actor['role']):
                raise PermissionError('La identidad cambió.')
        engine = Guarded(self.engine, check)
        repo = Editorial(engine, Access(actor['username'], 'staff' if actor['role'] in ADMINS else 'cliente', (scoped,)), scoped)
        repo.tracking_actor_check = lambda: bool(self.sites() and site in self.sites() and self.actor()['username'] == actor['username'])
        return repo


class Guarded:
    def __init__(self, engine, check): self.engine, self.check = engine, check

    @contextmanager
    def connect(self):
        with self.engine.connect() as conn:
            self.check(conn)
            yield Checked(conn, self.check)

    @contextmanager
    def begin(self):
        with self.engine.begin() as conn:
            self.check(conn)
            proxy = Checked(conn, self.check)
            yield proxy
            if proxy.failed: raise PermissionError('Transacción invalidada.')
            self.check(conn)


class Checked:
    def __init__(self, conn, check): self.conn, self.check, self.failed = conn, check, False
    def execute(self, *args, **kwargs):
        try:
            if self.failed: raise PermissionError('Transacción invalidada.')
            self.check(self.conn)
            return self.conn.execute(*args, **kwargs)
        except Exception:
            self.failed = True
            raise


def save_analysis(repo, title, metric, value, source, recommendation, expected, shared):
    repo._staff()
    title, metric, source = title.strip(), metric.strip(), valid_url(source)
    if not title or not source or not metric or len(title) > 160 or len(recommendation) > 4000:
        raise ValueError('Indicá título, indicador y fuente HTTPS; recomendación hasta 4.000 caracteres.')
    import math
    value = float(value)
    if not math.isfinite(value) or value < 0: raise ValueError('Valor no negativo y finito requerido.')
    with repo.engine.begin() as conn:
        rev, old = repo._read(conn, 'bi_analysis', 'current')
        if rev != expected: raise Conflict('El análisis cambió. Actualizá antes de guardar.')
        draft = dict(title=title, metric=metric, value=value, source=source, recommendation=recommendation,
                     actor=repo.access.name, at=datetime.now(timezone.utc).isoformat())
        repo._save(conn, 'bi_analysis', 'current', rev, {'draft': draft, 'shared': draft if shared else (old or {}).get('shared')})


def analysis(repo):
    with repo.engine.connect() as conn: rev, doc = repo._read(conn, 'bi_analysis', 'current')
    return rev, (doc or {}).get('shared' if repo.access.role == 'cliente' else 'draft')
