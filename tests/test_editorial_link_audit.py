from types import SimpleNamespace
import os, uuid
import pytest
from sqlalchemy import create_engine,event,text
from am_hub_editorial import Editorial,Access,META,TZ,planned_piece
from am_hub_editorial_internal_review import Policy
from am_hub_editorial_link_audit import audit,describe
from am_hub_editorial_task_link import PREFIX,linked_task_id
from datetime import datetime

A="a"*32
B="b"*32


def row(ident,target,client="Fixture"):
    return dict(id=ident,cliente=client,tarea="Task "+ident,responsable_am="editor",
                estado="Finalizada",fecha_limite="2027-01-12",id_externo=PREFIX+target)


def doc(backlink=None,flag=True,title="Fixture Web"):
    return (4,dict(linked_creative_task=flag,linked_creative_task_id=backlink,
                   briefing="NEVER EXPORT BRIEFING",history=[{"note":"NEVER EXPORT HISTORY"}],
                   versions=[dict(title=title,channel="Web",format="Novedad",scheduled="2027-01-11T09:00",
                                  number=5,state="Enviado",copy="NEVER EXPORT COPY",asset=5,approved=True)]))


def test_exact_pair_reciprocal_occupied_and_no_title_matching():
    tasks=[row("T1",B),row("T2",A)]
    result=describe("Fixture",["T1","T2"],[A,B],tasks,{A:doc("T2",title="Tema A"),B:doc("T1",title="Tema B")})
    tr,pr=result
    assert [r["Pieza vinculada ID"] for r in tr]==[B,A]
    assert all(r["Estado vínculo"]=="Recíproco" for r in tr)
    assert all(r["Estado vínculo"]=="Recíproco ocupado" for r in pr)
    assert "NEVER EXPORT" not in str(result)


def test_target_occupied_or_duplicate_includes_closed_and_not_other_tenant():
    tasks=[row("T1",A),row("T2",B),row("T3",B),row("Other",B,"Private")]
    tr,pr=describe("Fixture",["T1"],[A,B],tasks,{A:doc("T1"),B:doc("T2")})
    assert pr[0]["Estado vínculo"]=="Recíproco ocupado"
    assert pr[1]["Estado vínculo"]=="Duplicado" and pr[1]["Cantidad de tareas que apuntan"]==2
    assert "Other" not in str(pr)
    _,pr=describe("Fixture",["T1"],[A,B],tasks[:2],{A:doc("T1"),B:doc("Missing")})
    assert pr[1]["Estado vínculo"]=="Ocupado o inconsistente"
    _,pr=describe("Fixture",["T1"],[A,B],tasks[:1],{A:doc("T1"),B:doc(None,False)})
    assert pr[1]["Estado vínculo"]=="Sin vínculo"


def test_legacy_reference_and_missing_or_outside_selected():
    t=linked_task_id("Fixture",A)
    tr,pr=describe("Fixture",[t,"missing"],[A],[row(t,A)],{A:doc(None,True)})
    assert pr[0]["Estado vínculo"]=="Recíproco ocupado"
    assert tr[1]["Estado vínculo"]=="Tarea ausente o duplicada"
    tr,_=describe("Fixture",["T1"],[A],[row("T1",B)],{A:doc(None,False)})
    assert tr[0]["Estado vínculo"]=="Fuera del par seleccionado"


def test_ui_and_reader_role_fail_before_access():
    from am_hub_editorial_link_audit_ui import render
    state=SimpleNamespace(session_state={"role":"cliente","username":"fixture","auth":True,"logged_in":True})
    render(state,object(),[])
    with pytest.raises(PermissionError):
        audit(object(),["T1"],[A],role="equipo",username="fixture")


def test_live_pg_reader_is_readonly_and_exact(monkeypatch):
    port=os.getenv("AMHUB_TEST_FISCAL_POSTGRES_PORT")
    if not port: pytest.skip("Requiere PostgreSQL efímero.")
    assert port.isdecimal()
    engine=create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fiscal_fixture",hide_parameters=True)
    schema="editorial_link_audit_"+uuid.uuid4().hex
    with engine.begin() as conn: conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    @event.listens_for(engine,"begin")
    def set_schema(conn): conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
    try:
        META.create_all(engine)
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE tareas (id TEXT PRIMARY KEY, cliente TEXT, tarea TEXT, responsable_am TEXT, estado TEXT, fecha_limite TEXT, id_externo TEXT)")
            for r in [row("T1",A),row("T2",B),row("T3",B),row("Other",B,"Private")]:
                conn.execute(text("INSERT INTO tareas (id,cliente,tarea,responsable_am,estado,fecha_limite,id_externo) VALUES (:id,:cliente,:tarea,:responsable_am,:estado,:fecha_limite,:id_externo)"),r)
        repo=Editorial(engine,Access("reviewer","staff",("Fixture",)),"Fixture")
        repo.internal_review_policy=Policy("reviewer","editor",lambda _:True)
        with engine.begin() as conn:
            repo._save(conn,"piece",A,0,doc("T1")[1])
            repo._save(conn,"piece",B,0,doc("T2")[1])
        with engine.connect() as conn:
            before=conn.execute(text("SELECT * FROM tareas ORDER BY id")).all()
            before_docs=conn.execute(text("SELECT * FROM amhub_editorial_documents ORDER BY id")).all()
        tr,pr=audit(repo,["T1","T2"],[A,B],role="admin_general",username="reviewer")
        assert pr[0]["Estado vínculo"]=="Recíproco ocupado" and pr[1]["Estado vínculo"]=="Duplicado"
        with engine.connect() as conn:
            assert conn.execute(text("SELECT * FROM tareas ORDER BY id")).all()==before
            assert conn.execute(text("SELECT * FROM amhub_editorial_documents ORDER BY id")).all()==before_docs
        with pytest.raises(PermissionError):
            audit(repo,["T1"],[A],role="admin_general",username="other")
    finally:
        with engine.begin() as conn: conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        engine.dispose()
