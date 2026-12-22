import ast
from contextlib import nullcontext
from pathlib import Path

import pandas as pd
import pytest

from am_hub_team_portal import assigned_team_portal_tasks, team_portal_due_label


def card(task_id, **changes):
    return dict({
        "id": task_id, "tarea": "Lista de novedades de la próxima semana",
        "cliente": "Cliente Demo", "unidad": "AM Consultora",
        "responsable_am": "lali", "estado": "Pendiente",
        "fecha_limite": "2026-12-23", "prioridad": "Alta",
        "checklist": [{"hecho": False} for _ in range(5)],
    }, **changes)


def select(rows, **kwargs):
    return assigned_team_portal_tasks(rows, **dict(
        role="equipo", client="Cliente Demo", visible_clients=["Cliente Demo", "Otro Cliente"],
        username="lali", name="Laura Demo", **kwargs,
    ))


def test_selection_only_active_cards_assigned_to_current_team_user_and_client():
    rows = [
        card("mine"), card("nickname", responsable_am="  LAURA   Demo "),
        card("similar", responsable_am="lalita"), card("other-worker", responsable_am="nate"),
        card("unassigned", responsable_am="Sin asignar"), card("out-of-scope", cliente="Privado"),
        card("other-assigned-client", cliente="Otro Cliente"), card("other-unit", unidad="BRC Trading"),
        card("legacy-other-unit", unidad="", proyecto="Comunidad"), card("paused", estado="Pausada"),
        card("closed", estado="Finalizada"), card("new-unknown-state", estado="Desconocido"),
    ]
    assert {r["id"] for r in select(rows)} == {"mine", "nickname", "other-assigned-client"}


def test_name_alias_never_matches_other_account_or_ambiguous_name():
    rows = [card("mine"), card("shared-name", responsable_am="Laura Demo")]
    for users in (
        [{"username": "laura demo"}],
        [{"username": "someone", "name": "LAURA demo"}],
    ):
        assert [r["id"] for r in select(rows, users=users)] == ["mine"]


def test_priority_then_due_and_blank_dates_last_within_priority():
    rows = [card("high-no-date", fecha_limite=""), card("med", prioridad="Media", fecha_limite="2026-12-22"),
            card("high-later", fecha_limite="24/12/2026"), card("high-earlier")]
    assert [r["id"] for r in select(rows)] == ["high-earlier", "high-later", "high-no-date", "med"]
    assert team_portal_due_label("2026-12-23T07:00:00") == "23/12/2026"
    assert team_portal_due_label("no disponible") == "Sin vencimiento definido"


def load_panel(namespace, target_name="render_tareas_propias_portal_equipo"):
    tree = ast.parse((Path(__file__).parents[1] / "app.py").read_text())
    target = next(e for e in tree.body if isinstance(e, ast.FunctionDef) and
                  e.name == target_name)
    exec(compile(ast.Module(body=[target], type_ignores=[]), "app.py", "exec"), namespace)
    return namespace[target.name]


class FakeStreamlit:
    def __init__(self, role="equipo", clicked=False):
        self.session_state = {"role": role, "username": "lali", "name": "Laura Demo"}
        self.clicked = clicked
        self.output = []
        self.rerun_called = False

    def container(self, **kwargs):
        return nullcontext()

    def text(self, value):
        self.output.append(value)

    caption = subheader = text

    def button(self, *args, **kwargs):
        return self.clicked

    def rerun(self):
        self.rerun_called = True


@pytest.mark.parametrize("role,active", [("cliente", "Cliente Demo"), ("admin_general", "Cliente Demo"),
                                        ("contador", "Cliente Demo"), ("equipo", "Privado")])
def test_panel_does_not_read_data_or_render_for_other_roles_or_hidden_clients(role, active):
    st = FakeStreamlit(role)
    unexpected = lambda *args: pytest.fail("Task storage read outside the role/client scope")
    fn = load_panel(dict(st=st, clientes_visibles_para_usuario=lambda: ["Cliente Demo"],
                         read_csv_clientes=unexpected, cargar_tareas_propias_sin_cliente=unexpected,
                         TAREAS_PATH="tasks.csv"))
    fn(active)
    assert st.output == []


def test_panel_renders_fixture_and_navigates_with_the_same_client():
    st = FakeStreamlit(clicked=True)
    reads = []
    def fixture(path, columns, clients):
        reads.append(clients)
        return pd.DataFrame([card("mine", cliente="Otro Cliente"), card("not-mine", tarea="Not visible", responsable_am="nate"),
                             card("hidden-client", cliente="Privado", tarea="Not visible either")])
    fn = load_panel(dict(st=st, clientes_visibles_para_usuario=lambda: ["Cliente Demo", "Otro Cliente"],
                         read_csv_clientes=fixture, cargar_tareas_propias_sin_cliente=lambda *_: [],
                         USUARIOS_PATH="users.csv", TAREAS_PATH="tasks.csv",
                         read_csv=lambda *_: pd.DataFrame([dict(username="lali", name="Laura Demo")]),
                         assigned_team_portal_tasks=assigned_team_portal_tasks,
                         parsear_checklist_tarea=lambda value: value,
                         team_portal_due_label=team_portal_due_label,
                         menu_por_servicios_cliente_para_equipo=lambda _: ["Portal cliente", "Tareas"]))
    fn("Cliente Demo")
    assert reads == [["Cliente Demo", "Otro Cliente"]]
    assert "Tus tareas pendientes" in st.output
    assert "Otro Cliente · Pendiente · Vence: 23/12/2026 · Checklist: 0/5" in st.output
    assert "Not visible" not in st.output
    assert "Not visible either" not in st.output
    assert st.session_state["menu_equipo_destino"] == "Tareas"
    assert st.session_state["portal_tareas_cliente_destino"] == "Otro Cliente"
    assert st.rerun_called


def test_clientless_selection_needs_actual_username_and_explicit_am_unit():
    rows = [
        card("mine-internal", cliente="", responsable_am="  LALI  "),
        card("nickname", cliente="", responsable_am="Laura Demo"),
        card("another", cliente="", responsable_am="nate"),
        card("unit", cliente="", unidad="Personal"),
        card("legacy-unit-unknown", cliente="", unidad=""),
        card("closed", cliente="", estado="Finalizada"),
        card("paused", cliente="", estado="Pausada"),
        card("client-visible"),
        card("client-hidden", cliente="Privado"),
    ]
    assert {r["id"] for r in select(rows)} == {"mine-internal", "client-visible"}


def test_panel_routes_clientless_card_without_switching_the_current_client():
    st = FakeStreamlit(clicked=True)
    st.session_state["cliente_equipo_activo"] = "Cliente Demo"
    fn = load_panel(dict(
        st=st, clientes_visibles_para_usuario=lambda: ["Cliente Demo"],
        USUARIOS_PATH="users.csv", TAREAS_PATH="tasks.csv",
        read_csv=lambda *_: pd.DataFrame([dict(username="lali", name="Laura Demo")]),
        read_csv_clientes=lambda *_: pd.DataFrame(),
        cargar_tareas_propias_sin_cliente=lambda cols, user: [
            card("AM-internal", cliente="", tarea="Tarea interna ficticia"),
            card("other-internal", cliente="", tarea="No mostrar", responsable_am="nate"),
        ],
        assigned_team_portal_tasks=assigned_team_portal_tasks,
        parsear_checklist_tarea=lambda items: items, team_portal_due_label=team_portal_due_label,
        menu_por_servicios_cliente_para_equipo=lambda _: ["Portal cliente", "Tareas"],
    ))
    fn("Cliente Demo")
    assert "Tarea interna ficticia" in st.output and "No mostrar" not in st.output
    assert "AM Consultora · Sin cliente · Pendiente · Vence: 23/12/2026 · Checklist: 0/5" in st.output
    assert st.session_state["menu_equipo_destino"] == "Tareas"
    assert st.session_state["portal_tareas_cliente_destino"] == ""
    assert st.session_state["portal_tarea_propia_sin_cliente"] == "AM-internal"
    assert st.session_state["cliente_equipo_activo"] == "Cliente Demo"


@pytest.mark.parametrize("role,ident,expected", [
    ("equipo", "mine", True), ("equipo", "foreign", False), ("cliente", "mine", False),
])
def test_board_destination_never_grants_access_and_filters_own_card(role, ident, expected):
    fn = load_panel({}, "configurar_destino_tarea_propia_sin_cliente")
    state = {"portal_tarea_propia_sin_cliente": ident, "cliente_equipo_activo": "Cliente Demo"}
    rows = pd.DataFrame([card("mine", cliente=""), card("foreign", cliente="", responsable_am="nate")])
    fn(state, role, "Cliente Demo", {"mine"}, rows)
    assert (state.get("tarea_abierta_id") == "mine") == expected
    assert (state.get("filtro_cliente_tareas_multi_equipo") == ["Sin cliente"]) == expected
    assert (state.get("filtro_unidad_tareas_multi_equipo") == ["AM Consultora"]) == expected
    assert (state.get("filtro_responsable_tareas_multi_equipo") == ["lali"]) == expected
    assert state.get("cliente_equipo_activo") == "Cliente Demo"


def test_postgres_query_is_scoped_before_reading_and_defensively_filters_result():
    from sqlalchemy import text
    from am_hub_team_portal import owns_team_internal_task

    def query(statement, _conn, params):
        assert "COALESCE(TRIM(\"cliente\"), '') = ''" in str(statement)
        assert 'LOWER(TRIM("unidad"))' in str(statement)
        assert 'LOWER(TRIM("responsable_am")) = LOWER(TRIM(:username))' in str(statement)
        assert params == {"username": "lali"}
        return pd.DataFrame([card("mine", cliente=""), card("other", cliente="", responsable_am="nate")])

    env = dict(usar_postgres=lambda: True, sql_text=text, _sql_cols=lambda cols: ", ".join(cols),
               get_postgres_engine=lambda: type("Engine", (), {"connect": lambda self: nullcontext(None)})(),
               pd=type("Pd", (), {"read_sql": staticmethod(query)}),
               owns_team_internal_task=owns_team_internal_task)
    fn = load_panel(env, "cargar_tareas_propias_sin_cliente")
    assert [row["id"] for row in fn(["id"], "lali")] == ["mine"]
