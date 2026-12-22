"""Scheduler entry point for read-only AM Hub IVA preflight. Disabled by default."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from am_hub_fiscal_card_schedule import preview_existing_scope
from am_hub_fiscal_dispatch import ART


def read_inventory(engine, *, account, profile_id, card_id):
    args = dict(account=account, profile=profile_id, card=card_id)
    with engine.connect() as c:
        c.execute(text("SET TRANSACTION READ ONLY"))
        def rows(query):
            return tuple(dict(r) for r in c.execute(text(query), args).mappings())
        return (
            rows("SELECT cliente,estado FROM clientes WHERE cliente=:account"),
            rows("""SELECT id,cliente,cuit FROM fiscal_clientes WHERE cliente=:account OR id=:profile
                OR replace(trim(cuit),'-','') IN (SELECT replace(trim(cuit),'-','')
                    FROM fiscal_clientes WHERE id=:profile AND cliente=:account)"""),
            rows("""SELECT id,cliente,estado,serie_id,recurrente,id_externo FROM tareas
                WHERE id=:card AND cliente=:account"""),
        )


def preflight(engine, job, now):
    expected = {"account","profile_id","card_id","cuit","period","scheduled","expires"}
    if not isinstance(job,dict) or set(job)!=expected or not all(isinstance(v,str) and v for v in job.values()):
        return {"estado":"Bloqueado: alcance incompleto"}
    try:
        scheduled,expires = (datetime.fromisoformat(job[k]) for k in ("scheduled","expires"))
    except ValueError:
        return {"estado":"Bloqueado: horario o permiso inválidos"}
    if any(v.utcoffset() is None for v in (now,scheduled,expires)) or expires<scheduled:
        return {"estado":"Bloqueado: horario o permiso inválidos"}
    if now>expires:
        return {"estado":"Bloqueado: permiso vencido"}
    if now<scheduled:
        return {"estado":"Programado"}
    try:
        records=read_inventory(engine,account=job["account"],profile_id=job["profile_id"],card_id=job["card_id"])
        rows,_=preview_existing_scope(job["profile_id"],job["account"],job["cuit"],[job["card_id"]],*records)
    except (ValueError,SQLAlchemyError):
        return {"estado":"Bloqueado: inventario o identidad no verificables"}
    if len(rows)!=1 or (rows[0]["key"].tax,rows[0]["key"].jurisdiction,rows[0]["key"].period)!=(
            "IVA","NACIONAL",job["period"]):
        return {"estado":"Bloqueado: tarjeta no elegible para el período aprobado"}
    return {"estado":"Tarjeta y fecha conciliadas; falta lector fiscal autorizado",
            "vencimiento":rows[0]["due"].isoformat()}


def main():
    import stat
    from am_hub_fiscal_intake import read_unique_json

    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope",type=Path)
    args=parser.parse_args()
    if os.getenv("AMHUB_FISCAL_READ_PREFLIGHT")!="1":
        print('{"estado":"Deshabilitado"}')
        return 0
    url=os.getenv("AMHUB_FISCAL_READONLY_DATABASE_URL","")
    if not args.scope or not url.startswith("postgresql+psycopg://"):
        parser.error("Falta alcance privado o DSN PostgreSQL de solo lectura.")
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
        parser.exit(2,"Configuración o consulta no verificable. No se ejecutó ningún trámite.\n")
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
