from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
import json
import sqlite3
import subprocess
import sys
import pytest

from am_hub_fiscal_pilot import Candidate, Obligation, Proof, demo_cases
from am_hub_fiscal_worker import FIRST_ROUTE, ROUTES, Fixtures, RetryableInput, tick


def when(day, hour="09:00"):
    return lambda: datetime.fromisoformat(day + "T" + hour + ":00-03:00")


def test_cli_restart_and_concurrent_ticks(tmp_path):
    path = tmp_path / "fiscal-fixture-cli.sqlite3"
    args = [sys.executable, "-m", "am_hub_fiscal_worker", "--db", str(path),
            "--at", "2026-12-21T12:00:00+00:00"]

    def run():
        return json.loads(subprocess.check_output(args, text=True))

    with ThreadPoolExecutor(2) as pool:
        one, two = pool.map(lambda _: run(), range(2))
    assert sorted([one["nuevos_eventos"], two["nuevos_eventos"]]) == [0, 7]
    assert run()["nuevos_eventos"] == 0
    with sqlite3.connect(path) as db:
        assert db.execute("select count(*) from event").fetchone()[0] == 7
        payloads = [json.loads(r[0]) for r in db.execute("select payload from local_output")]
        assert len(payloads) == 3
        assert sum("Titular-A" in r["asunto"] for r in payloads) == 1
        assert sum("Titular-B" in r["asunto"] for r in payloads) == 1


class ExampleAdapter(Fixtures):
    def __init__(self, rows, fail=0):
        self.rows, self.fail, self.calls = rows, fail, 0

    def inventory(self):
        return self.rows

    def prepare(self, candidate, day):
        self.calls += 1
        if self.calls <= self.fail:
            raise RetryableInput
        return replace(candidate, evidence=tuple(replace(p, checked=day) for p in candidate.evidence))


def monthly(due):
    item = next(c for c in demo_cases() if c.key.holder == "Cuota-C" and not c.historical)
    return replace(item, due=due)


def test_start_window_uses_supplied_shift_not_holiday_arithmetic(tmp_path):
    path = tmp_path / "fiscal-fixture-window.sqlite3"
    candidate = monthly(date(2026, 12, 28))  # supplied fixture: authority shifted a holiday date
    adapter = ExampleAdapter((candidate,))
    before = tick(path, adapter, clock=when("2026-12-24"), lead_days=3)["obligaciones"][0]
    assert before["ventana"] == "Fuera de ventana" and adapter.calls == 0
    open_day = tick(path, adapter, clock=when("2026-12-25"), lead_days=3)["obligaciones"][0]
    assert open_day["vencimiento_legal"] == date(2026, 12, 28) and open_day["borrador"]
    overdue = tick(path, adapter, clock=when("2026-12-29"), lead_days=3)["obligaciones"][0]
    assert overdue["ventana"] == "Vencido" and overdue["borrador"] is None
    with pytest.raises(ValueError, match="Corte anterior"):
        tick(path, adapter, clock=when("2026-12-25"), lead_days=3)
    with sqlite3.connect(path) as db:
        assert db.execute("select count(*) from local_output").fetchone()[0] == 0


def test_retry_wait_recovery_and_escalation_are_durable(tmp_path):
    path = tmp_path / "fiscal-fixture-retry.sqlite3"
    c = monthly(date(2026, 12, 21))
    adapter = ExampleAdapter((c,), fail=1)
    first = tick(path, adapter, clock=when("2026-12-20"))["obligaciones"][0]
    assert first["estado"] == "Reintento pendiente"
    resumed = ExampleAdapter((c,), fail=1)
    assert tick(path, resumed, clock=when("2026-12-20", "09:02"))["nuevos_eventos"] == 0
    assert resumed.calls == 0
    recovered = tick(path, adapter, clock=when("2026-12-20", "09:05"))["obligaciones"][0]
    assert recovered["borrador"]
    fail = tick(path, resumed, clock=when("2026-12-20", "09:15"), max_attempts=1)
    assert fail["obligaciones"][0]["estado"] == "Escalado"
    assert tick(path, ExampleAdapter((c,)), clock=when("2026-12-21"),
                max_attempts=1)["obligaciones"][0]["estado"] == "Escalado"


def test_missing_inventory_retracts_local_output(tmp_path):
    path = tmp_path / "fiscal-fixture-retract.sqlite3"
    c = monthly(date(2026, 12, 21))
    call = lambda rows: tick(path, ExampleAdapter(rows), clock=when("2026-12-20"))
    assert call((c,))["obligaciones"][0]["borrador"]
    assert call(())["obligaciones"][0]["estado"] == "Fuera del inventario"
    assert call(())["nuevos_eventos"] == 0
    with sqlite3.connect(path) as db:
        assert db.execute("select count(*) from local_output").fetchone()[0] == 0


def test_synthetic_contrast_existing_qrs_distinct_and_credits_no_vep(tmp_path):
    day = date(2026, 12, 21)
    amount = Decimal("61043.27")
    rows = []
    for holder, expiration in (("Demo-X", 24), ("Demo-Y", 25)):
        key = Obligation(holder, "MONOTRIBUTO", "NACIONAL", "2026-11")
        proof = Proof(key, "vep", f"DEMO-QR-{holder}", amount, day, date(2026, 12, expiration),
                      medium="QR", status="recorded")
        rows.append(Candidate(key, day, amount, (proof,), medium="QR"))
    for jurisdiction, credit in (("901", Decimal("2300")), ("CABA", Decimal("5128761.53"))):
        key = Obligation("Demo-Crédito", "IIBB", jurisdiction, "2026-11")
        proof = Proof(key, "filed", f"DEMO-ACUSE-{jurisdiction}", Decimal(0), day, credit=credit)
        rows.append(Candidate(key, day, Decimal(0), (proof,), requires_filing=True, credit=credit))
    path = tmp_path / "fiscal-fixture-contrast.sqlite3"
    report = tick(path, ExampleAdapter(tuple(rows)), clock=when("2026-12-21"), routes=ROUTES)
    veps = [r for r in report["obligaciones"] if r["tax"] in FIRST_ROUTE]
    assert len({r["referencia_vep"] for r in veps}) == len({r["expiracion_volante"] for r in veps}) == 2
    assert all(r["estado"] == "VEP existente · pago por verificar" for r in veps)
    credits = [r for r in report["obligaciones"] if r["tax"] == "IIBB"]
    assert all(r["estado"] == "Saldo a favor" for r in credits)
    assert {r["saldo_a_favor"] for r in credits} == {Decimal("2300"), Decimal("5128761.53")}
    assert not any(r["borrador"] for r in report["obligaciones"])
