"""Minimal current inventory: no cache, attachments or schema/write path."""
from sqlalchemy import text


def read_fee_inventory(engine, *, role):
    if role!="admin_general" or engine.dialect.name!="postgresql":
        raise PermissionError("Inventario de honorarios no autorizado.")
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = 15000"))
            conn.execute(text("SET LOCAL row_security = off"))
            clients=[dict(x) for x in conn.execute(text(
                "SELECT cliente,estado,fecha_inicio FROM public.clientes")).mappings()]
            ledger=[dict(x) for x in conn.execute(text(
                "SELECT cliente,mes,estado FROM public.cuenta_corriente")).mappings()]
        return clients,ledger
    except Exception:
        raise ValueError("Inventario actual no verificable.") from None
