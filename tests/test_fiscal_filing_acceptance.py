import json
import sqlite3
from dataclasses import replace
from decimal import Decimal

import pytest

from am_hub_fiscal_filing_acceptance import Rehearsal, cases, preview, reconcile
from am_hub_fiscal_mono_acceptance import CLOCK, DAY
from am_hub_fiscal_worker import SuspendedInput, tick

ROUTES = frozenset({"IVA", "IIBB"})


def test_ddjj_preview_requires_exact_accepted_receipt_and_never_claims_paid():
    report = preview(DAY)
    rows = {r["holder"].removeprefix("DEMO-"): r for r in report["obligaciones"]}
    assert len(rows) == 12 and report["escrituras"] == 0 and not any(report["efectos_externos"].values())
    for name in ("IVA-ORIGINAL", "ARBA-ORIGINAL", "CABA-ORIGINAL", "CM-RECT-ACEPTADA"):
        row = rows[name]
        assert row["preparacion"]["presentacion"] == "DDJJ presentada (simulación)"
        assert row["estado"] == "Sin saldo" and not row["borrador"]
    for name in ("IVA-SOLO-VEP", "CABA-CERRADA-SIN-ACUSE", "CM-RECT-BORRADOR"):
        row = rows[name]
        assert row["estado"] == "Evidencia incompleta" and row["preparacion"]["acuse"] is None
        assert row["preparacion"]["revision_humana"] and row["preparacion"]["pago"] == "No evaluado"
    paid = rows["IVA-PAGO-SEPARADO"]
    assert paid["preparacion"]["pago"] == "Pago verificado (prueba)" and not paid["preparacion"]["revision_humana"]
    assert rows["IVA-ORIGINAL"]["preparacion"]["pago"] == "Por verificar"
    assert rows["CM-RECT-BORRADOR"]["preparacion"]["secuencias_aceptadas"] == [0]
    assert rows["CM-RECT-ACEPTADA"]["preparacion"]["secuencias_aceptadas"] == [0, 1]
    for name in ("IVA-OTRO-PERIODO", "ARBA-OTRO-TITULAR", "CM-OTRA-JURISDICCION", "CM-EMPATE-MISMA-SECUENCIA"):
        assert rows[name]["estado"] == "Suspendido" and not rows[name]["borrador"]


def test_same_date_and_sequence_conflicts_fail_closed_and_changed_totals_cannot_reuse_ack():
    tied = next(x for x in cases() if x.candidate.key.holder.endswith("MISMA-SECUENCIA"))
    assert len({r.observed for r in tied.receipts}) == 1
    for receipts in (tied.receipts, tuple(reversed(tied.receipts))):
        with pytest.raises(SuspendedInput, match="no desempatar"):
            reconcile(replace(tied, receipts=receipts), DAY)
    valid = next(x for x in cases() if x.candidate.key.holder.endswith("IVA-ORIGINAL"))
    with pytest.raises(SuspendedInput, match="no concilia"):
        reconcile(replace(valid, candidate=replace(valid.candidate, balance=Decimal("1"))), DAY)


def test_sequence_audit_remembers_original_same_day_and_replay_dedupes(tmp_path):
    db = tmp_path / "fiscal-fixture-ddjj.sqlite3"
    target = next(x for x in cases() if x.candidate.key.holder.endswith("RECT-ACEPTADA"))
    def run(items):
        return tick(db, Rehearsal(items), clock=lambda: CLOCK, routes=ROUTES)
    original = replace(target, sequence=0, receipts=tuple(r for r in target.receipts if r.sequence == 0))
    first, second, retry = [run([x]) for x in (original, target, target)]
    rows = [r["obligaciones"][0] for r in (first, second, retry)]
    assert (first["nuevos_eventos"], second["nuevos_eventos"], retry["nuevos_eventos"]) == (1, 1, 0)
    assert rows[0]["id"] == rows[1]["id"] and rows[0]["version"] != rows[1]["version"]
    assert rows[1]["version"] == rows[2]["version"]
    with sqlite3.connect(db) as conn:
        trail = [json.loads(raw)["preparacion"] for (raw,) in conn.execute("SELECT payload FROM event ORDER BY seq")]
        assert [r["secuencia_consultada"] for r in trail] == [0, 1]
        assert len({r["acuse"] for r in trail}) == 2
        assert conn.execute("SELECT count(*) FROM local_output").fetchone()[0] == 0


def test_full_rehearsal_idempotent_including_suspended_cases(tmp_path):
    db = tmp_path / "fiscal-fixture-ddjj-all.sqlite3"
    first, retry = (tick(db, Rehearsal(cases()), clock=lambda: CLOCK, routes=ROUTES) for _ in range(2))
    assert (first["nuevos_eventos"], retry["nuevos_eventos"]) == (12, 0)
    assert len([r for r in first["obligaciones"] if r["estado"] == "Suspendido"]) == 4
    assert all(r["borrador"] is None for r in first["obligaciones"])
