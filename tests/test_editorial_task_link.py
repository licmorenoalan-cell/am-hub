import ast
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from am_hub_editorial import Access, Conflict, Editorial, META, TZ, planned_piece
from am_hub_editorial_internal_review import Policy
from am_hub_editorial_task_link import create_linked_task, linked_task_id, piece_from_reference


TASK_COLUMNS = (
    "id cliente unidad proyecto tarea descripcion responsable_am prioridad estado fecha_limite "
    "checklist avance recurrente frecuencia intervalo serie_id ocurrencia comentarios origen id_externo "
    "categoria fecha_carga creado_por fecha_actualizacion actualizado_por"
).split()


@pytest.fixture
def accounts():
    engine = create_engine("sqlite://")
    META.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE tareas (" + ", ".join(
            f'{column} TEXT {"PRIMARY KEY" if column == "id" else ""}' for column in TASK_COLUMNS
        ) + ")"))
    repos = [
        Editorial(engine, Access(user, role, (client,)), client)
        for user, role, client in [("alan", "staff", "A"), ("lali", "staff", "A"),
                                   ("jaz", "cliente", "A"), ("otro", "staff", "B")]
    ]
    for repo in repos[:3]:
        repo.internal_review_policy = Policy("alan", "lali", lambda stage: True)
        repo.can_assign_creative_editor = lambda user: user == "lali"
    return repos


def new_draft(repo):
    return repo.save_piece(planned_piece("Novedad", datetime(2027, 1, 6, 9, tzinfo=TZ),
                                         "Instagram", "Feed", "Copy original"))


def assign(repo, ident, rev):
    return create_linked_task(repo, ident, rev, briefing="Briefing reservado", due=date(2027, 1, 5), priority="Alta")


def tasks(repo):
    with repo.engine.connect() as conn:
        return conn.execute(text('SELECT * FROM tareas')).mappings().all()


def test_link_reuses_piece_no_new_version_no_duplicate_and_no_client_leak(accounts):
    alan, lali, jaz, _ = accounts
    ident = new_draft(alan)
    task_id = assign(alan, ident, 1)
    rows = tasks(alan)
    assert len(rows) == 1 and rows[0]["id"] == task_id == linked_task_id("A", ident)
    assert rows[0]["responsable_am"] == "lali" and rows[0]["cliente"] == "A"
    assert piece_from_reference(rows[0]["id_externo"]) == ident
    assert "Briefing reservado" not in rows[0]["descripcion"]
    piece = lali.pieces()[0]
    assert len(alan.pieces()) == 1 and piece["number"] == 1 and piece["id"] == ident
    assert piece["briefing"] == "Briefing reservado" and piece["copy"] == "Copy original"
    assert piece["state"] == "Borrador" and not piece["approved"] and not piece["shared"]
    assert jaz.pieces() == []
    with pytest.raises(Conflict, match="ya tiene una tarea"):
        assign(alan, ident, piece["revision"])
    assert len(tasks(alan)) == 1 and len(alan.pieces()) == 1


def test_editor_client_other_tenant_and_revoked_assignment_cannot_link(accounts):
    alan, lali, jaz, other = accounts
    ident = new_draft(alan)
    for repo in (lali, jaz, other):
        with pytest.raises(PermissionError):
            assign(repo, ident, 1)
    alan.can_assign_creative_editor = lambda _: False
    with pytest.raises(PermissionError, match="activa y asignada"):
        assign(alan, ident, 1)
    assert not tasks(alan)


def test_does_not_mutate_approved_piece_or_stale_version(accounts):
    alan, _, jaz, _ = accounts
    ident = new_draft(alan)
    before = alan.pieces()[0]
    with pytest.raises(Conflict, match="borrador cambió"):
        assign(alan, ident, before["revision"] + 1)
    alan.internal_review_policy = None
    alan.transition([(ident, 1)], "Enviado")
    jaz.transition([(ident, 2)], "Aprobado")
    signed = alan.pieces()[0]
    alan.internal_review_policy = Policy("alan", "lali", lambda _: True)
    with pytest.raises(ValueError, match="no compartido"):
        assign(alan, ident, signed["revision"])
    assert alan.pieces()[0] == signed and not tasks(alan)


def test_failure_saving_task_rolls_back_the_briefing(accounts):
    alan, _, _, _ = accounts
    ident = new_draft(alan)
    with alan.engine.begin() as conn:
        conn.exec_driver_sql("CREATE TRIGGER reject BEFORE INSERT ON tareas BEGIN SELECT RAISE(ABORT, 'fixture'); END")
    with pytest.raises(IntegrityError):
        assign(alan, ident, 1)
    assert alan.pieces()[0]["revision"] == 1 and "briefing" not in alan.pieces()[0]
    assert not tasks(alan)


def test_link_navigation_requires_owner_pilot_and_granted_piece(accounts):
    alan, lali, _, _ = accounts
    ident = new_draft(alan)
    assign(alan, ident, 1)
    task = dict(tasks(alan)[0])
    tree = ast.parse((Path(__file__).parents[1] / "app.py").read_text())
    target = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "mostrar_destino_tarea_creativa")
    ui = SimpleNamespace(button=lambda *args, **kwargs: True, session_state={}, rerun=lambda: None,
                         warning=lambda *_: pytest.fail("Valid fixture source was not found"))
    ns = dict(st=ui, os=SimpleNamespace(getenv=lambda *_: "A"), editorial_repo=lambda _: lali)
    exec(compile(ast.Module(body=[target], type_ignores=[]), "host-function", "exec"), ns)
    show = ns[target.name]
    show(task, "cliente", "lali")
    show(task, "equipo", "otro")
    show(dict(task, cliente="B"), "equipo", "lali")
    show(dict(task, id="forged"), "equipo", "lali")
    assert not ui.session_state
    show(task, "equipo", "lali")
    assert ui.session_state == {"tarea_creativa_destino": ("A", ident), "menu_equipo_destino": "Marketing digital"}


def test_creative_task_form_reuses_the_calendar_draft():
    from streamlit import cache_resource
    from streamlit.testing.v1 import AppTest
    cache_resource.clear()
    code = (Path(__file__).parents[1] / "app.py").read_text()
    tree = ast.parse(code)
    target = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "render_crear_tarea_creativa")
    source = """
import os
from datetime import date, datetime
import streamlit as st
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access, Editorial, META, TZ, planned_piece
from am_hub_editorial_internal_review import Policy
os = type("TestEnv", (), {"getenv": lambda self, *_: "A"})()
usar_postgres = lambda: True
clientes_visibles_para_usuario = lambda: ["A"]
editorial_para_cliente = lambda client: client == "A"
_limpiar_cache_postgres = lambda: None

@st.cache_resource
def setup():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    META.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE tareas (" + ", ".join(
            f'{col} TEXT {"PRIMARY KEY" if col=="id" else ""}' for col in TASK_COLS
        ) + ")"))
    repo = Editorial(engine, Access("alan", "staff", ("A",)), "A")
    repo.internal_review_policy = Policy("alan", "lali", lambda _: True)
    repo.can_assign_creative_editor = lambda a: a == "lali"
    repo.save_piece(planned_piece("Pieza única", datetime(2027,1,6,9,tzinfo=TZ),"Instagram","Feed","Copy"))
    return repo

def editorial_repo(_):
    return setup()

"""
    script = (
        f"TASK_COLS = {TASK_COLUMNS!r}\n" + source + ast.get_source_segment(code, target)
        + '\nrender_crear_tarea_creativa()\nst.write("Cantidad de piezas: " + str(len(setup().pieces())))\n'
    )
    app = AppTest.from_string(script).run(timeout=15)
    app.toggle[0].set_value(True).run()
    assert not app.exception
    assert "Pieza única" in app.selectbox[1].options[0]
    app.text_area[0].set_value("Briefing solo para el equipo")
    next(b for b in app.button if b.label == "Crear tarea de creatividad").click().run()
    assert not app.exception
    assert any("No se compartió con el cliente" in s.value for s in app.success)
    assert any("Cantidad de piezas: 1" == m.value for m in app.markdown)
    app.radio[0].set_value("Crear un borrador nuevo").run()
    app.text_input[0].set_value("Nuevo desde Tareas internas")
    app.text_area[0].set_value("Briefing para la nueva pieza")
    next(b for b in app.button if b.label == "Crear tarea y borrador privado").click().run()
    assert not app.exception
    assert any("Cantidad de piezas: 2" == m.value for m in app.markdown)
    cache_resource.clear()


def test_enabled_account_only_protects_explicitly_linked_piece_without_expanding_access(accounts):
    from am_hub_editorial_account_review import set_account_policy
    from am_hub_editorial_internal_review import request, decide, can_edit_piece
    alan, lali, jaz, _ = accounts
    colleague = Editorial(alan.engine, Access("colega", "staff", ("A",)), "A")
    for repo in (alan, lali, jaz):
        del repo.internal_review_policy
        repo.editorial_workflow_actor_check = lambda stage: True
    alan.calendar_admin_check = lambda: True
    alan.editorial_account_eligible = lambda stage, who: (stage, who) in {("review", "alan"), ("edit", "lali")}
    set_account_policy(alan, 0, enabled=True, reviewer="alan", editor="lali", confirmed=True)
    ordinary = new_draft(colleague)
    protected = alan.save_piece(
        planned_piece("Briefing", datetime(2027, 1, 7, 9, tzinfo=TZ), "Instagram", "Feed", "Copy"),
        media=("fixture.png", "image/png", b"\x89PNG\r\n\x1a\nfixture"),
    )
    assign(alan, protected, 1)
    set_account_policy(alan, 1, enabled=False, confirmed=True)
    visible = {p["id"]: p for p in colleague.pieces()}
    assert "_internal_workflow" not in visible[ordinary]
    assert visible[protected]["_internal_workflow"] == {"restricted": True}
    assert "briefing" not in visible[protected]
    assert not can_edit_piece(colleague, visible[protected])
    with pytest.raises(PermissionError):
        colleague.save_piece(dict(visible[protected], title="Sin permiso"), protected, 2)
    with pytest.raises(PermissionError):
        colleague.transition([(ordinary, 1), (protected, 2)], "Enviado")
    assert all(p["state"] == "Borrador" for p in colleague.pieces())
    colleague.transition([(ordinary, 1)], "Enviado")
    with pytest.raises(PermissionError):
        alan.transition([(protected, 2)], "Enviado")
    lali.editorial_workflow_actor_check = lambda stage: False
    with pytest.raises(PermissionError):
        request(lali, protected, 2)
    lali.editorial_workflow_actor_check = lambda stage: True
    request(lali, protected, 2)
    decide(alan, protected, 3, approve=True, note="Nota privada")
    alan.transition([(protected, 4)], "Enviado")
    public = next(p for p in jaz.pieces() if p["id"] == protected)
    assert public["review_open"] and "Nota privada" not in repr(public) and "_internal_workflow" not in public
    jaz.transition([(protected, 5)], "Aprobado")
    assert next(p for p in jaz.pieces() if p["id"] == protected)["approved"]
    spare = new_draft(alan)
    with pytest.raises(PermissionError):
        assign(alan, spare, 1)


@pytest.mark.parametrize("opt_in", [False, True])
def test_create_once_and_reopen_same_task_for_version_two(accounts, opt_in):
    from am_hub_editorial_internal_review import decide, request
    from am_hub_editorial_task_link import create_draft_and_task
    alan, lali, jaz, other = accounts
    if opt_in:
        from am_hub_editorial_account_review import set_account_policy
        for repo in (alan, lali, jaz):
            del repo.internal_review_policy
            repo.editorial_workflow_actor_check = lambda stage: True
        alan.calendar_admin_check = lambda: True
        alan.editorial_account_eligible = lambda stage, who: (stage, who) in {("review", "alan"), ("edit", "lali")}
        set_account_policy(alan, 0, enabled=True, reviewer="alan", editor="lali", confirmed=True)
    scheduled = datetime(2027, 1, 6, 9, tzinfo=TZ)
    payload = dict(title="Creative test", scheduled=scheduled, channel="Instagram", format="Feed",
                   briefing="Briefing privado", due=date(2027, 1, 5), priority="Alta")
    with pytest.raises(PermissionError):
        create_draft_and_task(other, **payload)
    task_id = create_draft_and_task(alan, **payload)
    assert create_draft_and_task(alan, **payload) == task_id
    assert len(tasks(alan)) == len(alan.pieces()) == 1
    if opt_in:
        # Existing workflow snapshot survives configuration changes mid-cycle.
        set_account_policy(alan, 1, enabled=False, confirmed=True)
    assert tasks(alan)[0]["fecha_limite"] == "2027-01-05"
    assert jaz.pieces() == []
    draft = lali.pieces()[0]
    ident = draft["id"]
    asset = ("art.png", "image/png", b"\x89PNG\r\n\x1a\nfixture")
    lali.save_piece(dict(draft, copy="Texto definitivo"), ident, draft["revision"], media=asset)
    request(lali, ident, 2)
    decide(alan, ident, 3, approve=True)
    alan.transition([(ident, 4)], "Enviado")
    with alan.engine.begin() as conn:
        conn.execute(text("UPDATE tareas SET estado='Finalizada' WHERE id=:id"), {"id": task_id})
    jaz.transition([(ident, 5)], "Cambios solicitados", "Ajustar el copy")
    assert tasks(alan)[0]["id"] == task_id and tasks(alan)[0]["estado"] == "Pendiente"
    p = lali.pieces()[0]
    old = p["number"]
    lali.save_piece(dict(p, copy="Texto corregido"), ident, p["revision"], media=asset)
    assert jaz.pieces()[0]["number"] == old
    assert jaz.pieces()[0]["state"] == "Revisión cerrada"
    with pytest.raises(PermissionError):
        alan.transition([(ident, 7)], "Enviado")
    request(lali, ident, 7)
    decide(alan, ident, 8, approve=True)
    alan.transition([(ident, 9)], "Enviado")
    jaz.transition([(ident, 10)], "Aprobado")
    p = alan.pieces()[0]
    alan.save_piece(dict(p, scheduled="2027-01-09T09:00:00-03:00"), ident, p["revision"])
    assert jaz.pieces()[0]["number"] == old + 1 and jaz.pieces()[0]["state"] == "Aprobado"
    assert len(tasks(alan)) == 1


def test_creating_pair_rolls_back_draft_when_task_insertion_fails(accounts):
    from am_hub_editorial_task_link import create_draft_and_task
    alan, lali, jaz, _ = accounts
    with alan.engine.begin() as conn:
        conn.execute(text("CREATE TRIGGER fail_creative BEFORE INSERT ON tareas BEGIN SELECT RAISE(ABORT,'test only'); END"))
    with pytest.raises(IntegrityError):
        create_draft_and_task(alan, title="Rollback", scheduled=datetime(2027, 1, 6, 9, tzinfo=TZ),
                              channel="Instagram", format="Feed", briefing="Private",
                              due=date(2027, 1, 5), priority="Alta")
    assert not alan.pieces() and not lali.pieces() and not jaz.pieces() and not tasks(alan)
