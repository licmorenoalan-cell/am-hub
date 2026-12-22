"""Bounded, real wall-clock scheduler acceptance with a synthetic fiscal cut."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sched
import sqlite3
import subprocess
import sys
import time


def test_two_wall_clock_triggers_launch_fresh_worker_without_streamlit(tmp_path):
    db_path = tmp_path / "fiscal-fixture-scheduled.sqlite3"
    scheduler = sched.scheduler(timefunc=time.time, delayfunc=time.sleep)
    repo = Path(__file__).resolve().parents[1]
    traces = []

    def launch(target):
        observed = time.time()
        # Each callback invokes the documented command in a fresh process;
        # only the worker's fiscal input clock is fixed, not the scheduler.
        with (tmp_path / f"tick-{len(traces)}.json").open("w+", encoding="utf-8") as output:
            with subprocess.Popen([
                sys.executable, "-m", "am_hub_fiscal_worker", "--db", str(db_path),
                "--at", "2026-12-21T09:00:00-03:00",
            ], stdout=output, cwd=repo) as child:
                assert child.wait(timeout=15) == 0
                output.seek(0)
                result = json.load(output)
                traces.append({"planned": target, "started": observed, "child": child.pid,
                               "mode": result["modo"], "new": result["nuevos_eventos"]})

    first = time.time() + 0.8
    for target in (first, first + 2):
        scheduler.enterabs(target, 1, launch, argument=(target,))
    scheduler.run()

    assert len({t["child"] for t in traces}) == 2
    assert all(t["planned"] <= t["started"] for t in traces)
    assert [t["new"] for t in traces] == [7, 0]
    with sqlite3.connect(db_path) as conn:
        events = conn.execute("SELECT observed_at, payload FROM event ORDER BY seq").fetchall()
        current = conn.execute("SELECT payload FROM current_result").fetchall()
        assert len(events) == len(current) == 7
        assert all(datetime.fromisoformat(e[0]).astimezone(timezone.utc).hour == 12 for e in events)
        visible = [json.loads(r[0]) for r in current]
        assert {r["ventana"] for r in visible} == {"En ventana", "Vencido"}
        assert sum(bool(r["borrador"]) for r in visible) == 3
        assert conn.execute("SELECT count(*) FROM local_output").fetchone()[0] == 3
