from sqlalchemy import create_engine
import pytest

from am_hub_editorial import Access, Conflict, Editorial, META
from am_hub_editorial_account_review import account_policy, set_account_policy


def fixture():
    engine = create_engine("sqlite://")
    META.create_all(engine)
    repo = Editorial(engine, Access("alan", "staff", ("A", "B")), "A")
    repo.calendar_admin_check = lambda: True
    repo.editorial_account_eligible = lambda stage, name: (stage, name) in {
        ("review", "alan"), ("edit", "lali")
    }
    return engine, repo


def test_review_preferences_are_opt_in_scoped_and_never_visible_to_customer():
    engine, repo = fixture()
    assert account_policy(repo) == (0, {})
    set_account_policy(repo, 0, enabled=True, reviewer="alan", editor="lali", confirmed=True)
    rev, data = account_policy(repo)
    assert rev == 1 and data["history"][-1]["actor"] == "alan"
    assert account_policy(Editorial(engine, Access("alan", "staff", ("B",)), "B")) == (0, {})
    assert account_policy(Editorial(engine, Access("client", "cliente", ("A",)), "A")) == (0, {})
    with pytest.raises(Conflict):
        set_account_policy(repo, 0, enabled=False, confirmed=True)
    set_account_policy(repo, 1, enabled=False, confirmed=True)
    assert account_policy(repo)[1]["enabled"] is False


def test_configuration_needs_admin_confirmation_eligible_assigned_editor_and_preserves_legacy():
    _, repo = fixture()
    with pytest.raises(ValueError):
        set_account_policy(repo, 0, enabled=True, reviewer="alan", editor="lali")
    with pytest.raises(PermissionError):
        set_account_policy(repo, 0, enabled=True, reviewer="alan", editor="another", confirmed=True)
    repo.calendar_admin_check = lambda: False
    with pytest.raises(PermissionError):
        set_account_policy(repo, 0, enabled=True, reviewer="alan", editor="lali", confirmed=True)
    repo.calendar_admin_check = lambda: True
    repo.internal_review_policy = object()
    with pytest.raises(PermissionError):
        set_account_policy(repo, 0, enabled=True, reviewer="alan", editor="lali", confirmed=True)
    assert account_policy(repo) == (0, {})


def test_admin_form_has_only_assigned_editors_and_creates_no_tasks_or_pieces():
    import ast
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    src = (Path(__file__).parents[1] / "app.py").read_text()
    fn = next(x for x in ast.parse(src).body if isinstance(x, ast.FunctionDef)
              and x.name == "render_crear_tarea_creativa")
    setup = """
import os
import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access, Editorial, META
from am_hub_editorial_account_review import account_policy
os = type("TestEnv", (), {"getenv": lambda self, *_: "Pilot"})()
st.session_state.update(role="admin_general", username="alan")
usar_postgres = lambda: True
clientes_visibles_para_usuario = lambda: ["A", "NonMarketing"]
editorial_para_cliente = lambda c: c == "A"
load_users = lambda: {"alan": {}, "lali": {}, "other": {}}
@st.cache_resource
def get_repo():
    db = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    META.create_all(db)
    repo = Editorial(db, Access("alan","staff",("A",)), "A")
    repo.calendar_admin_check = lambda: True
    repo.editorial_account_eligible = lambda stage, name: (stage,name) in {("review","alan"),("edit","lali")}
    return repo
editorial_repo = lambda _c: get_repo()
"""
    app = AppTest.from_string(setup + ast.get_source_segment(src, fn) + """
render_crear_tarea_creativa()
st.write("Activa: " + str(account_policy(get_repo())[1].get("enabled", False)))
st.write("Cantidad de piezas: " + str(len(get_repo().pieces())))
""").run(timeout=10)
    app.toggle(key="administrar_revision_interna").set_value(True).run()
    assert not app.exception
    assert app.selectbox[0].options == ["A"]
    assert app.selectbox[2].options == ["lali"]
    app.selectbox[2].set_value("lali")
    app.checkbox[0].set_value(True)
    app.checkbox[1].set_value(True)
    app.button[0].click().run()
    assert not app.exception and app.success
    assert any(el.value == "Activa: True" for el in app.markdown)
    assert any(el.value == "Cantidad de piezas: 0" for el in app.markdown)
