"""One scheduled tick for synthetic fixtures only; SQLite is the test journal."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
from typing import Protocol
from zoneinfo import ZoneInfo

from am_hub_fiscal_pilot import Candidate, demo_cases, dry_run

FIRST_ROUTE = frozenset(("AUTONOMOS", "MONOTRIBUTO"))
ROUTES = FIRST_ROUTE | frozenset(("IVA", "IIBB"))
MODE = "SOLO_FIXTURES_AM_HUB_V1"
CARD_MODE = "SOLO_FIXTURES_CARD_VALIDATION_V1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS pilot_mode (tag TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS checkpoint (slot INTEGER PRIMARY KEY CHECK(slot=1), observed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS current_result (
    obligation TEXT PRIMARY KEY, signature TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event (
    seq INTEGER PRIMARY KEY, obligation TEXT NOT NULL,
    signature TEXT NOT NULL, observed_at TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS retry (
    obligation TEXT PRIMARY KEY, attempts INTEGER NOT NULL, next_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS suspension (
    obligation TEXT PRIMARY KEY, reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS local_output (
    obligation TEXT PRIMARY KEY, revision TEXT NOT NULL, payload TEXT NOT NULL
);
"""
VALIDATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS validation_identity (
    slot INTEGER PRIMARY KEY CHECK(slot=1), identity TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS validation_scope (
    slot INTEGER PRIMARY KEY CHECK(slot=1), payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS validation_scope_event (
    seq INTEGER PRIMARY KEY, observed_at TEXT NOT NULL, payload TEXT NOT NULL
);
"""


class RetryableInput(Exception):
    """A fixture source temporarily failed; not evidence of unpaid debt."""


class SuspendedInput(Exception):
    """Human review needed; must not be treated as missing evidence or retried here."""


class EvidenceAdapter(Protocol):
    def inventory(self) -> tuple[Candidate, ...]: ...

    def prepare(self, candidate: Candidate, day: date) -> Candidate: ...


class Fixtures:
    # Coverage of IVA/IIBB is read-only contrast; not an operational adapter.
    def inventory(self):
        return demo_cases()

    def prepare(self, candidate, day):
        return candidate


def _json(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)


def _store(db, row, now):
    payload = _json(row)
    old = db.execute("SELECT signature FROM current_result WHERE obligation=?", (row["id"],)).fetchone()
    signature = payload  # exact canonical content; no clock time unless the decision changes
    if old and old[0] == signature:
        return False
    db.execute("INSERT OR REPLACE INTO current_result VALUES (?,?,?)", (row["id"], signature, payload))
    db.execute("INSERT INTO event(obligation,signature,observed_at,payload) VALUES (?,?,?,?)",
               (row["id"], signature, now.isoformat(), payload))
    if row.get("borrador"):
        db.execute("INSERT OR REPLACE INTO local_output VALUES (?,?,?)",
                   (row["id"], row["version"], _json(row["borrador"])))
    else:
        db.execute("DELETE FROM local_output WHERE obligation=?", (row["id"],))
    return True


def tick(path, adapter: EvidenceAdapter, *, clock, lead_days=3, max_attempts=3, routes=FIRST_ROUTE,
         _card_validation=False, _validation_diagnostics=None, _validation_identity=None):
    """One atomic tick, serialized between processes sharing the fixture DB."""
    allowed_routes = ROUTES | {"GANANCIAS"} if _card_validation else ROUTES
    mode = CARD_MODE if _card_validation else MODE
    if _card_validation and not _validation_identity:
        raise ValueError("Falta vincular el diario de validación a su ficha de prueba.")
    if not 0 <= lead_days <= 30 or max_attempts < 1 or not routes <= allowed_routes:
        raise ValueError("Política de prueba inválida.")
    now = clock()
    if now.utcoffset() is None:
        raise ValueError("El reloj debe incluir zona horaria.")
    now = now.astimezone(ZoneInfo("America/Argentina/Buenos_Aires"))
    day = now.date()
    db_path = Path(path)
    if db_path.suffix != ".sqlite3" or not db_path.name.startswith("fiscal-fixture-"):
        raise ValueError("Usá un archivo de prueba fiscal-fixture-*.sqlite3.")
    candidates = tuple(c for c in adapter.inventory() if c.key.tax in routes)
    by_key = {}
    for candidate in candidates:
        by_key.setdefault(candidate.key, []).append(candidate)
    with closing(sqlite3.connect(db_path, timeout=20, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables and ("pilot_mode" not in tables or
                           db.execute("SELECT tag FROM pilot_mode").fetchall() != [(mode,)]):
                raise ValueError("La base no está identificada como un diario fiscal de prueba.")
            for statement in (SCHEMA + (VALIDATION_SCHEMA if _card_validation else "")).split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute("INSERT OR IGNORE INTO pilot_mode VALUES (?)", (mode,))
            if _card_validation:
                pin = db.execute("SELECT identity FROM validation_identity WHERE slot=1").fetchone()
                if pin != (_validation_identity,):
                    if pin is not None or tables:
                        raise ValueError("Diario sin vínculo verificable con esta identidad; usá un diario nuevo.")
                    db.execute("INSERT INTO validation_identity VALUES (1,?)", (_validation_identity,))
            checkpoint = db.execute("SELECT observed_at FROM checkpoint WHERE slot=1").fetchone()
            if checkpoint and now < datetime.fromisoformat(checkpoint[0]):
                raise ValueError("Corte anterior al último tick; usá otro diario para reproducir el histórico.")
            changes = 0
            scope_changed = False
            if _card_validation:
                scope_payload = _json(_validation_diagnostics or {})
                current_scope = db.execute("SELECT payload FROM validation_scope WHERE slot=1").fetchone()
                scope_changed = current_scope != (scope_payload,)
                if scope_changed:
                    db.execute("INSERT OR REPLACE INTO validation_scope VALUES (1,?)", (scope_payload,))
                    db.execute("INSERT INTO validation_scope_event(observed_at,payload) VALUES (?,?)",
                               (now.isoformat(), scope_payload))
            results = []
            for key, group in sorted(by_key.items()):
                row = dry_run(group, day)["obligaciones"][0]
                ident = row["id"]
                due_dates = {c.due for c in group}
                due = next(iter(due_dates)) if len(due_dates) == 1 else None
                overdue = due is not None and day > due
                row["ventana"] = ("Fecha no resuelta" if due is None else "Vencido" if overdue else
                                  "Fuera de ventana" if due > day + timedelta(days=lead_days) else "En ventana")
                if row["ventana"] == "Fuera de ventana":
                    row.update(estado="Programado para revisar", causa="Aún no abrió la ventana de preparación.",
                               borrador=None)
                elif row["estado"] != "Bloqueado" and due is not None:
                    retry = db.execute("SELECT attempts,next_at FROM retry WHERE obligation=?", (ident,)).fetchone()
                    suspended = db.execute("SELECT reason FROM suspension WHERE obligation=?", (ident,)).fetchone()
                    if suspended:
                        row.update(estado="Suspendido", causa=suspended[0], borrador=None)
                    elif retry and (retry[0] >= max_attempts or now < datetime.fromisoformat(retry[1])):
                        row.update(estado="Escalado" if retry[0] >= max_attempts else "Reintento pendiente",
                                   causa="Insumo temporalmente no disponible.", intentos=retry[0],
                                   proximo_reintento=None if retry[0] >= max_attempts else retry[1])
                    else:
                        try:
                            prepared = [adapter.prepare(c, day) for c in set(group)]
                        except SuspendedInput as exc:
                            db.execute("INSERT INTO suspension VALUES (?,?)", (ident, str(exc)))
                            row.update(estado="Suspendido", causa=str(exc), borrador=None)
                        except RetryableInput:
                            attempts = (retry[0] if retry else 0) + 1
                            next_at = (now + timedelta(minutes=min(60, 5 * 2 ** min(4, attempts - 1)))).isoformat()
                            db.execute("INSERT OR REPLACE INTO retry VALUES (?,?,?)", (ident, attempts, next_at))
                            row.update(estado="Escalado" if attempts >= max_attempts else "Reintento pendiente",
                                       causa="Insumo temporalmente no disponible.", intentos=attempts,
                                       proximo_reintento=None if attempts >= max_attempts else next_at)
                        else:
                            db.execute("DELETE FROM retry WHERE obligation=?", (ident,))
                            if any(c.key != key or c.due != due for c in prepared):
                                row.update(estado="Bloqueado", causa="El insumo cambió la identidad o la fecha.")
                            else:
                                resolved = dry_run(prepared, day)["obligaciones"][0]
                                row.update(resolved)
                                describe = getattr(adapter, "prepared_summary", None)
                                if describe:
                                    row["preparacion"] = describe(key)
                                if (not _card_validation and not overdue and key.tax in FIRST_ROUTE and
                                    row["estado"] in ("Revisión interna", "VEP oficial reutilizable")):
                                    row["borrador"] = dry_run(
                                        prepared, day, ((ident, row["version"]),)
                                    )["obligaciones"][0]["borrador"]
                                    row["borrador"]["asunto"] = row["borrador"]["asunto"].replace(
                                        "[SIMULACIÓN INTERNA]", "[PREPARACIÓN AUTOMÁTICA FICTICIA]")
                if row["estado"] in {"Bloqueado", "Evidencia incompleta", "Escalado", "Suspendido", "VEP vencido",
                                     "Débito en curso", "VEP en tránsito"} or overdue:
                    row["requiere_revision"] = True
                    row["alerta_interna"] = {"estado": row["estado"], "motivo": row["causa"],
                                              "publicada": False, "canal": "Solo diario local"}
                changes += _store(db, row, now)
                results.append(row)
            seen = {row["id"] for row in results}
            for (payload,) in db.execute("SELECT payload FROM current_result ORDER BY obligation").fetchall():
                old = json.loads(payload)
                if old["id"] not in seen and old["tax"] in routes:
                    old.update(estado="Fuera del inventario", requiere_revision=True, borrador=None,
                               causa="La obligación ya no llegó del insumo; no conserva salida operativa.")
                    old.pop("alerta_interna", None)
                    changes += _store(db, old, now)
                    results.append(old)
            db.execute("INSERT OR REPLACE INTO checkpoint VALUES (1,?)", (now.isoformat(),))
            db.commit()
        except BaseException:
            db.rollback()
            raise
    result = {"modo": mode, "fecha": day, "nuevos_eventos": changes, "obligaciones": results,
              "escrituras_productivas": 0}
    if _card_validation:
        result["cambio_alcance_validacion"] = scope_changed
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("--at", help="ISO-8601 con zona; omitir para reloj real del scheduler")
    parser.add_argument("--lead-days", type=int, default=3)
    parser.add_argument("--contrast-iva-iibb", action="store_true",
                        help="Incluye contraste sintético; no prepara salidas para IVA/IIBB")
    args = parser.parse_args()
    clock = (lambda: datetime.fromisoformat(args.at)) if args.at else (
        lambda: datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")))
    print(_json(tick(args.db, Fixtures(), clock=clock, lead_days=args.lead_days,
                     routes=ROUTES if args.contrast_iva_iibb else FIRST_ROUTE)))


if __name__ == "__main__":
    main()
