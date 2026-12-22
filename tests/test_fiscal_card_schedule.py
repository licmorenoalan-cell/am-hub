from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import sqlite3
import subprocess
import sys

import pytest

from am_hub_fiscal_card_schedule import demo_config, next_slot, plan, preview_existing_scope, staging_tick, TZ
from am_hub_tax_calendar import encode_metadata, metadata

AT = datetime(2026, 12, 21, 9, tzinfo=TZ)


@pytest.fixture
def config():
    return dict(demo_config(), enabled=True)


def test_seven_routes_and_only_official_catalog_no_legacy_fallback(config):
    def resolve(catalog=None):
        return plan(config["client_id"], config["profile_id"], config["card_ids"], config["clients"],
                    config["profiles"], config["cards"], calendar=catalog, _fixture=True)
    rows, blocks = resolve()
    assert not blocks and len(rows) == 7
    assert {r["key"].tax for r in rows} == {"IVA", "IIBB", "GANANCIAS", "AUTONOMOS", "MONOTRIBUTO"}
    assert all(r["source"].startswith("https://") for r in rows)
    assert not resolve([])[0]
    config["cards"][0]["fecha_limite"] = "2026-12-25"
    config["cards"][0]["id_externo"] = ""
    assert "explícitos" in resolve()[1]["DEMO-TARJETA-1"]


def test_wrong_client_closure_and_conflicting_metadata_are_blocked(config, tmp_path):
    config["cards"][1]["cliente"] = "DEMO-OTRO"
    config["cards"][2]["estado"] = "Finalizada"
    source = metadata(config["cards"][3])
    config["cards"][3]["id_externo"] = encode_metadata(dict(source, terminacion=0))
    config["cards"].append(dict(config["cards"][0], id="DEMO-TARJETA-DUP"))
    config["card_ids"].append("DEMO-TARJETA-DUP")
    db = tmp_path / "fiscal-fixture-card-DEMO-CUENTA.sqlite3"
    report = staging_tick(config, db, clock=lambda: AT)
    assert set(report["bloqueos"]) == {"DEMO-TARJETA-1", "DEMO-TARJETA-2", "DEMO-TARJETA-3",
                                       "DEMO-TARJETA-4", "DEMO-TARJETA-DUP"}
    assert all(not r["borrador"] and r["importe"] is None for r in report["obligaciones"])
    with pytest.raises(ValueError):
        staging_tick(config, tmp_path / "fiscal-fixture-card-DEMO-OTRO.sqlite3", clock=lambda: AT)
    config["profiles"][0]["cuit"] = "20123456789"
    with pytest.raises(ValueError):
        staging_tick(config, db, clock=lambda: AT)


def test_persistence_restart_and_revocation(config, tmp_path):
    db = tmp_path / "fiscal-fixture-card-DEMO-CUENTA.sqlite3"
    path = tmp_path / "scope.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    cmd = [sys.executable, "-m", "am_hub_fiscal_card_schedule", "--config", str(path), "--db", str(db),
           "--at", AT.isoformat()]
    first, second = [json.loads(subprocess.check_output(cmd, timeout=15)) for _ in range(2)]
    assert (first["nuevos_eventos"], second["nuevos_eventos"]) == (7, 0)
    assert all(r["estado"] != "Pago acreditado" and not r["borrador"] for r in first["obligaciones"])
    after = staging_tick(dict(config, enabled=False), db, clock=lambda: AT)
    assert after["nuevos_eventos"] == 7 and not after["habilitado"]
    assert {r["estado"] for r in after["obligaciones"]} == {"Fuera del inventario"}
    with sqlite3.connect(db) as conn:
        assert conn.execute("select count(*) from local_output").fetchone()[0] == 0
        assert conn.execute("select count(*) from validation_scope_event").fetchone()[0] == 2
        assert "00000000019" not in " ".join(r[0] for r in conn.execute("select payload from event"))


def test_existing_shape_uses_exact_account_and_pins_cuit(config, monkeypatch):
    import am_hub_fiscal_card_schedule as schedule
    # No actual CUIT in Git; stub the identity validator only for the production-shaped join test.
    fake = "20-FICTICIO-9"
    monkeypatch.setattr(schedule, "validate_cuit", lambda v: v)
    profile = dict(config["profiles"][0], cuit=fake)
    accounts = [dict(cliente=config["clients"][0]["cliente"], estado="Activo")]
    rows, blocked = preview_existing_scope(profile["id"], profile["cliente"], fake, config["card_ids"],
                                           accounts, [profile], config["cards"])
    assert len(rows) == 7 and not blocked and {r["key"].holder for r in rows} == {profile["id"]}
    for mismatch, roster in (("20-OTHER-9", accounts), (fake, accounts * 2)):
        with pytest.raises(ValueError):
            preview_existing_scope(profile["id"], profile["cliente"], mismatch, config["card_ids"],
                                   roster, [profile], config["cards"])


def test_scheduler_uses_argentina_and_can_cross_midnight():
    local = AT.replace(hour=23, minute=45)
    assert next_slot(local.astimezone(timezone.utc), 0, 15) == (local + timedelta(days=1)).replace(hour=0, minute=15)
    assert next_slot(AT, 9, 0) == AT


def test_multi_client_same_tax_and_period_no_cross_scope_or_auto_authorization(config, tmp_path):
    a = config
    b = demo_config()
    b.update(enabled=True, client_id="DEMO-SEGUNDA", profile_id="DEMO-FICHA-B")
    b["clients"] = [{"id": b["client_id"], "cliente": b["client_id"], "estado": "Activo"}]
    b["profiles"] = [{"id": b["profile_id"], "cliente": b["client_id"], "cuit": "00000000027"}]
    b_card = dict(b["cards"][0], id="DEMO-TARJETA-B", cliente=b["client_id"])
    b.update(cards=[b_card, a["cards"][0]], card_ids=[b_card["id"], a["cards"][0]["id"]])
    a["cards"].append(b_card)
    a["card_ids"] = a["card_ids"][:1]  # Other cards exist but none enters implicitly.
    db_a = tmp_path / "fiscal-fixture-card-DEMO-CUENTA.sqlite3"
    db_b = tmp_path / "fiscal-fixture-card-DEMO-SEGUNDA.sqlite3"
    result_a = staging_tick(a, db_a, clock=lambda: AT)
    result_b = staging_tick(b, db_b, clock=lambda: AT)
    assert len(result_a["obligaciones"]) == len(result_b["obligaciones"]) == 1
    row_a, row_b = result_a["obligaciones"][0], result_b["obligaciones"][0]
    assert (row_a["tax"], row_a["period"]) == (row_b["tax"], row_b["period"])
    assert row_a["id"] != row_b["id"] and row_a["holder"] != row_b["holder"]
    assert result_b["bloqueos"] == {a["card_ids"][0]: "Tarjeta no encontrada de forma única en esta cuenta."}
    renamed = deepcopy(a)
    renamed["profiles"][0]["cuit"] = "00000000027"
    with pytest.raises(ValueError, match="vínculo verificable"):
        staging_tick(renamed, db_a, clock=lambda: AT)
    with pytest.raises(ValueError, match="Diario"):
        staging_tick(b, db_a, clock=lambda: AT)
    assert staging_tick(dict(a, enabled=False), db_a, clock=lambda: AT)["nuevos_eventos"] == 1
    assert staging_tick(b, db_b, clock=lambda: AT)["nuevos_eventos"] == 0
    with sqlite3.connect(db_b) as connection:
        assert connection.execute("SELECT count(*) FROM current_result").fetchone()[0] == 1
