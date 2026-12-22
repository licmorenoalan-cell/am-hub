from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from am_hub_fiscal_draft_pipeline import Scope, run
from am_hub_fiscal_route_delivery import SCENARIOS, prepare, preview_delivery
from am_hub_fiscal_dispatch import ART
from am_hub_fiscal_pilot import Obligation


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_all_routes_pass_through_evidence_and_persistent_draft_once(scenario):
    report = preview_delivery(scenario)
    assert len(report["rutas"]) == 7 and not report["escrituras_externas"]
    for row in report["rutas"]:
        if scenario == "Falta evidencia":
            assert row["borrador"] == "Bloqueado" and row["borradores"] == 0 and not row["adjuntos"]
            assert "acuse" in row["motivo"] if row["impuesto"] in ("IVA", "IIBB") else "VEP" in row["motivo"]
            continue
        assert row["antes_del_horario"] == "Programado"
        assert row["borrador"] == row["reejecucion"] == "Borrador verificado · no enviado"
        assert row["borradores"] == 1
        expected = {"ddjj", "acuse"} if row["impuesto"] in ("IVA", "IIBB") else {"constancia"}
        assert set(row["adjuntos"]) == expected | ({"vep"} if scenario == "A pagar" else set())


def test_non_iva_rejects_external_mailbox_before_access(tmp_path):
    scope = Scope("DEMO-FICHA", "00000000019", "2026-11", "1", "fixture@example.com", "IIBB", "CABA")
    external = SimpleNamespace(config=SimpleNamespace(account_id="1"))
    with pytest.raises(ValueError, match="solo está habilitada en simulación"):
        run(tmp_path/"fiscal-draft-journal.sqlite3", scope, None, {}, {}, external, date(2026,12,23))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("components", [None, {"impositivo": Decimal("20.42")},
    {"impositivo": Decimal("5"), "previsional": Decimal("5"), "obra_social": Decimal("5")}])
def test_mono_blocks_missing_or_unreconciled_components_even_with_vep(components):
    day = date(2026, 12, 21)
    row = {"key": Obligation("DEMO-1", "MONOTRIBUTO", "NACIONAL", "2026-12"), "due": day}
    state, pack = prepare(row, datetime.combine(day, datetime.min.time(), ART), "A pagar",
                          mono_components=components)
    assert pack is None and "tres componentes" in state["motivo"]
