"""Read-only, consistent inventory projection for the admin planning view."""
from sqlalchemy import text


def snapshot_upcoming(engine):
    """Three minimal SELECTs in one read-only repeatable-read transaction.

    Do not bootstrap or create tables. Missing tables/permissions fail closed.
    """
    if engine.dialect.name != "postgresql":
        raise ValueError("La proyección requiere base compartida PostgreSQL.")
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = 15000"))
        return {
            "clients": [dict(r) for r in conn.execute(text(
                'SELECT "cliente","estado" FROM "clientes"')).mappings()],
            "profiles": [dict(r) for r in conn.execute(text(
                'SELECT "id","cliente","cuit" FROM "fiscal_clientes"')).mappings()],
            "tasks": [dict(r) for r in conn.execute(text(
                'SELECT "id","cliente","estado","recurrente","serie_id","frecuencia",'
                '"intervalo","ocurrencia","fecha_limite","id_externo","tarea","categoria","descripcion" '
                'FROM "tareas"')).mappings()],
        }
