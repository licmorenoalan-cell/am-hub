"""Read-only, consistent inventory projection for the admin planning view."""
from sqlalchemy import text


def _snapshot(engine, *, include_regimes=False):
    """Three minimal SELECTs in one read-only repeatable-read transaction.

    Do not bootstrap or create tables. Missing tables/permissions fail closed.
    """
    if engine.dialect.name != "postgresql":
        raise ValueError("La proyección requiere base compartida PostgreSQL.")
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = 15000"))
        return read_inventory(conn, include_regimes=include_regimes)


def read_inventory(conn, *, include_regimes=False):
    """Same minimal inventory on an already-owned transaction."""
    profile_cols = '"id","cliente","cuit"'
    if include_regimes:
        profile_cols += ',"condicion_iva","iibb_regimen","iibb_jurisdiccion"'
    return {
        "clients": [dict(r) for r in conn.execute(text(
            'SELECT "cliente","estado" FROM "clientes"')).mappings()],
        "profiles": [dict(r) for r in conn.execute(text(
            'SELECT ' + profile_cols + ' FROM "fiscal_clientes"')).mappings()],
        "tasks": [dict(r) for r in conn.execute(text(
            'SELECT "id","cliente","estado","recurrente","serie_id","frecuencia",'
            '"intervalo","ocurrencia","fecha_limite","id_externo","tarea","categoria","descripcion" '
            'FROM "tareas"')).mappings()],
    }


def snapshot_upcoming(engine):
    return _snapshot(engine)


def snapshot_acquisition(engine):
    """Read the minimal fiscal regime indicators in the same snapshot."""
    return _snapshot(engine, include_regimes=True)
