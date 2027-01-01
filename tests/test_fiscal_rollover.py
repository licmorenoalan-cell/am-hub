from copy import deepcopy
from datetime import date
from concurrent.futures import ThreadPoolExecutor
import os
import uuid

import pytest
from sqlalchemy import create_engine, event, text

from am_hub_fiscal_rollover import propose, apply_one, read_preview, FLAG
from am_hub_onboarding_store import TASK_FIELDS
from am_hub_tax_calendar import encode_metadata, load_calendar, metadata
from test_fiscal_progress import cuit

TODAY=date(2027,1,1)


def fixture():
    return {"clients":[{"cliente":"Prueba A","estado":"Activo"}],
            "profiles":[{"id":"P1","cliente":"Prueba A","cuit":cuit("3012345678"),
                         "condicion_iva":"Responsable inscripto","iibb_regimen":"","iibb_jurisdiccion":""}],
            "tasks":[{"id":"T1","cliente":"Prueba A","estado":"Pendiente",
                      "serie_id":"S1","ocurrencia":"1","frecuencia":"Mensual",
                      "intervalo":"1","recurrente":"Sí","tarea":"IVA mensual",
                      "categoria":"IVA","fecha_limite":"2026-12-18",
                      "checklist":'[{"texto":"Revisar","hecho":true}]',
                      "id_externo":encode_metadata(dict(impuesto="IVA",obligacion="MENSUAL",
                                                        jurisdiccion="NACIONAL",periodo="2026-11"))}]}


def preview(s, **kw):
    return propose(s,role="admin_general",allowed={"Prueba A"},today=TODAY,**kw)


def test_independent_rollover_preserves_prior_and_due():
    s=fixture(); before=deepcopy(s)
    p,=preview(s)
    assert p.status=="Lista" and p.target=="2026-12"
    digit=int(s["profiles"][0]["cuit"][-1])
    exact=[r for r in load_calendar() if r["impuesto"]=="IVA" and r["periodo"]==p.target and digit in r["terminaciones"]]
    assert len(exact)==1 and p.due==exact[0]["vencimiento"]
    assert p.new["estado"]=="Pendiente" and p.new["ocurrencia"]=="2" and p.new["serie_id"]=="S1"
    assert '"hecho": false' in p.new["checklist"] and p.new["avance"]=="0"
    assert metadata(p.new)["periodo"]=="2026-12"
    assert s==before
    s["tasks"].append(dict(p.new,id="T2"))
    assert preview(s)[0].status=="Existente"
    s["tasks"][1]["estado"]="Finalizada"
    assert preview(s)[0].status=="Existente"


@pytest.mark.parametrize("change",[
    lambda s:s["tasks"].append(dict(s["tasks"][0],id="T2")),
    lambda s:s["tasks"].append(dict(s["tasks"][0],id="T2",serie_id="S2")),
    lambda s:s["tasks"].append(dict(s["tasks"][0],id="T2",cliente="Otro")),
    lambda s:s["tasks"].append(dict(s["tasks"][0],id="T2",cliente="prueba a")),
    lambda s:s["tasks"].append(dict(s["tasks"][0],id="T2",id_externo="")),
    lambda s:s["tasks"][0].update(serie_id=""),
    lambda s:s["tasks"][0].update(intervalo="2"),
    lambda s:s["tasks"][0].update(estado="Pausada"),
    lambda s:s["profiles"].append(dict(s["profiles"][0],id="P2",cliente="Otro")),
    lambda s:s["profiles"][0].update(cuit="00000000000"),
    lambda s:s["profiles"][0].update(condicion_iva="Monotributo"),
    lambda s:s["profiles"][0].update(condicion_iva=""),
    lambda s:s["clients"][0].update(estado="Inactivo"),
])
def test_holds(change):
    s=fixture(); change(s)
    assert preview(s) and all(p.status=="Bloqueada" and p.new is None for p in preview(s))


def test_roles_period_missing_date_duplicate_date():
    s=fixture()
    with pytest.raises(PermissionError):
        propose(s,role="equipo",allowed={"Prueba A"},today=TODAY)
    assert not propose(s,role="admin_general",allowed=set(),today=TODAY)
    assert not propose(s,role="admin_general",allowed={"Prueba A"},today=date(2026,12,31))
    assert not propose(s,role="admin_general",allowed={"Prueba A"},today=date(2027,2,1))
    calendar=load_calendar()
    assert preview(s,calendar=[r for r in calendar if r["periodo"]!="2026-12"])[0].status=="Bloqueada"
    assert preview(s,calendar=calendar+calendar)[0].status=="Bloqueada"


def test_revision_changes_when_profile_or_card_changes():
    s=fixture(); token=preview(s)[0].revision
    s["profiles"][0]["iibb_jurisdiccion"]="CABA"
    assert token!=preview(s)[0].revision
    token=preview(s)[0].revision
    s["tasks"][0]["responsable_am"]="Otro"
    assert token!=preview(s)[0].revision


@pytest.fixture
def pg(monkeypatch):
    port=os.getenv("AMHUB_TEST_FISCAL_POSTGRES_PORT")
    if not port: pytest.skip("Requiere PostgreSQL efímero.")
    assert port.isdecimal()
    engine=create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fiscal_fixture",hide_parameters=True)
    schema="rollover_fixture_"+uuid.uuid4().hex
    with engine.begin() as conn:
        conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    @event.listens_for(engine,"begin")
    def set_schema(conn): conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
    try:
        s=fixture()
        with engine.begin() as conn:
            for name,fields,rows in (("clientes",s["clients"][0],s["clients"]),
                                      ("fiscal_clientes",s["profiles"][0],s["profiles"]),
                                      ("tareas",TASK_FIELDS,s["tasks"])):
                conn.exec_driver_sql(f'CREATE TABLE "{name}" ('+",".join(f'"{f}" '+("INTEGER" if f in {"ocurrencia","intervalo","avance"} else "TEXT") for f in fields)+")")
                for row in rows:
                    conn.execute(text(f'INSERT INTO "{name}" ('+",".join(f'"{f}"' for f in row)+
                                      ") VALUES ("+",".join(":"+f for f in row)+")"),row)
        monkeypatch.setattr("am_hub_fiscal_rollover._today",lambda:TODAY)
        monkeypatch.setenv(FLAG,"1")
        yield engine
    finally:
        with engine.begin() as conn: conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        engine.dispose()


def test_pg_concurrent_idempotent_and_prior_unchanged(pg):
    p,=read_preview(pg,role="admin_general")
    assert p.status=="Lista"
    args=dict(role="admin_general",actor="Fixture",approved=True,card=p.card,revision=p.revision,active_admin=lambda a:a=="Fixture")
    with pg.connect() as conn:
        before=conn.execute(text("SELECT * FROM tareas WHERE id='T1'")).mappings().one()
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _:apply_one(pg,**args),range(2)))==[False,True]
    with pg.connect() as conn:
        assert conn.execute(text("SELECT * FROM tareas WHERE id='T1'")).mappings().one()==before
        assert conn.execute(text("SELECT estado FROM tareas WHERE id!='T1'")).scalar_one()=="Pendiente"
        assert conn.execute(text("SELECT count(*) FROM tareas")).scalar_one()==2


def test_pg_stale_not_written_and_disabled(pg, monkeypatch):
    p,=read_preview(pg,role="admin_general")
    args=dict(role="admin_general",actor="Fixture",approved=True,card=p.card,revision=p.revision,active_admin=lambda a:True)
    with pg.begin() as conn:
        conn.execute(text("UPDATE fiscal_clientes SET iibb_jurisdiccion='CABA'"))
    with pytest.raises(ValueError): apply_one(pg,**args)
    p,=read_preview(pg,role="admin_general"); args["revision"]=p.revision
    with pg.begin() as conn: conn.execute(text("UPDATE tareas SET responsable_am='Otro'"))
    with pytest.raises(ValueError): apply_one(pg,**args)
    p,=read_preview(pg,role="admin_general"); args["revision"]=p.revision
    with pytest.raises(PermissionError): apply_one(pg,**dict(args,role="equipo"))
    with pytest.raises(PermissionError): apply_one(pg,**dict(args,approved=False))
    monkeypatch.delenv(FLAG)
    with pytest.raises(PermissionError): apply_one(pg,**args)
    with pg.connect() as conn: assert conn.execute(text("SELECT count(*) FROM tareas")).scalar_one()==1


def test_pg_legacy_completion_after_rollover_no_duplicate(pg):
    from am_hub_tasks import actualizar_estado_tarea_postgres
    from am_hub_tax_calendar import resolve
    s=fixture()
    old=s["tasks"][0]
    due=resolve(old,s["profiles"])["fecha"]
    with pg.begin() as conn:
        conn.execute(text("UPDATE tareas SET fecha_limite=:due"),{"due":due})
    p,=read_preview(pg,role="admin_general")
    args=dict(role="admin_general",actor="Fixture",approved=True,card=p.card,revision=p.revision,active_admin=lambda a:True)
    assert apply_one(pg,**args)
    result=actualizar_estado_tarea_postgres(pg,"T1","Finalizada","Fixture")
    assert result["generada"] is None
    with pg.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM tareas")).scalar_one()==2


def test_pg_legacy_completion_concurrent_with_rollover(pg):
    from am_hub_tasks import actualizar_estado_tarea_postgres
    from am_hub_tax_calendar import resolve
    from threading import Barrier
    s=fixture()
    due=resolve(s["tasks"][0],s["profiles"])["fecha"]
    with pg.begin() as conn:
        conn.execute(text("UPDATE tareas SET fecha_limite=:due"),{"due":due})
    p,=read_preview(pg,role="admin_general")
    args=dict(role="admin_general",actor="Fixture",approved=True,card=p.card,revision=p.revision,active_admin=lambda a:True)
    barrier=Barrier(2)
    def rollover():
        barrier.wait()
        try: return apply_one(pg,**args)
        except ValueError: return False  # Completion won; old no longer open.
    def finish():
        barrier.wait()
        return actualizar_estado_tarea_postgres(pg,"T1","Finalizada","Fixture")
    with ThreadPoolExecutor(2) as pool:
        a=pool.submit(rollover); b=pool.submit(finish)
        a.result(); b.result()
    with pg.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM tareas")).scalar_one()==2
        assert conn.execute(text("SELECT estado FROM tareas WHERE id='T1'")).scalar_one()=="Finalizada"


@pytest.mark.parametrize("route,profile_changes",[
    (("IVA","MENSUAL","NACIONAL"),{}),
    (("IIBB","CM03","COMARB"),{"iibb_regimen":"Convenio Multilateral","iibb_jurisdiccion":"COMARB"}),
    (("IIBB","MENSUAL","CABA"),{"iibb_regimen":"Local","iibb_jurisdiccion":"CABA"}),
    (("IIBB","MENSUAL","BUENOS AIRES"),{"iibb_regimen":"Local","iibb_jurisdiccion":"Buenos Aires"}),
    (("AUTONOMOS","MENSUAL","NACIONAL"),{"cuit":cuit("2012345678")}),
    (("MONOTRIBUTO","MENSUAL","NACIONAL"),{"cuit":cuit("2012345678"),"condicion_iva":"Monotributo"}),
])
def test_supported_monthly_routes_exact_official_due(route,profile_changes):
    s=fixture()
    s["profiles"][0].update(profile_changes)
    s["tasks"][0].update(tarea=route[0],categoria=route[0],id_externo=encode_metadata(
        dict(impuesto=route[0],obligacion=route[1],jurisdiccion=route[2],periodo="2026-11")))
    p,=preview(s)
    assert p.status=="Lista",p.reason
    result=[r for r in load_calendar() if (r["impuesto"],r["obligacion"],r["jurisdiccion"])==route
            and r["periodo"]=="2026-12" and int(s["profiles"][0]["cuit"][-1]) in r["terminaciones"]]
    assert len(result)==1 and p.due==result[0]["vencimiento"]


def test_ui_non_admin_never_reads():
    from types import SimpleNamespace
    from am_hub_fiscal_rollover_ui import render
    render(SimpleNamespace(session_state={"role":"equipo"}),object(),lambda _:pytest.fail("role not gated"))
