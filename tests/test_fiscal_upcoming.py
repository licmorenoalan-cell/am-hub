from copy import deepcopy

import pytest

from am_hub_fiscal_upcoming import project_upcoming
from am_hub_tax_calendar import encode_metadata, load_calendar, metadata

OWNER = "DEMO-CUENTA"
FICHA = "DEMO-FICHA"
# Synthetic CUIT with valid check digit ending 6.
CUIT = "00000000086"


def card(tax="IVA", period="2026-11", occurrence=1, **changes):
    juris = "NACIONAL" if tax == "IVA" else "BUENOS AIRES"
    return dict(dict(id=f"DEMO-{tax}-{period}", cliente=OWNER, estado="Pendiente",
                     recurrente="Sí", serie_id=f"DEMO-SERIE-{tax}", frecuencia="Mensual",
                     intervalo=1, ocurrencia=occurrence,
                     id_externo=encode_metadata(dict(impuesto=tax, obligacion="MENSUAL",
                                                     jurisdiccion=juris, periodo=period, terminacion=6))),
                **changes)


def project(cards, ids=None, **kwargs):
    params = dict(client_id=OWNER, profile_id=FICHA,
                  card_ids=ids if ids is not None else [cards[0]["id"]],
                  clients=[dict(id=OWNER, cliente=OWNER, estado="Activo")],
                  profiles=[dict(id=FICHA, cliente=OWNER, cuit=CUIT)],
                  cards=cards, inventory_complete=True, _fixture=True)
    params.update(kwargs)
    return project_upcoming(**params)


def test_open_november_projects_both_december_routes_without_closure_or_evidence_copy():
    iva = card(acuse="DEMO-ACUSE", pago="Acreditado", checklist=[True])
    iibb = card("IIBB", estado="En revisión", borrador="DEMO-DRAFT")
    inventory = [iva, iibb, dict(id="DEMO-CREATIVIDAD", cliente=OWNER, tarea="Editar diseño",
                                 categoria="Marketing", estado="Pendiente")]
    before = deepcopy(inventory)
    rows, blocked = project(inventory, [iva["id"], iibb["id"]])
    assert not blocked
    results = {r["impuesto"]: r for r in rows}
    assert set(results) == {"IVA", "IIBB"}
    assert results["IVA"]["estado"] == "fecha_oficial_pendiente"
    assert results["IVA"]["fecha_limite"] == results["IVA"]["fuente"] == ""
    assert results["IVA"]["motivo_fecha"] == "Calendario oficial no disponible"
    assert results["IIBB"]["estado"] == "proyectada"
    assert results["IIBB"]["fecha_limite"] == "2027-01-21"
    assert results["IIBB"]["fuente"].startswith("https://")
    for row in rows:
        assert (row["periodo_origen"], row["periodo"], row["ocurrencia"]) == ("2026-11", "2026-12", 2)
        assert row["presentacion"] == "No inferida" and row["pago"] == "No inferido"
        assert row["aviso"] == "No inferido" and not row["crear"] and not row["cerrar"]
        assert not {"acuse", "borrador", "checklist"}.intersection(row)
    assert inventory == before


@pytest.mark.parametrize("state", ["Pendiente", "Finalizada"])
def test_existing_successor_is_shown_even_if_closed(state):
    old = card("IIBB")
    new = card("IIBB", "2026-12", 2, estado=state)
    rows, blocked = project([old, new])
    assert not blocked
    assert rows[0]["estado"] == "existente" and rows[0]["tarjeta_existente"] == new["id"]
    assert rows[0]["presentacion"] == "No inferida" and not rows[0]["crear"]


@pytest.mark.parametrize("correction", [
    {"serie_id": "DEMO-OTRA"},
    {"ocurrencia": 3},
    {"id": "DEMO-IIBB-2026-11"},
])
def test_target_period_with_conflicting_identity_is_not_treated_as_safe_existing(correction):
    old = card("IIBB")
    new = card("IIBB", "2026-12", 2, **correction)
    rows, blocked = project([old, new])
    assert (blocked or rows[0]["estado"] == "revision_requerida")
    assert not any(row["crear"] for row in rows)


def test_duplicate_and_later_gap_and_unknown_legacy_hold():
    old = card("IIBB")
    new = card("IIBB", "2026-12", 2)
    for inventory in ([old, new, dict(new, id="DEMO-DUPLICADA")],
                      [old, card("IIBB", "2027-01", 3)],
                      [old, dict(id="DEMO-LEGADO", cliente=OWNER, tarea="IVA")]):
        rows, blocked = project(inventory)
        assert not blocked and rows[0]["estado"] == "revision_requerida"
        assert not rows[0]["crear"]


def test_other_client_cannot_suppress_or_be_disclosed():
    old = card("IIBB")
    unrelated = card("IIBB", "2026-12", 2, cliente="DEMO-AJENO", id="DEMO-AJENO")
    rows, blocked = project([old, unrelated])
    assert not blocked and rows[0]["estado"] == "proyectada"
    assert "DEMO-AJENO" not in str(rows)


@pytest.mark.parametrize("change", [
    {"frecuencia": "Semestral"}, {"intervalo": 2}, {"ocurrencia": 0}, {"ocurrencia": True},
])
def test_unsupported_cadence_holds(change):
    old = card("IIBB", **change)
    rows, blocked = project([old])
    assert not rows and old["id"] in blocked


def test_december_to_january_uses_period_not_date_and_missing_calendar_holds():
    old = card("IIBB", "2026-12", 2, fecha_limite="incorrecta")
    rows, blocked = project([old])
    assert not blocked and rows[0]["periodo"] == "2027-01"
    # No assumption about published January ARBA entries.
    if rows[0]["fecha_limite"]:
        assert rows[0]["fuente"]
    else:
        assert rows[0]["estado"] == "fecha_oficial_pendiente"


def test_no_scope_or_partial_inventory_or_nonfiscal_anchor():
    old = card()
    with pytest.raises(ValueError, match="inventario completo"):
        project([old], inventory_complete=False)
    with pytest.raises(ValueError, match="ficha"):
        project([old], profile_id="DEMO-OTRA")
    marketing = dict(id="DEMO-MARKETING", cliente=OWNER, tarea="Diseño", categoria="Marketing",
                     estado="Pendiente", recurrente="Sí", frecuencia="Mensual", intervalo=1)
    rows, blocked = project([marketing])
    assert not rows and marketing["id"] in blocked


def test_ambiguous_official_date_remains_pending():
    old = card("IIBB")
    catalog = load_calendar()
    existing = next(r for r in catalog if r["impuesto"] == "IIBB"
                    and r["jurisdiccion"] == "BUENOS AIRES" and r["periodo"] == "2026-12"
                    and 6 in r["terminaciones"])
    rows, blocked = project([old], calendar=[*catalog, existing])
    assert not blocked and rows[0]["estado"] == "fecha_oficial_pendiente"
    assert rows[0]["fecha_limite"] == rows[0]["fuente"] == ""
    assert rows[0]["motivo_fecha"] == "Calendario oficial ambiguo"


def test_duplicate_origin_hidden_in_closed_other_series_and_malformed_occurrence_hold():
    old = card("IIBB")
    dup = dict(old, id="DEMO-DUP", serie_id="DEMO-OTRA", estado="Finalizada")
    invalid = card("IIBB", "2026-10", 1, id="DEMO-INVALID", ocurrencia="")
    for inventory in ([old, dup], [old, invalid]):
        rows, blocked = project(inventory)
        assert not blocked and rows[0]["estado"] == "revision_requerida"


def test_closed_origin_and_open_competing_series_are_not_projected_as_ready():
    old = card("IIBB", estado="Finalizada")
    rows, blocked = project([old])
    assert not rows and old["id"] in blocked
    old = card("IIBB")
    other = card("IIBB", "2026-10", 1, serie_id="DEMO-OTRA")
    rows, blocked = project([old, other])
    assert not blocked and rows[0]["estado"] == "revision_requerida"


def test_partial_fiscal_identity_or_malformed_closed_target_fail_closed():
    old = card("IIBB")
    partial = dict(old, id="DEMO-PARTIAL", serie_id="DEMO-OTRA", estado="Finalizada",
                   id_externo=encode_metadata({"impuesto": "IIBB", "periodo": "2026-12"}))
    target = card("IIBB", "2026-12", 2, serie_id="DEMO-OTRA", estado="Finalizada")
    wrong = metadata(target)
    wrong["periodo"] = "2026-99"
    target["id_externo"] = encode_metadata(wrong)
    for inventory in ([old, partial], [old, target]):
        rows, blocked = project(inventory)
        assert not blocked and rows[0]["estado"] == "revision_requerida"


def test_admin_preview_reuses_snapshot_and_does_not_offer_write(monkeypatch):
    from unittest.mock import MagicMock
    from am_hub_fiscal_upcoming_ui import render_upcoming_preview
    from am_hub_fiscal_onboarding_ui import render_fiscal_onboarding
    from am_hub_fiscal_upcoming import project_upcoming as original
    import am_hub_fiscal_upcoming_ui as ui
    import am_hub_onboarding_store as store

    old = card("IIBB")
    successor = card("IIBB", "2026-12", 2, estado="Finalizada")
    snapshot = {"clients": [{"cliente": OWNER, "estado": "Activo"}],
                "profiles": [{"id": FICHA, "cliente": OWNER, "cuit": CUIT}],
                "tasks": [old, successor], "fingerprint": "fixture"}
    before = deepcopy(snapshot)
    monkeypatch.setattr(ui, "project_upcoming", lambda *a, **kw: original(*a, **kw, _fixture=True))
    reader = MagicMock(return_value=snapshot)
    writer = MagicMock(side_effect=AssertionError("unexpected write"))
    monkeypatch.setattr(store, "snapshot_onboarding", reader)
    monkeypatch.setattr(store, "apply_plan", writer)
    st = MagicMock()
    st.session_state = {"role": "admin_general"}
    st.checkbox.return_value = True
    st.selectbox.return_value = OWNER
    st.multiselect.return_value = [old["id"]]
    render_fiscal_onboarding(st, object())
    reader.assert_called_once()
    writer.assert_not_called()
    st.button.assert_not_called()
    data = st.dataframe.call_args.args[0]
    assert data[0]["estado"] == "existente" and data[0]["periodo"] == "2026-12"
    assert CUIT not in repr(data) and snapshot == before
    for role in ["admin", "cliente", "equipo", ""]:
        untrusted = MagicMock()
        untrusted.session_state = {"role": role}
        render_upcoming_preview(untrusted, snapshot)
        untrusted.selectbox.assert_not_called()
        untrusted.dataframe.assert_not_called()


def test_admin_preview_stops_on_name_alias_before_projector(monkeypatch):
    from unittest.mock import MagicMock
    import am_hub_fiscal_upcoming_ui as ui

    projector = MagicMock(side_effect=AssertionError("ambiguous account"))
    monkeypatch.setattr(ui, "project_upcoming", projector)
    snapshot = dict(clients=[dict(cliente=OWNER, estado="Activo"),
                             dict(cliente=OWNER.lower(), estado="Activo")],
                    profiles=[dict(cliente=OWNER, id=FICHA, cuit=CUIT)],
                    tasks=[card()])
    st = MagicMock()
    st.session_state = {"role": "admin_general"}
    st.selectbox.return_value = OWNER
    ui.render_upcoming_preview(st, snapshot)
    projector.assert_not_called()
    st.warning.assert_called_once()
