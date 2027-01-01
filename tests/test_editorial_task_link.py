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
    warnings = []
    ui = SimpleNamespace(button=lambda *args, **kwargs: True, session_state={}, rerun=lambda: None,
                         warning=warnings.append, caption=lambda *_: None)
    ns = dict(st=ui, os=SimpleNamespace(getenv=lambda *_: "A"), editorial_repo=lambda _: lali)
    exec(compile(ast.Module(body=[target], type_ignores=[]), "host-function", "exec"), ns)
    show = ns[target.name]
    show(task, "cliente", "lali")
    show(task, "equipo", "otro")
    show(dict(task, cliente="B"), "equipo", "lali")
    show(dict(task, id="forged"), "equipo", "lali")
    assert not ui.session_state
    show(task, "equipo", "lali")
    assert ui.session_state == {"tarea_creativa_destino": ("A", ident, task["id"]), "menu_equipo_destino": "Marketing digital"}
    assert len(warnings) == 1  # forged reciprocal ID explicitly refused


def test_creative_task_form_reuses_the_calendar_draft():
    from streamlit import cache_resource
    from streamlit.testing.v1 import AppTest
    cache_resource.clear()
    code = (Path(__file__).parents[1] / "app.py").read_text()
    tree = ast.parse(code)
    target = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "render_crear_tarea_creativa")
    source = """
import os
import pandas as pd
from datetime import date, datetime
import streamlit as st
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access, Editorial, META, TZ, planned_piece
from am_hub_editorial_internal_review import Policy
os = type("TestEnv", (), {"getenv": lambda self, *_: "A"})()
usar_postgres = lambda: True
clientes_visibles_para_usuario = lambda: ["A"]
_limpiar_cache_postgres = lambda: None

@st.cache_resource
def setup():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    META.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE tareas (" + ", ".join(
            f'{col} TEXT {"PRIMARY KEY" if col=="id" else ""}' for col in TASK_COLS
        ) + ")"))
        conn.execute(text("INSERT INTO tareas (id, cliente, tarea, responsable_am, estado) "
                          "VALUES ('existing', 'A', 'Novedad web', 'lali', 'Pendiente')"))
    repo = Editorial(engine, Access("alan", "staff", ("A",)), "A")
    repo.internal_review_policy = Policy("alan", "lali", lambda _: True)
    repo.can_assign_creative_editor = lambda a: a == "lali"
    repo.save_piece(planned_piece("Pieza única", datetime(2027,1,6,9,tzinfo=TZ),"Instagram","Feed","Copy"))
    return repo

def editorial_repo(_):
    return setup()

if st.button("Sembrar borrador web"):
    setup().save_piece(planned_piece("Web privada", datetime(2027,1,6,9,tzinfo=TZ),"Web","Novedad","Copy"))

def cargar_tareas_internas(_):
    with setup().engine.connect() as conn:
        return pd.read_sql(text("SELECT * FROM tareas"), conn).fillna("")

"""
    script = (
        f"TASK_COLS = {TASK_COLUMNS!r}\n" + source + ast.get_source_segment(code, target)
        + '\nrender_crear_tarea_creativa()\nst.write("Cantidad de piezas: " + str(len(setup().pieces())))\n'
    )
    app = AppTest.from_string(script).run(timeout=15)
    app.toggle[0].set_value(True).run()
    assert not app.exception
    assert "Pieza única" in app.selectbox[0].options[0]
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
    next(b for b in app.button if b.label == "Sembrar borrador web").click().run()
    app.radio[0].set_value("Asociar tarea y borrador ya existentes").run()
    index = next(i for i, label in enumerate(app.selectbox[0].options) if "Web privada" in label)
    app.selectbox[0].select_index(index).run()
    app.selectbox[1].select_index(0).run()
    app.text_area[0].set_value("Briefing para tarea existente")
    next(b for b in app.button if b.label == "Vincular sin crear tarjetas").click().run()
    assert not app.exception
    assert any("existentes vinculados" in s.value for s in app.success)
    assert any("Cantidad de piezas: 3" == m.value for m in app.markdown)
    cache_resource.clear()


def test_adopt_existing_web_task_review_pdf_and_keep_version_and_tenant(accounts):
    from io import BytesIO
    from pypdf import PdfWriter
    from am_hub_editorial_internal_review import request, decide
    from am_hub_editorial_review_documents import PDF, add_review_pdf, review_pdf
    from am_hub_editorial_task_link import link_existing_task

    alan, lali, jaz, other = accounts
    ident = alan.save_piece(planned_piece("Novedad web", datetime(2027, 1, 6, 9, tzinfo=TZ),
                                          "Web", "Novedad", "Copy visible"))
    with alan.engine.begin() as conn:
        conn.execute(text("INSERT INTO tareas (id, cliente, responsable_am, estado, fecha_limite, tarea) VALUES "
                          "('existing', 'A', 'lali', 'Pendiente', '2027-01-04', 'A · Novedad web · Tema'), "
                          "('other', 'B', 'lali', 'Pendiente', '', 'Novedad web'), "
                          "('paused', 'A', 'lali', 'Pausada', '', 'Novedad web')"))
    for task_id in ("other", "paused"):
        with pytest.raises(Conflict):
            link_existing_task(alan, task_id, ident, 1, briefing="Privado")
    with pytest.raises(PermissionError):
        link_existing_task(lali, "existing", ident, 1, briefing="Privado")
    link_existing_task(alan, "existing", ident, 1, briefing="Privado")
    with pytest.raises(Conflict):
        assign(alan, ident, 2)
    assert len(tasks(alan)) == 3 and tasks(alan)[0]["fecha_limite"] == "2027-01-04"
    assert lali.pieces()[0]["number"] == 1 and not jaz.pieces()
    with pytest.raises(ValueError, match="PDF"):
        request(lali, ident, 2)
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buf = BytesIO()
    writer.write(buf)
    upload = ("pieza.pdf", PDF, buf.getvalue())
    rid = add_review_pdf(lali, ident, 2, upload)
    request(lali, ident, 3)
    assert review_pdf(jaz, ident, 1, rid) is None
    with pytest.raises(ValueError):
        add_review_pdf(lali, ident, 4, upload)
    decide(alan, ident, 4, approve=True)
    with pytest.raises(PermissionError):
        lali.transition([(ident, 5)], "Enviado")
    assert not jaz.pieces()
    alan.transition([(ident, 5)], "Enviado")
    assert jaz.pieces()[0]["copy"] == "Copy visible"
    assert "linked_creative_task_id" not in jaz.pieces()[0]
    assert review_pdf(jaz, ident, 1, rid).payload == upload[2]
    assert review_pdf(other, ident, 1, rid) is None
    with alan.engine.begin() as conn:
        conn.execute(text("UPDATE tareas SET estado = 'Finalizada' WHERE id = 'existing'"))
    jaz.transition([(ident, 6)], "Cambios solicitados", "Revisar copy")
    assert tasks(alan)[0]["estado"] == "Pendiente"


def test_web_link_only_can_be_reviewed_but_not_published(accounts):
    from am_hub_editorial_internal_review import request, decide, set_brief

    alan, lali, jaz, _ = accounts
    future = datetime(2099, 1, 6, 9, tzinfo=TZ)
    ident = alan.save_piece(planned_piece("Web", future, "Web", "Novedad", "Copy", "https://example.com/web"))
    social = alan.save_piece(planned_piece("Social", future, "Instagram", "Story", "Copy", "https://example.com/social"))
    set_brief(alan, social, 1, "Briefing social")
    with pytest.raises(ValueError, match="PNG"):
        request(lali, social, 2)
    set_brief(alan, ident, 1, "Briefing web")
    request(lali, ident, 2)
    decide(alan, ident, 3, approve=True)
    alan.transition([(ident, 4)], "Enviado")
    jaz.transition([(ident, 5)], "Aprobado")
    assert jaz.pieces()[0]["url"] == "https://example.com/web"
    with pytest.raises(PermissionError):
        alan.transition([(ident, 6)], "Programado")


@pytest.mark.parametrize("channel, kind", [
    ("Instagram", "Story"), ("Instagram", "Carrusel"), ("LinkedIn", "Feed"), ("Mailing", "Circular"),
])
def test_existing_creative_task_links_across_channels_and_keeps_review_gate(accounts, channel, kind):
    from am_hub_editorial_internal_review import request, decide
    from am_hub_editorial_task_link import link_existing_task

    alan, lali, jaz, _ = accounts
    scheduled = datetime(2099, 1, 6, 9, tzinfo=TZ)
    fields = planned_piece("Pieza privada", scheduled, channel, kind, "Copy", "https://example.com/material")
    ident = alan.save_piece(fields)
    with alan.engine.begin() as conn:
        conn.execute(text("INSERT INTO tareas (id, cliente, responsable_am, estado, categoria, tarea) VALUES "
                          "('creative', 'A', 'lali', 'Pendiente', 'Creación de contenido', 'Preparar pieza'), "
                          "('admin', 'A', 'lali', 'Pendiente', 'Administración', 'Novedad web'), "
                          "('web', 'A', 'lali', 'Pendiente', 'Marketing', 'A · Novedad web · Tema')"))
    for task_id in ("admin", "web"):
        with pytest.raises(Conflict):
            link_existing_task(alan, task_id, ident, 1, briefing="Interno")
    link_existing_task(alan, "creative", ident, 1, briefing="Interno")
    with pytest.raises(Conflict):
        link_existing_task(alan, "creative", ident, 2, briefing="Interno")
    assert len(tasks(alan)) == 3 and len(alan.pieces()) == 1
    with pytest.raises(ValueError, match="PNG"):
        request(lali, ident, 2)
    lali.save_piece(fields, ident, 2, media=("arte.png", "image/png", b"\x89PNG\r\n\x1a\nfixture"))
    request(lali, ident, 3)
    decide(alan, ident, 4, approve=True)
    assert not jaz.pieces()
    alan.transition([(ident, 5)], "Enviado")
    jaz.transition([(ident, 6)], "Aprobado")
    assert alan.pieces()[0]["state"] == "Aprobado" and alan.pieces()[0]["number"] == 2
    assert alan.pieces()[0]["scheduled"] == scheduled.isoformat(timespec="minutes")
    alan.transition([(ident, 7)], "Programado")
    assert alan.pieces()[0]["state"] == "Programado"


def test_create_once_and_reopen_same_task_for_version_two(accounts):
    from am_hub_editorial_internal_review import decide, request
    from am_hub_editorial_task_link import create_draft_and_task
    alan, lali, jaz, other = accounts
    scheduled = datetime(2027, 1, 6, 9, tzinfo=TZ)
    payload = dict(title="Creative test", scheduled=scheduled, channel="Instagram", format="Feed",
                   briefing="Briefing privado", due=date(2027, 1, 5), priority="Alta")
    with pytest.raises(PermissionError):
        create_draft_and_task(other, **payload)
    task_id = create_draft_and_task(alan, **payload)
    assert create_draft_and_task(alan, **payload) == task_id
    assert len(tasks(alan)) == len(alan.pieces()) == 1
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


def _host_function(name, namespace):
    tree = ast.parse((Path(__file__).parents[1] / "app.py").read_text())
    target = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[target], type_ignores=[]), "host-function", "exec"), namespace)
    return namespace[name]


def test_destination_clears_stale_panel_and_never_falls_back(accounts):
    import pandas as pd
    alan, lali, _, other = accounts
    first, wanted = new_draft(alan), new_draft(alan)
    task_id = assign(alan, wanted, 1)
    state = {"role":"equipo", "username":"lali",
             "editorial_panel_A_True_False_marketing":("piece",first)}
    warnings, opened = [], []
    ui=SimpleNamespace(session_state=state, warning=warnings.append, info=warnings.append)
    ns=dict(st=ui, pd=pd, editorial_repo=lambda _: lali,
            read_csv_cliente=lambda *a:pd.DataFrame(), CLIENTES_PATH="fixture",
            servicios_activos_cliente=lambda _:{"digital":True},
            calendar_view=lambda repo,**kwargs:opened.append((state.get("editorial_panel_A_True_False_marketing"),kwargs["reports"])),
            EditorialUnavailable=ValueError)
    render=_host_function("render_editorial_module",ns)
    # Prior panel is different. Exact actor/task/tenant/id is selected, not prior
    # detail, even when stale route says reports.
    state["tarea_creativa_destino"]=("A",wanted,task_id)
    render("A","reports",marketing=True)
    assert opened==[(("piece",wanted),False)]
    # Persisted link changed after button press. Never show the previous detail.
    with alan.engine.begin() as conn:
        conn.execute(text("UPDATE tareas SET id_externo=:ref WHERE id=:id"),
                     dict(ref="editorial:piece:v1:"+first,id=task_id))
    state["editorial_panel_A_True_False_marketing"]=("piece",first)
    state["tarea_creativa_destino"]=("A",wanted,task_id)
    render("A",marketing=True)
    assert len(opened)==1 and warnings and "editorial_panel_A_True_False_marketing" not in state
    assert "tarea_creativa_destino" not in state
    # Forged client, task ID, or legacy two-element redirect also fail closed.
    for invalid in (("B",wanted,task_id),("A",wanted,"other-task"),("A",wanted)):
        state["editorial_panel_A_True_False_marketing"]=("piece",first)
        state["tarea_creativa_destino"]=invalid
        render("A",marketing=True)
        assert "editorial_panel_A_True_False_marketing" not in state
        assert len(opened)==1


def test_destination_web_format_drift_is_held_not_relinked(accounts):
    from am_hub_editorial_task_link import navigation_piece, read_navigation_task
    alan,lali,_,_=accounts
    ident=new_draft(alan)
    task_id=assign(alan,ident,1)
    with alan.engine.begin() as conn:
        conn.execute(text("UPDATE tareas SET tarea='Fixture · Novedad web · Tema' WHERE id=:id"),{"id":task_id})
    before=dict(read_navigation_task(lali,task_id)); history=alan.pieces()[0]
    piece,reason=navigation_piece(lali,before,"equipo","lali")
    assert piece is None and "otro formato" in reason
    assert read_navigation_task(lali,task_id)==before and alan.pieces()[0]==history


def test_marketing_task_redirect_supersedes_stale_report_and_never_falls_back():
    warnings, opened=[],[]
    dest=("A","0"*32,"fixture-task")
    state={"tarea_creativa_destino":dest,"marketing_open_reports":True}
    ui=SimpleNamespace(session_state=state,warning=warnings.append)
    ns=dict(st=ui,clientes_visibles_para_usuario=lambda:["A"],
            editorial_para_cliente=lambda _:True,
            render_editorial_module=lambda client,mode,**kw:opened.append((client,mode,kw)))
    render=_host_function("render_marketing_digital",ns)
    render("A")
    assert opened==[("A","calendar",{"marketing":True})] and "marketing_open_reports" not in state
    ns["editorial_para_cliente"]=lambda _:False
    render("A")
    assert len(opened)==1 and warnings and "tarea_creativa_destino" not in state


def test_title_difference_never_redirects_to_another_piece(accounts):
    from am_hub_editorial_task_link import navigation_piece, read_navigation_task
    alan,lali,_,_=accounts
    wrong=alan.save_piece(planned_piece("Tema A",datetime(2027,1,6,9,tzinfo=TZ),"Web","Novedad","Copy A"))
    expected=alan.save_piece(planned_piece("Tema B",datetime(2027,1,7,9,tzinfo=TZ),"Web","Novedad","Copy B"))
    task_id=assign(alan,wrong,1)
    with alan.engine.begin() as conn:
        conn.execute(text("UPDATE tareas SET tarea='Fixture · Novedad web · Tema B' WHERE id=:id"),{"id":task_id})
    before=read_navigation_task(lali,task_id)
    pieces_before=alan.pieces()
    piece,reason=navigation_piece(lali,before,"equipo","lali")
    assert piece["id"]==wrong and piece["id"]!=expected and piece["title"]=="Tema A" and not reason
    assert read_navigation_task(lali,task_id)==before and alan.pieces()==pieces_before
