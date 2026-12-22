"""Dedicated per-CUIT browser worker, bound to the offline loopback adapter."""
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from am_hub_fiscal_worker import RetryableInput, SuspendedInput
from scripts.fiscal_browser_fixture import FixtureBrowser, FixtureLoginRequired


class BrowserJournal:
    def __init__(self, root):
        self.root = Path(root)
        if self.root.resolve() != self.root or not self.root.is_dir() or self.root.stat().st_mode & 0o077:
            raise ValueError("Usá un directorio local privado sin enlaces.")
        lock = self.root / "browser-fixture.sqlite3"
        fd = os.open(lock, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR | os.O_NONBLOCK, 0o600)
        os.close(fd)
        if not lock.is_file() or lock.stat().st_mode & 0o077:
            raise ValueError("Diario no privado.")
        self.path = lock
        with closing(sqlite3.connect(lock)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS job (id TEXT PRIMARY KEY, state TEXT, retry TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS evidence (job TEXT, ref TEXT, PRIMARY KEY(job,ref))")
            db.execute("CREATE TABLE IF NOT EXISTS event (job TEXT, state TEXT, at TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS profile (identity TEXT PRIMARY KEY, holder TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS failures (job TEXT PRIMARY KEY, attempts INTEGER)")

    @staticmethod
    def _scope(cuit, key):
        from am_hub_fiscal_intake import normalize_cuit
        cuit = normalize_cuit(cuit)
        if not key.holder.startswith("DEMO-"):
            raise ValueError("Identidad no ficticia.")
        digest = lambda values: sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
        return digest([cuit, asdict(key)]), digest([cuit])

    @staticmethod
    def _record(db, job, old, new, now, retry=None):
        if old != new:
            db.execute("INSERT INTO event VALUES (?,?,?)", (job,new,now.isoformat()))
        db.execute("INSERT OR REPLACE INTO job VALUES (?,?,?)", (job,new,retry))
        return new

    def tick(self, cuit, key, adapter, now, *, resume=False):
        if now.utcoffset() is None or type(adapter) is not FixtureBrowser:
            raise ValueError("Solo se admite el lector loopback ficticio y horario con zona.")
        job, identity = self._scope(cuit,key)
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pin = sha256(key.holder.encode()).hexdigest()
            db.execute("INSERT OR IGNORE INTO profile VALUES (?,?)", (identity,pin))
            if db.execute("SELECT holder FROM profile WHERE identity=?", (identity,)).fetchone() != (pin,):
                raise ValueError("El CUIT ya está vinculado a otro titular de prueba.")
            saved = db.execute("SELECT state,retry FROM job WHERE id=?", (job,)).fetchone()
            state, retry = saved or (None,None)
            if state in ("verificado", "revision_requerida") or (state=="sesion_pausada" and not resume):
                return state
            if retry and now < datetime.fromisoformat(retry):
                return state
            profile = self.root / f"perfil-{identity}"
            profile.mkdir(mode=0o700, exist_ok=True)
            if profile.is_symlink() or profile.stat().st_mode & 0o077:
                raise ValueError("Perfil de navegador no aislado.")
            try:
                proofs = adapter.read(key,now.date(),profile_dir=str(profile))
                if not proofs or any(p.key != key for p in proofs):
                    raise SuspendedInput("La descarga no pertenece a la obligación.")
            except FixtureLoginRequired:
                return self._record(db,job,state,"sesion_pausada",now)
            except RetryableInput:
                count = db.execute("SELECT attempts FROM failures WHERE job=?", (job,)).fetchone()
                attempts = (count[0] if count else 0) + 1
                db.execute("INSERT OR REPLACE INTO failures VALUES (?,?)", (job,attempts))
                if attempts >= 3:
                    return self._record(db,job,state,"revision_requerida",now)
                return self._record(db,job,state,"reintento_programado",now,
                                    (now+timedelta(minutes=2**attempts)).isoformat())
            except SuspendedInput:
                return self._record(db,job,state,"revision_requerida",now)
            db.executemany("INSERT OR IGNORE INTO evidence VALUES (?,?)", ((job,p.ref) for p in proofs))
            db.execute("DELETE FROM failures WHERE job=?", (job,))
            return self._record(db,job,state,"verificado",now)

    def status(self):
        with closing(sqlite3.connect(self.path)) as db:
            counts = lambda table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            return dict(estados=dict(db.execute("SELECT state,count(*) FROM job GROUP BY state")),
                        evidencias=counts("evidence"), eventos=counts("event"), escrituras_externas=0)

    def ledger_events(self):
        from am_hub_fiscal_status import Event

        with closing(sqlite3.connect(self.path)) as db:
            raw = db.execute("SELECT job,state,at FROM event ORDER BY rowid").fetchall()
            refs = {}
            for job, reference in db.execute("SELECT job,ref FROM evidence"):
                refs.setdefault(job, []).append(reference)
        events = []
        for job, state, at in raw:
            observed = datetime.fromisoformat(at)
            if state == "verificado":
                events.append(Event(job, observed, "read", "lectura_recuperada"))
                for ref in sorted(refs.get(job, ())):
                    events.append(Event(job, observed, "download", "evidencia_descargada",
                                        sha256(ref.encode()).hexdigest()))
            else:
                events.append(Event(job, observed, "read", state))
        return events


def fixture_smoke(chrome=None):
    from datetime import date
    from decimal import Decimal
    from zoneinfo import ZoneInfo
    from am_hub_fiscal_pilot import Candidate, Obligation
    from scripts.fiscal_browser_fixture import fixture_portal

    candidate = Candidate(Obligation("DEMO-BROWSER", "MONOTRIBUTO", "NACIONAL", "2026-12"),
                          date(2026,12,23), Decimal("100"), medium="QR")
    key, cuit = candidate.key, "00000000019"
    now = datetime(2026,12,23,9,tzinfo=ZoneInfo("America/Argentina/Buenos_Aires"))
    mode = ["login"]
    with TemporaryDirectory(prefix="fiscal-browser-worker-") as temp, fixture_portal(candidate, lambda: mode[0]) as (server, requests):
        directory = Path(temp).resolve()
        worker = BrowserJournal(directory)
        adapter = FixtureBrowser(server, chrome)
        initial = worker.tick(cuit,key,adapter,now)
        mode[0] = "ok"
        waiting = BrowserJournal(directory).tick(cuit,key,adapter,now)
        finished = BrowserJournal(directory).tick(cuit,key,adapter,now,resume=True)
        again = BrowserJournal(directory).tick(cuit,key,adapter,now)
        return dict(pausa=initial, reinicio_sin_permiso=waiting, reanudacion=finished, segunda_lectura=again,
                    descargas=requests.count("/evidence"), **worker.status())


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome")
    args = parser.parse_args()
    print(json.dumps(fixture_smoke(args.chrome), ensure_ascii=False))
