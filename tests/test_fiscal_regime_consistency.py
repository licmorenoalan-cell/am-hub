from copy import deepcopy
from datetime import datetime

import pytest

from am_hub_fiscal_acquisition_queue import build_acquisition_plan
from am_hub_fiscal_onboarding import reconcile_documented_coverage
from am_hub_fiscal_rollover import propose
from am_hub_fiscal_stage_key import ART
from am_hub_tax_calendar import metadata
from test_fiscal_acquisition_queue import item, snapshot
from test_fiscal_rollover import pg

NOW = datetime(2027, 1, 1, 10, tzinfo=ART)
LOCAL = [
    ("CABA", "AGIP - CABA", "Ingresos Brutos local CABA (régimen general)"),
    ("BUENOS AIRES", "ARBA - Buenos Aires", "Ingresos Brutos local Buenos Aires (régimen general)"),
]


def rollover(s):
    return propose(s, role="admin_general", allowed={s["clients"][0]["cliente"]}, today=NOW.date())


def agenda(s):
    return build_acquisition_plan(s, role="admin_general", allowed={s["clients"][0]["cliente"]}, now=NOW)


def coverage(s, tax):
    return reconcile_documented_coverage(
        s["clients"][0]["cliente"], s["profiles"][0]["cuit"], tax, "2026-11",
        clients=s["clients"], profiles=s["profiles"], tasks=s["tasks"],
    )


def source(jurisdiction, label, *, regime="Local", obligation="MENSUAL"):
    s = snapshot(item("IIBB", obligation, jurisdiction, "2026-11", "A",
                      iibb_regimen=regime, iibb_jurisdiccion=label))
    s["tasks"][0].update(ocurrencia="1", tarea="IIBB mensual", categoria="Ingresos Brutos")
    return s


@pytest.mark.parametrize("jurisdiction,label,tax", LOCAL)
def test_full_alias_same_legal_route_in_three_readonly_views(jurisdiction, label, tax):
    s = source(jurisdiction, label)
    before = deepcopy(s)
    canonical = deepcopy(s)
    canonical["profiles"][0]["iibb_jurisdiccion"] = jurisdiction
    alias, = rollover(s)
    plain, = rollover(canonical)
    assert alias.status == plain.status == "Lista"
    assert alias.target == plain.target == "2026-12"
    assert alias.due == plain.due and alias.source == plain.source and alias.due
    assert metadata(alias.new)["jurisdiccion"] == jurisdiction
    # Different raw profile values still produce different CAS revisions.
    assert alias.revision != plain.revision
    assert alias.new == plain.new
    assert coverage(s, tax) == coverage(canonical, tax) == dict(
        estado="cobertura_identificada", nombres_a_revisar=(), autorizado=False)
    # Prior month overdue still held; new projected own card has correct
    # legal date but is never marked executed or positively evidenced.
    next_only = deepcopy(s)
    next_only["tasks"].append(dict(alias.new, id="successor"))
    a, = [p for p in agenda(next_only)["plans"] if p["display"]["Período"] == "2026-12"]
    assert a["display"]["Estado plan"] == "Requiere adquisición supervisada"
    assert a["display"]["Vencimiento oficial"] == alias.due
    assert a["display"]["Ejecución"] == "No programada"
    assert a["display"]["DDJJ/acuse"] == "No verificado"
    assert a["display"]["Pago"] == "No verificado"
    assert rollover(next_only)[0].status == "Existente"
    assert s == before


@pytest.mark.parametrize("jurisdiction,label,tax", LOCAL)
@pytest.mark.parametrize("change", ("missing", "wrong", "partial", "mixed", "regime", "cm"))
def test_incompatible_or_missing_label_remains_hold(jurisdiction, label, tax, change):
    s = source(jurisdiction, label)
    profile = s["profiles"][0]
    if change == "missing":
        profile["iibb_jurisdiccion"] = ""
    elif change == "wrong":
        profile["iibb_jurisdiccion"] = next(x[1] for x in LOCAL if x[0] != jurisdiction)
    elif change == "partial":
        profile["iibb_jurisdiccion"] = label.split(" - ")[0]
    elif change == "mixed":
        profile["iibb_jurisdiccion"] = label + " / otra jurisdicción"
    elif change == "regime":
        profile["iibb_regimen"] = ""
    else:
        profile["iibb_regimen"] = "Convenio Multilateral"
    before = deepcopy(s)
    p, = rollover(s)
    assert p.status == "Bloqueada" and p.new is None
    a, = agenda(s)["plans"]
    assert a["display"]["Estado plan"] == "HOLD"
    assert a["display"]["Vencimiento oficial"] == "No verificado"
    expected = "regimen_sin_confirmar" if change in {"missing", "regime"} else "regimen_no_coincide"
    assert coverage(s, tax) == dict(estado=expected,nombres_a_revisar=(),autorizado=False)
    assert s == before


@pytest.mark.parametrize("jurisdiction,label,tax", LOCAL)
def test_valid_label_does_not_remove_legacy_or_duplicate_hold(jurisdiction, label, tax):
    s = source(jurisdiction, label)
    s["tasks"].append(dict(s["tasks"][0], id="legacy", id_externo=""))
    p, = rollover(s)
    assert p.status == "Bloqueada" and p.new is None
    assert coverage(s, tax)["estado"] == "tarjeta_ambigua"
    assert agenda(s)["plans"][0]["display"]["Estado plan"] == "HOLD"
    s["tasks"][-1]["id_externo"] = s["tasks"][0]["id_externo"]
    assert all(p.status == "Bloqueada" for p in rollover(s))
    assert coverage(s, tax)["estado"] == "tarjeta_ambigua"
    assert not agenda(s)["plans"]


@pytest.mark.parametrize("jurisdiction,label,tax", LOCAL)
def test_local_label_does_not_become_cm_sede(jurisdiction, label, tax):
    s = source("COMARB", label, regime="Convenio Multilateral", obligation="CM03")
    p, = rollover(s)
    assert p.status == "Bloqueada" and p.new is None
    a, = agenda(s)["plans"]
    assert a["display"]["Estado plan"] == "HOLD"
    assert a["display"]["Vencimiento oficial"] == "No verificado"
    assert coverage(s, "Convenio Multilateral (CM03)")["estado"] == "regimen_no_coincide"


@pytest.mark.parametrize("jurisdiction,label,tax", LOCAL)
def test_postgres_preview_preserves_alias_and_no_writer_if_disabled(pg, monkeypatch, jurisdiction, label, tax):
    from sqlalchemy import text
    from am_hub_fiscal_rollover import read_preview, apply_one, FLAG

    s = source(jurisdiction, label)
    with pg.begin() as conn:
        conn.execute(text("UPDATE fiscal_clientes SET iibb_regimen=:regime,iibb_jurisdiccion=:label"),
                     dict(regime="Local", label=label))
        conn.execute(text("UPDATE tareas SET id_externo=:metadata,fecha_limite=:due,tarea=:task,categoria=:category"),
                     dict(metadata=s["tasks"][0]["id_externo"], due=s["tasks"][0]["fecha_limite"],
                          task="IIBB mensual", category="Ingresos Brutos"))
    with pg.connect() as conn:
        before = conn.execute(text("SELECT * FROM fiscal_clientes")).mappings().one()
        prior = conn.execute(text("SELECT * FROM tareas")).mappings().one()
    p, = read_preview(pg, role="admin_general")
    assert p.status == "Lista" and metadata(p.new)["jurisdiccion"] == jurisdiction
    monkeypatch.delenv(FLAG, raising=False)
    with pytest.raises(PermissionError):
        apply_one(pg, role="admin_general", actor="fixture", approved=True,
                  card=p.card, revision=p.revision, active_admin=lambda _: True)
    with pg.connect() as conn:
        assert conn.execute(text("SELECT * FROM fiscal_clientes")).mappings().one() == before
        assert conn.execute(text("SELECT * FROM tareas")).mappings().one() == prior
