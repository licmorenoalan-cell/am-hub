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
    assert results["IVA"]["estado"] == "proyectada"
    assert results["IVA"]["fecha_limite"] == "2027-01-21"
    assert results["IVA"]["fuente"] == "https://seti.afip.gob.ar/av/seleccionVencimientos.do"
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


def test_admin_preview_uses_dedicated_snapshot_and_does_not_offer_write(monkeypatch):
    from unittest.mock import MagicMock
    from am_hub_fiscal_upcoming_ui import render_upcoming_from_store
    from am_hub_fiscal_upcoming import project_upcoming as original
    import am_hub_fiscal_upcoming_ui as ui
    import am_hub_fiscal_upcoming_store as store
    import am_hub_onboarding_store as writers

    old = card("IIBB")
    successor = card("IIBB", "2026-12", 2, estado="Finalizada")
    snapshot = {"clients": [{"cliente": OWNER, "estado": "Activo"}],
                "profiles": [{"id": FICHA, "cliente": OWNER, "cuit": CUIT}],
                "tasks": [old, successor]}
    before = deepcopy(snapshot)
    monkeypatch.setattr(ui, "project_upcoming", lambda *a, **kw: original(*a, **kw, _fixture=True))
    reader = MagicMock(return_value=snapshot)
    writer = MagicMock(side_effect=AssertionError("unexpected write"))
    monkeypatch.setattr(store, "snapshot_upcoming", reader)
    monkeypatch.setattr(writers, "apply_plan", writer)
    st = MagicMock()
    st.session_state = {"role": "admin_general"}
    st.selectbox.return_value = OWNER
    st.multiselect.return_value = [old["id"]]
    render_upcoming_from_store(st, object())
    reader.assert_called_once()
    writer.assert_not_called()
    st.button.assert_not_called()
    data = st.dataframe.call_args.args[0]
    assert data[0]["estado"] == "existente" and data[0]["periodo"] == "2026-12"
    assert CUIT not in repr(data) and snapshot == before
    for role in ["admin", "cliente", "equipo", ""]:
        untrusted = MagicMock()
        untrusted.session_state = {"role": role}
        render_upcoming_from_store(untrusted, snapshot)
        untrusted.selectbox.assert_not_called()
        untrusted.dataframe.assert_not_called()
    reader.assert_called_once()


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


@pytest.mark.parametrize("state", ["ERROR", "", "INVALIDO", None])
def test_unknown_administrative_origin_and_successor_are_held(state):
    old = card("IIBB", estado=state)
    rows, blocked = project([old])
    assert not rows and old["id"] in blocked
    old = card("IIBB")
    successor = card("IIBB", "2026-12", 2, estado=state)
    rows, blocked = project([old, successor])
    assert not blocked and rows[0]["estado"] == "revision_requerida"


@pytest.mark.parametrize("alias", ["demo-cuenta", " DEMO-CUENTA ", "ＤＥＭＯ-ＣＵＥＮＴＡ"])
def test_alias_successor_hidden_under_other_spelling_is_held(alias):
    old = card("IIBB")
    successor = card("IIBB", "2026-12", 2, cliente=alias, estado="Finalizada")
    rows, blocked = project([old, successor])
    assert not blocked and rows[0]["estado"] == "revision_requerida"
    assert alias not in str(rows) or alias == OWNER


@pytest.mark.parametrize("history", [
    [card("IIBB", "2026-08", 1), card("IIBB", "2026-09", 1)],
    [card("IIBB", "2026-08", 1), card("IIBB", "2026-08", 2, id="DEMO-REPEATED")],
    [card("IIBB", "2026-08", 1), card("IIBB", "2026-09", 3)],
])
def test_history_requires_unique_and_consistent_month_occurrence_distance(history):
    old = card("IIBB", occurrence=4)
    rows, blocked = project([old, *history])
    assert not blocked and rows[0]["estado"] == "revision_requerida"


def test_sparse_consistent_history_does_not_require_archived_intermediate():
    old = card("IIBB", occurrence=4)
    prior = card("IIBB", "2026-08", 1, estado="Finalizada")
    rows, blocked = project([old, prior])
    assert not blocked and rows[0]["estado"] == "proyectada" and rows[0]["ocurrencia"] == 5


def test_snapshot_read_only_consistent_three_minimal_selects_and_missing_table():
    from unittest.mock import MagicMock
    from am_hub_fiscal_upcoming_store import snapshot_upcoming
    from am_hub_fiscal_upcoming_ui import render_upcoming_from_store
    engine = MagicMock()
    engine.dialect.name = "postgresql"
    conn = engine.connect.return_value.__enter__.return_value
    conn.execute.return_value.mappings.return_value = []
    assert snapshot_upcoming(engine) == {"clients": [], "profiles": [], "tasks": []}
    queries = [str(call.args[0]) for call in conn.execute.call_args_list]
    assert queries[0] == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    assert queries[1].startswith("SET LOCAL statement_timeout")
    assert len(queries) == 5 and all(q.startswith("SELECT ") for q in queries[2:])
    assert not any("SELECT *" in q or "email_destinatarios" in q or "contenido_base64" in q for q in queries)
    conn.commit.assert_not_called()
    conn.execute.side_effect = RuntimeError("private table missing")
    st = MagicMock()
    st.session_state = {"role": "admin_general"}
    render_upcoming_from_store(st, engine)
    st.warning.assert_called_once()
    assert "private table" not in str(st.warning.call_args)
    st.selectbox.assert_not_called()


def test_host_admin_readonly_branch_bypasses_bootstrap_and_writer(monkeypatch):
    import ast
    from pathlib import Path
    from unittest.mock import MagicMock
    import am_hub_fiscal_upcoming_ui as ui
    import am_hub_fiscal_onboarding_ui as onboarding
    from am_hub_onboarding_store import apply_plan

    source = ast.parse(Path("app.py").read_text())
    node = next(n for n in source.body if isinstance(n, ast.FunctionDef) and n.name == "render_onboarding_cliente")
    preview = MagicMock()
    writer = MagicMock(side_effect=AssertionError("unexpected onboarding"))
    monkeypatch.setattr(ui, "render_upcoming_from_store", preview)
    monkeypatch.setattr(onboarding, "render_fiscal_onboarding", writer)
    st = MagicMock()
    st.session_state = {"role": "admin_general"}
    st.radio.return_value = "Contabilidad / gestión"
    st.checkbox.return_value = True
    ddl = MagicMock(side_effect=AssertionError("unexpected DDL"))
    engine = MagicMock()
    contact = MagicMock(side_effect=AssertionError("unexpected contact flow"))
    ns = dict(st=st, header=MagicMock(), clientes_visibles_para_usuario=contact,
              usar_postgres=lambda: True, get_postgres_engine=lambda: engine,
              asegurar_tablas_fiscales=ddl)
    exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), ns)
    ns["render_onboarding_cliente"]()
    preview.assert_called_once_with(st, engine)
    contact.assert_not_called()
    ddl.assert_not_called()
    writer.assert_not_called()
    for role in ["cliente", "equipo", "lali", "jaz"]:
        st.session_state["role"] = role
        ns["render_onboarding_cliente"]()
    preview.assert_called_once()
    ddl.assert_not_called()
    writer.assert_not_called()


def test_ui_full_snapshot_alias_successor_is_not_hidden(monkeypatch):
    from unittest.mock import MagicMock
    import am_hub_fiscal_upcoming_ui as ui
    from am_hub_fiscal_upcoming import project_upcoming as original
    old = card("IIBB")
    successor = card("IIBB", "2026-12", 2, cliente="demo-cuenta", estado="Finalizada")
    snapshot = dict(clients=[dict(cliente=OWNER, estado="Activo")],
                    profiles=[dict(cliente=OWNER, id=FICHA, cuit=CUIT)],
                    tasks=[old, successor])
    monkeypatch.setattr(ui, "project_upcoming", lambda *a, **kw: original(*a, **kw, _fixture=True))
    st = MagicMock()
    st.session_state = {"role": "admin_general"}
    st.selectbox.return_value = OWNER
    st.multiselect.return_value = [old["id"]]
    ui.render_upcoming_preview(st, snapshot)
    data = st.dataframe.call_args.args[0]
    assert data[0]["estado"] == "revision_requerida"
    assert "demo-cuenta" not in str(data) and successor["id"] not in str(data)


def test_existing_successor_id_must_be_unique_across_complete_inventory():
    old = card("IIBB")
    successor = card("IIBB", "2026-12", 2, estado="Finalizada")
    foreign = dict(successor, cliente="DEMO-AJENO")
    rows, blocked = project([old, successor, foreign])
    assert not blocked and rows[0]["estado"] == "revision_requerida"
    assert rows[0]["tarjeta_existente"] is None and "DEMO-AJENO" not in str(rows)


def test_diagnose_closed_legacy_missing_identity_without_inferring_period():
    from am_hub_fiscal_upcoming import diagnose_upcoming_inventory
    legacy = card("IVA", "2026-09", 1, estado="Finalizada", id_externo="",
                  categoria="IVA", descripcion="Período: septiembre 2026. CUIT PRIVADO-DEMO",
                  fecha_limite="2026-10-22", tarea="Liquidación mensual IVA")
    old = card("IVA", "2026-11", 3)
    iibb = card("IIBB", "2026-11", 3)
    marketing = dict(id="DEMO-MARKETING", cliente=OWNER, categoria="Marketing",
                     tarea="Creatividad", estado="Pendiente")
    inventory = [legacy, old, iibb, marketing]
    before = deepcopy(inventory)
    rows, blocked = project(inventory, [old["id"], iibb["id"]])
    assert not blocked and all(r["estado"] == "revision_requerida" for r in rows)
    diagnostics = diagnose_upcoming_inventory(OWNER, inventory, inventory_complete=True, _fixture=True)
    assert len(diagnostics) == 1
    result = diagnostics[0]
    assert result["tarjeta"] == legacy["id"] and result["categoria"] == "IVA"
    assert result["estado"] == "Finalizada" and result["impuesto"] == "Sin identificar"
    assert all(result[f"campo_{field}"] == "Falta" for field in
               ["impuesto", "obligacion", "jurisdiccion", "periodo"])
    assert result["campo_serie"] == result["campo_ocurrencia"] == "Presente"
    assert "bloquea deduplicación" in result["motivo"]
    assert "septiembre" not in str(diagnostics) and "CUIT" not in str(diagnostics)
    assert "2026-10-22" not in str(diagnostics) and inventory == before


def test_diagnose_partial_identity_invalid_fields_and_unknown_state_not_raw():
    from am_hub_fiscal_upcoming import diagnose_upcoming_inventory
    source = card("IVA", estado="ESTADO PRIVADO", serie_id="", ocurrencia=False,
                  categoria="CATEGORIA PRIVADA",
                  id_externo=encode_metadata(dict(impuesto="IVA", obligacion=789,
                                                   periodo="PRIVADO", jurisdiccion=None)))
    rows = diagnose_upcoming_inventory(OWNER, [source], inventory_complete=True, _fixture=True)
    row = rows[0]
    assert row["campo_impuesto"] == "Presente" and row["campo_obligacion"] == "Inválido"
    assert row["campo_jurisdiccion"] == "Falta" and row["campo_periodo"] == "Inválido"
    assert row["campo_serie"] == "Falta" and row["campo_ocurrencia"] == "Inválido"
    assert row["estado"] == "Desconocido" and "PRIVADO" not in str(rows)


def test_diagnostics_never_display_foreign_alias_or_duplicate_row():
    from am_hub_fiscal_upcoming import diagnose_upcoming_inventory
    own = card("IIBB")
    alias = card("IIBB", "2026-12", 2, cliente=OWNER.lower(), estado="Finalizada",
                 id="DEMO-ALIAS-FOREIGN")
    foreign = dict(own, cliente="DEMO-TERCERO")
    valid_other = card("IVA", cliente="DEMO-TERCERO", id="DEMO-OTHER-ID")
    rows = diagnose_upcoming_inventory(OWNER, [own, alias, foreign, valid_other],
                                       inventory_complete=True, _fixture=True)
    assert len(rows) == 1 and rows[0]["tarjeta"] == "ID no verificable"
    assert own["id"] not in str(rows)
    assert "no verificable de forma única" in rows[0]["motivo"]
    assert "Identidad de cuenta ambigua" in rows[0]["motivo"]
    assert all(value not in str(rows) for value in [OWNER.lower(), "DEMO-TERCERO", "DEMO-ALIAS-FOREIGN", "DEMO-OTHER-ID"])


def test_diagnose_only_complete_inventory_and_does_not_echo_nonconforming_id():
    from am_hub_fiscal_upcoming import diagnose_upcoming_inventory
    old = card(id="RAW-PRIVATE-IDENTIFIER", id_externo="", categoria="IVA")
    with pytest.raises(ValueError, match="inventario completo"):
        diagnose_upcoming_inventory(OWNER, [old])
    rows = diagnose_upcoming_inventory(OWNER, [old], inventory_complete=True)
    assert rows[0]["tarjeta"] == "ID no verificable"
    assert "RAW-PRIVATE-IDENTIFIER" not in str(rows)
    assert diagnose_upcoming_inventory(OWNER, [card()], inventory_complete=True, _fixture=True) == []


def test_diagnostics_admin_ui_reads_once_no_save_even_without_selected_origins(monkeypatch):
    from unittest.mock import MagicMock
    import am_hub_fiscal_upcoming_ui as ui
    import am_hub_fiscal_upcoming_store as store
    import am_hub_onboarding_store as writers
    legacy = card("IVA", "2026-09", 1, estado="Finalizada", id_externo="", categoria="IVA", tarea="IVA")
    snapshot = dict(clients=[dict(cliente=OWNER, estado="Activo")],
                    profiles=[dict(cliente=OWNER, id=FICHA, cuit=CUIT)],
                    tasks=[legacy, card("IVA", "2026-11", 3)])
    before = deepcopy(snapshot)
    reader = MagicMock(return_value=snapshot)
    writer = MagicMock(side_effect=AssertionError("unexpected writer"))
    projector = MagicMock(side_effect=AssertionError("no selected origins"))
    monkeypatch.setattr(store, "snapshot_upcoming", reader)
    monkeypatch.setattr(writers, "apply_plan", writer)
    monkeypatch.setattr(ui, "project_upcoming", projector)
    from am_hub_fiscal_upcoming import diagnose_upcoming_inventory as diagnostic
    monkeypatch.setattr(ui, "diagnose_upcoming_inventory", lambda *a, **kw: diagnostic(*a, **kw, _fixture=True))
    st = MagicMock()
    st.session_state = {"role": "admin_general"}
    st.selectbox.return_value = OWNER
    st.multiselect.return_value = []
    ui.render_upcoming_from_store(st, object())
    reader.assert_called_once()
    assert st.dataframe.call_args.args[0][0]["tarjeta"] == legacy["id"]
    writer.assert_not_called()
    projector.assert_not_called()
    st.button.assert_not_called()
    assert snapshot == before
    for role in ["admin", "cliente", "equipo"]:
        other = MagicMock()
        other.session_state = {"role": role}
        ui.render_upcoming_from_store(other, object())
        other.dataframe.assert_not_called()
        other.expander.assert_not_called()
    reader.assert_called_once()



def test_iva_target_missing_or_origin_missing_calendar_still_fails_closed():
    old = card("IVA")
    catalog = load_calendar()
    missing_target = [r for r in catalog if not (r["impuesto"] == "IVA" and r["periodo"] == "2026-12")]
    rows, blocked = project([old], calendar=missing_target)
    assert not blocked and rows[0]["estado"] == "fecha_oficial_pendiente"
    assert rows[0]["fecha_limite"] == rows[0]["fuente"] == ""
    missing_origin = [r for r in catalog if not (r["impuesto"] == "IVA" and r["periodo"] == "2026-11")]
    rows, blocked = project([old], calendar=missing_origin)
    assert not rows and old["id"] in blocked



@pytest.mark.parametrize("unsafe_id", [
    "TAR-PRIVATE-NAME-201234567891", "DEMO-201234567891",
    "TAR-201234567891", "TAR-20269999999999999999",
    "TAR-20260101129999999999",
])
def test_diagnostic_production_does_not_echo_arbitrary_prefixed_id(unsafe_id):
    from am_hub_fiscal_upcoming import diagnose_upcoming_inventory
    legacy = card(id=unsafe_id, id_externo="", categoria="IVA")
    rows = diagnose_upcoming_inventory(OWNER, [legacy], inventory_complete=True)
    assert rows[0]["tarjeta"] == "ID no verificable" and unsafe_id not in str(rows)


@pytest.mark.parametrize("generated_id", [
    "TAR-a123456789ab4cde8f123456789abcde",
    "TAR-ONB-a123456789abcde012345678",
    "TAR-20261224102345123456",
])
def test_diagnostic_only_generated_unique_identifiers_can_be_shown(generated_id):
    from am_hub_fiscal_upcoming import diagnose_upcoming_inventory
    legacy = card(id=generated_id, id_externo="", categoria="IVA")
    rows = diagnose_upcoming_inventory(OWNER, [legacy], inventory_complete=True)
    assert rows[0]["tarjeta"] == generated_id
    duplicate = dict(legacy, cliente="DEMO-OTHER")
    rows = diagnose_upcoming_inventory(OWNER, [legacy, duplicate], inventory_complete=True)
    assert rows[0]["tarjeta"] == "ID no verificable" and generated_id not in str(rows)
