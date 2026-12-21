import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from am_hub_fiscal_intake import prepare_folder, seti_gate, SETI_REQUIREMENTS
from scripts.fiscal_intake_smoke import clock, demo


def place(folder, contents, name="exportacion.json"):
    (folder / name).write_text(json.dumps(contents), encoding="utf-8")


@pytest.mark.parametrize("index,change", [
    (0, {"cuit": "00000000009"}),
    (0, {"periodo": "2026-10"}),
    (0, {"regimen": "OTRO"}),
    (0, {"texto": "Layout no reconocido"}),
    (0, {"estado_acuse": "no verificado"}),
    (1, {"total": "999", "texto": "CM03 CONVENIO MULTILATERAL"}),
    (2, {"total": "1501"}),
    (2, {"componentes": {"impositivo": "1500"}}),
])
def test_bad_input_suspends_without_browser(tmp_path, index, change):
    item, doc = demo()[index]
    place(tmp_path, dict(doc, **change))
    result = prepare_folder(tmp_path, (item,), tmp_path / "fiscal-fixture-bad.sqlite3", clock=clock)
    assert result["obligaciones"][0]["estado"] == "Suspendido"
    assert not result["expedientes"]


def test_exact_duplicate_and_acuse_preserved_but_not_a_payment(tmp_path):
    item, doc = demo()[0]
    inbox = tmp_path / "in"
    inbox.mkdir()
    place(inbox, doc)
    place(inbox, doc, "copia.json")
    db = tmp_path / "fiscal-fixture-ok.sqlite3"
    first = prepare_folder(inbox, (item,), db, clock=clock)
    row = first["obligaciones"][0]
    assert row["estado"] == "Saldo a favor"
    expedition = first["expedientes"][0]
    assert expedition["preparacion"]["estado"] == "Preparado"
    assert expedition["preparacion"]["acuse"].startswith("fixture:DEMO-ACUSE-")
    assert expedition["preparacion"]["archivo_de_carga"] is None
    assert expedition["pago"] == "No acreditado" and expedition["vep"] is None
    assert prepare_folder(inbox, (item,), db, clock=clock)["nuevos_eventos"] == 0
    with sqlite3.connect(db) as connection:
        assert json.loads(connection.execute("select payload from current_result").fetchone()[0])["preparacion"]
    place(inbox, dict(doc, acuse="DEMO-ACUSE-CAMBIADO"), "alternativo.json")
    assert prepare_folder(inbox, (item,), db, clock=clock)["obligaciones"][0]["estado"] == "Suspendido"


def test_form_draft_does_not_become_filed(tmp_path):
    item, doc = demo()[0]
    doc["acuse"] = ""
    place(tmp_path, doc)
    report = prepare_folder(tmp_path, (item,), tmp_path / "fiscal-fixture-preview.sqlite3", clock=clock)
    assert report["expedientes"][0]["preparacion"]["presentacion"] == "No acreditada"
    assert report["obligaciones"][0]["estado"] == "Evidencia incompleta"


def test_seti_is_inert_even_with_simulated_requirements():
    gate = seti_gate({k: "DEMO-REF" for k in SETI_REQUIREMENTS})
    assert gate["estado"].startswith("Bloqueado")
    assert len(gate["documentados_en_fixture"]) == 4


def test_actual_folder_command_reconciles_chrome_and_restarts(tmp_path):
    pytest.importorskip("playwright")
    chrome = os.environ.get("CHROME_EXECUTABLE", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if not Path(chrome).is_file():
        pytest.skip("Set CHROME_EXECUTABLE for browser acceptance")
    cmd = [sys.executable, "-m", "scripts.fiscal_intake_smoke", "--work-dir", str(tmp_path), "--chrome", chrome]
    first, second = [json.loads(subprocess.check_output(cmd, timeout=30)) for _ in range(2)]
    assert (first["nuevos_eventos"], second["nuevos_eventos"]) == (4, 0)
    assert [r["estado"] for r in first["obligaciones"]].count("Saldo a favor") == 2
    assert any("pago por verificar" in r["estado"] for r in first["obligaciones"])
    assert any(r["estado"] == "Evidencia incompleta" and r["tax"] == "AUTONOMOS" for r in first["obligaciones"])
    assert not any(r["borrador"] for r in first["obligaciones"])
    assert all(e["pago"] == "No acreditado" for e in first["expedientes"])
