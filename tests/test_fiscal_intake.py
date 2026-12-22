import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from am_hub_fiscal_intake import prepare_folder, seti_gate, SETI_REQUIREMENTS
from scripts.fiscal_intake_smoke import clock, demo
from scripts.fiscal_ccma_capture import capture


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
    drafts = [r for r in first["obligaciones"] if r["borrador"]]
    assert len(drafts) == 1 and drafts[0]["tax"] == "AUTONOMOS"
    assert drafts[0]["estado"] == "Revisión interna" and not drafts[0]["referencia_vep"]
    assert all(e["pago"] == "No acreditado" for e in first["expedientes"])


def test_capture_sanitizes_values_and_does_not_assert_vep_absence(tmp_path):
    from dataclasses import replace
    from decimal import Decimal

    source = dict(regimen="MONOTRIBUTO", componentes={
        "impositivo": "0.00", "previsional": "44082.12", "obra_social": "12343.10"}, total="56425.22")
    record = capture(source, 3)
    assert record["componentes"]["impositivo"] == "0"
    serialized = json.dumps(record)
    assert all(n not in serialized for n in ("44082.12", "12343.10", "56425.22"))
    for invalid in (dict(source, titular="rechazar"), dict(source, total="56425.21")):
        with pytest.raises(ValueError):
            capture(invalid, 3)
    item, _ = demo()[2]
    item = replace(item, candidate=replace(item.candidate, balance=Decimal(record["total"])), portal_lookup=False)
    inbox = tmp_path / "in"
    inbox.mkdir()
    place(inbox, record)
    report = prepare_folder(inbox, (item,), tmp_path / "fiscal-fixture-capture.sqlite3", clock=clock)
    row = report["obligaciones"][0]
    assert row["preparacion"]["estado"] == "Preparado"
    assert row["estado"] == "Evidencia incompleta" and not row["borrador"]


@pytest.mark.parametrize("scenario,state", [
    ("imputado","Pago acreditado"), ("debito_en_curso","Débito en curso"),
    ("vep","Suspendido"), ("parcial","Suspendido"), ("corte_anterior","Suspendido"),
    ("periodo_ajeno","Sin saldo"), ("titular_ajeno","Sin saldo"), ("conflicto","Suspendido"),
])
def test_independent_payment_file_never_promotes_vep_or_wrong_obligation(tmp_path, scenario, state):
    from dataclasses import replace
    from decimal import Decimal

    item, doc = demo()[2]
    is_debit=scenario=="debito_en_curso"
    balance=Decimal(1500 if is_debit else 0)
    item=replace(item,candidate=replace(item.candidate,balance=balance,assessed=Decimal(1500)),
                 portal_lookup=False)
    if not is_debit:
        doc.update(componentes=dict(impositivo="0",previsional="0",obra_social="0"),total="0")
    pay=dict(schema="AM-HUB-PAYMENT-FIXTURE-1",cuit=item.cuit,periodo=item.candidate.key.period,
             formato=item.format,fecha_corte="2026-12-21",referencia="DEMO-PAGO-A",
             tipo_fuente="cuenta_corriente_fixture",estado="imputado",cargo="1500",
             importe_imputado="1500",saldo="0")
    pay.update({
        "debito_en_curso":dict(estado="debito_en_curso",importe_imputado="0",saldo="1500"),
        "vep":dict(tipo_fuente="VEP"),"parcial":dict(importe_imputado="500"),
        "corte_anterior":dict(fecha_corte="2026-12-20"),
        "periodo_ajeno":dict(periodo="2026-11"),"titular_ajeno":dict(cuit="00000000009"),
    }.get(scenario,{}))
    inbox=tmp_path/"in"
    inbox.mkdir()
    place(inbox,doc)
    place(inbox,pay,"pago.json")
    (inbox/"copia.json").write_text(json.dumps(pay,sort_keys=True,indent=2),encoding="utf-8")
    if scenario=="conflicto":
        place(inbox,dict(pay,importe_imputado="123"),"alternativa.json")
    db=tmp_path/"fiscal-fixture-pay.sqlite3"
    report=prepare_folder(inbox,(item,),db,clock=clock)
    row=report["obligaciones"][0]
    assert row["estado"]==state and not row["borrador"] and not row["referencia_vep"]
    assert prepare_folder(inbox,(item,),db,clock=clock)["nuevos_eventos"]==0
