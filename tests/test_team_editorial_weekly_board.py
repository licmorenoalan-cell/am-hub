import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from am_hub_editorial_workspace_requests import board_piece_html
from test_editorial_weekly_ui import APP, shown


@pytest.mark.parametrize("role,digital,expected", [
    ("equipo", True, True), ("equipo", False, False), ("contador", True, False),
    ("cliente", True, False), ("admin", True, False),
])
def test_application_host_only_enables_team_presentation(role, digital, expected):
    tree = ast.parse((Path(__file__).parents[1] / "app.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "render_editorial_module")
    calls = []
    ns = dict(st=SimpleNamespace(session_state={"role": role, "username": "fixture"}),
              editorial_repo=lambda cliente: SimpleNamespace(access=SimpleNamespace(role="cliente" if role == "cliente" else "staff")),
              read_csv_cliente=lambda *_: SimpleNamespace(empty=True), CLIENTES_PATH=None,
              servicios_activos_cliente=lambda _: {"digital": digital},
              calendar_view=lambda *a, **k: calls.append(k))
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "host-function", "exec"), ns)
    ns["render_editorial_module"]("Cuenta visible", marketing=True)
    assert calls[0]["staff_weekly"] is expected
    assert calls[0]["staff_version_labels"] is expected


def test_team_calendar_has_horizontal_days_and_marks_only_current_approved_version():
    st.cache_resource.clear()
    script = APP.replace("    return client", """    p = next(p for p in staff.pieces() if p['title'] == 'Saludo semanal')
    client.transition([(p['id'], p['revision'])], 'Aprobado')
    return staff""").replace("calendar_view(fixture(), client_section='Calendario')",
                              "calendar_view(fixture(), marketing=True, staff_weekly=True, staff_version_labels=True, client_section='Calendario')")
    app = AppTest.from_string(script).run(timeout=15)
    app.selectbox(key="editorial_week_pick_Cuenta Piloto QA_True_False_marketing_2026-12-01").set_value("2026-12-21").run()
    assert not app.exception
    markup = "\n".join(m.value for m in app.markdown)
    assert markup.count('am-board-day" role="heading"') == 7
    assert "v1 · versión autorizada" in markup and "v1 · versión vigente" in markup
    assert shown(app, "Ver detalle")
    st.cache_resource.clear()


def test_customer_markup_never_reveals_extra_version_label():
    piece = dict(title="Fixture", channel="Instagram", format="Story", scheduled="2026-12-22T10:00",
                 state="Aprobado", approved=True, number=3)
    assert board_piece_html(piece)[0] == board_piece_html(piece, show_version=True)[0]
    assert "v3 · versión autorizada" in board_piece_html(piece, staff=True, show_version=True)[0]


def test_shoot_detail_and_write_keep_the_preexisting_staff_boundary_under_pilot():
    script = """
import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access, Editorial, META
from am_hub_editorial_internal_review import Policy
from am_hub_editorial_workspace_requests import shoot_card
@st.cache_resource
def fixture():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    META.create_all(engine)
    staff = Editorial(engine, Access("another-team","staff",("P",)), "P")
    staff.internal_review_policy = Policy("alan","lali",lambda *_: True)
    client = Editorial(engine, Access("client","cliente",("P",)), "P")
    fields = dict(title="Jornada QA", start="2027-01-08T10:00", end="2027-01-08T11:00",
                  mode="Presencial", state="Propuesta", owner="Equipo")
    try:
        client.save_shoot(0, fields)
    except PermissionError:
        pass
    else:
        raise AssertionError("Customer must not edit the shoot")
    staff.save_shoot(0, fields)
    return staff
staff = fixture()
ident, rev, data = staff.shoots()[0]
shoot_card(staff,"fixture",lambda:[],ident,rev,data,opened=True)
"""
    st.cache_resource.clear()
    app = AppTest.from_string(script).run(timeout=15)
    assert not app.exception and shown(app, "Editar jornada")
    st.cache_resource.clear()
