"""Opt-in fiscal event ledger. No credentials, attachments or fiscal actions."""
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re

from sqlalchemy import text

DDL = """
CREATE TABLE IF NOT EXISTS fiscal_worker_events (
 event_id VARCHAR(64) PRIMARY KEY, obligation VARCHAR(64) NOT NULL,
 observed VARCHAR(32) NOT NULL, operation VARCHAR(16) NOT NULL,
 state VARCHAR(32) NOT NULL, evidence VARCHAR(64) NOT NULL,
 source VARCHAR(24) NOT NULL
)
"""

STATE_RULES = {
    "sesion_pausada": ("read", False), "reintento_programado": ("read", False),
    "revision_requerida": ("read", False), "lectura_recuperada": ("read", False),
    "evidencia_descargada": ("download", True),
    "acuse_verificado": ("read", True), "vep_verificado": ("read", True),
    "pago_verificado": ("read", True), "presentacion_confirmada": ("file", True),
    "borrador_verificado": ("draft", True),
}
ENABLED_OPS = frozenset(("read", "download"))


@dataclass(frozen=True)
class Event:
    obligation: str
    observed: datetime
    operation: str
    state: str
    evidence: str = ""
    source: str = "fixture"


@dataclass(frozen=True)
class Grant:
    obligation: str
    operation: str
    expires: datetime
    source: str


def initialized_for_tests(engine):
    if engine.dialect.name != "sqlite":
        raise ValueError("La inicialización de prueba solo admite SQLite aislado.")
    with engine.begin() as conn:
        conn.execute(text(DDL))


def publish(engine, events, grants, now, *, enabled=False, fixture=False):
    """One transaction per batch; permissions can't be implied by event presence."""
    if not enabled:
        return 0
    if (not fixture and engine.dialect.name != "postgresql"
            or fixture and engine.dialect.name != "sqlite" or now.utcoffset() is None):
        raise ValueError("Backend o reloj incompatible.")
    source = "fixture" if fixture else "authorized_reader"
    rows = []
    grants = tuple(grants)
    for event in events:
        rule = STATE_RULES.get(event.state)
        if (not rule or rule[0] != event.operation or event.operation not in ENABLED_OPS
                or event.source != source or event.observed.utcoffset() is None or event.observed > now
                or not re.fullmatch(r"[0-9a-f]{64}", event.obligation)
                or (not re.fullmatch(r"[0-9a-f]{64}", event.evidence) if rule[1] else bool(event.evidence))
                or not any(g.obligation == event.obligation and g.operation == event.operation
                           and g.source == event.source and g.expires.utcoffset() is not None
                           and g.expires >= now for g in grants)):
            raise ValueError("Evento, evidencia o permiso de esta operación no verificable.")
        row = dict(obligation=event.obligation, observed=event.observed.astimezone(timezone.utc).isoformat(timespec="microseconds"),
                   operation=event.operation, state=event.state, evidence=event.evidence, source=event.source)
        row["event_id"] = sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        rows.append(row)
    with engine.begin() as conn:
        return sum(conn.execute(text("""
            INSERT INTO fiscal_worker_events
            (event_id,obligation,observed,operation,state,evidence,source)
            VALUES (:event_id,:obligation,:observed,:operation,:state,:evidence,:source)
            ON CONFLICT (event_id) DO NOTHING
        """), row).rowcount for row in rows)


def live_enabled():
    return os.getenv("AMHUB_FISCAL_STATUS_LEDGER") == "1"


def publish_from_private_worker(engine, events, grants, now):
    """Server-side entry point; worker and app must opt in independently."""
    return publish(engine, events, grants, now,
                   enabled=os.getenv("AMHUB_FISCAL_STATUS_PUBLISH") == "1")


def overview(engine, *, role, enabled=False, fixture=False):
    if role != "admin_general" or not enabled:
        return []
    source = "fixture" if fixture else "authorized_reader"
    with engine.connect() as conn:
        result = conn.execute(text("""
            WITH last_state AS (
                SELECT state, ROW_NUMBER() OVER (
                    PARTITION BY obligation, operation, CASE
                        WHEN state IN ('acuse_verificado','vep_verificado','pago_verificado') THEN state
                        ELSE 'flujo' END
                    ORDER BY observed DESC, event_id DESC) AS pos
                FROM fiscal_worker_events WHERE source=:source
            )
            SELECT state, COUNT(*) AS cantidad FROM last_state WHERE pos=1 GROUP BY state ORDER BY state
        """), {"source": source})
        return [dict(row) for row in result.mappings()]
