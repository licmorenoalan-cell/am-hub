"""Scheduler entry point for read-only AM Hub IVA preflight. Disabled by default."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from am_hub_fiscal_dispatch import ART


def _outcome(code, message, *, attention=False, **details):
    """Bounded, non-identifying status for a timer or an internal monitor."""
    return {"codigo": code, "estado": message, "requiere_revision": attention, **details}


def read_approval(engine, *, client_id, period, obligation, revision):
    args = dict(client_id=client_id, period=period, obligation=obligation, revision=revision)
    with engine.connect() as c:
        c.execute(text("SET TRANSACTION READ ONLY"))
        return c.execute(text("""
            SELECT revision, due_date, expires_at FROM amhub_fiscal_private.lookup_inventory(
                :client_id, :period, :obligation, CAST(:revision AS uuid))
        """), args).mappings().one_or_none()


def preflight(engine, job, now):
    expected = {"client_id","period","obligation","revision","scheduled","expires"}
    if (not isinstance(job,dict) or set(job)!=expected
            or not all(isinstance(v,str) and 0<len(v)<=128 for v in job.values())
            or not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", job["period"])):
        return _outcome("invalid_scope", "Bloqueado: alcance incompleto", attention=True)
    try:
        scheduled,expires = (datetime.fromisoformat(job[k]) for k in ("scheduled","expires"))
        revision = str(UUID(job["revision"]))
    except ValueError:
        return _outcome("invalid_window", "Bloqueado: horario o permiso inválidos", attention=True)
    if any(v.utcoffset() is None for v in (now,scheduled,expires)) or expires<scheduled:
        return _outcome("invalid_window", "Bloqueado: horario o permiso inválidos", attention=True)
    if now>=expires:
        return _outcome("expired", "Bloqueado: permiso vencido", attention=True)
    if now<scheduled:
        return _outcome("scheduled", "Programado")
    try:
        row=read_approval(engine,client_id=job["client_id"],period=job["period"],
                          obligation=job["obligation"],revision=revision)
    except (ValueError,SQLAlchemyError):
        return _outcome("inventory_unverified", "Bloqueado: inventario o identidad no verificables", attention=True)
    if row is None or str(row["revision"])!=revision or row["expires_at"]<=now:
        return _outcome("approval_unavailable", "Bloqueado: aprobación exacta no disponible", attention=True)
    return _outcome("reader_missing", "Alcance y fecha aprobados; falta lector fiscal autorizado",
                    attention=True, vencimiento=row["due_date"].isoformat())


def main():
    import stat
    from am_hub_fiscal_intake import read_unique_json

    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope",type=Path)
    args=parser.parse_args()
    if os.getenv("AMHUB_FISCAL_READ_PREFLIGHT")!="1":
        print(json.dumps(_outcome("disabled", "Deshabilitado"), ensure_ascii=False))
        return 0
    url=os.getenv("AMHUB_FISCAL_READONLY_DATABASE_URL","")
    if not args.scope or not url.startswith("postgresql+psycopg://"):
        print(json.dumps(_outcome("missing_config", "Falta alcance privado o DSN PostgreSQL de solo lectura.",
                                  attention=True), ensure_ascii=False))
        return 2
    try:
        fd=os.open(args.scope,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            info=os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size>8192:
                raise ValueError
            job=read_unique_json(f.read(8193))
        with closing_engine(url) as engine:
            print(json.dumps(preflight(engine,job,datetime.now(ART)),ensure_ascii=False))
    except (OSError, ValueError, TypeError, SQLAlchemyError):
        print(json.dumps(_outcome("invalid_config", "Configuración o consulta no verificable.",
                                  attention=True), ensure_ascii=False))
        return 2
    return 0


@contextmanager
def closing_engine(url):
    engine=create_engine(url,hide_parameters=True)
    try:
        yield engine
    finally:
        engine.dispose()


if __name__=="__main__":
    raise SystemExit(main())
