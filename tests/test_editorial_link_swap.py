from copy import deepcopy
import os,uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from sqlalchemy import create_engine,event,text
from am_hub_editorial import Editorial,Access,META
from am_hub_editorial_internal_review import Policy
from am_hub_editorial_task_link import PREFIX
from am_hub_editorial_link_swap import prepare,apply,FLAG,EVENT

A="a"*32; B="b"*32; C="c"*32
TS=("T1","T2"); PS=(A,B)


def body(task,title):
    version=dict(title=title,channel="Web",format="Novedad",scheduled="2027-01-11T09:00",
                 number=5,state="Enviado",copy="Private copy",asset=5,approved=False,shared=True,
                 internal_review={"status":"Aprobado"},review_documents=[{"name":"test","shared":True}])
    return dict(linked_creative_task=True,linked_creative_task_id=task,briefing="Existing briefing",
                versions=[dict(version,number=1,state="Aprobado",approved=True),version],
                history=[dict(version=1,action="Aprobado",note="Old note")])

@pytest.fixture
def pg(monkeypatch):
    port=os.getenv("AMHUB_TEST_FISCAL_POSTGRES_PORT")
    if not port: pytest.skip("Requiere PostgreSQL efímero.")
    assert port.isdecimal()
    engine=create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fiscal_fixture",hide_parameters=True)
    schema="editorial_swap_"+uuid.uuid4().hex
    with engine.begin() as c: c.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    @event.listens_for(engine,"begin")
    def set_schema(c): c.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
    try:
        META.create_all(engine)
        with engine.begin() as c:
            c.exec_driver_sql("""CREATE TABLE tareas (id TEXT PRIMARY KEY, cliente TEXT, tarea TEXT,
                responsable_am TEXT, estado TEXT, fecha_limite TEXT, categoria TEXT, id_externo TEXT,
                fecha_actualizacion TEXT, actualizado_por TEXT, descripcion TEXT, avance INTEGER)""")
            for task,piece in zip(TS,PS):
                c.execute(text("INSERT INTO tareas VALUES (:id,'Fixture',:title,'editor','Finalizada','2027-01-12','Novedad web',:ref,'2027-01-01','old','private notes',100)"),
                          dict(id=task,title="Novedad web · "+task,ref=PREFIX+piece))
        repo=Editorial(engine,Access("reviewer","staff",("Fixture",)),"Fixture")
        repo.internal_review_policy=Policy("reviewer","editor",lambda _:True)
        repo.can_assign_creative_editor=lambda who:who=="editor"
        with engine.begin() as c:
            repo._save(c,"piece",A,0,body("T1","Tema A"))
            repo._save(c,"piece",B,0,body("T2","Tema B"))
        monkeypatch.setenv(FLAG,"1")
        yield repo
    finally:
        with engine.begin() as c: c.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        engine.dispose()


def snapshot(repo):
    with repo.engine.connect() as c:
        return [dict(r) for r in c.execute(text("SELECT * FROM tareas ORDER BY id")).mappings()],{p:repo._read(c,"piece",p) for p in PS}


def preview(repo):
    return prepare(repo,TS,PS,role="admin_general",username="reviewer")


def submit(repo,p,**overrides):
    args=dict(role="admin_general",username="reviewer",expected=p.revision,confirmed=True)
    args.update(overrides)
    return apply(repo,TS,PS,**args)


def test_metadata_only_and_replay(pg):
    before=snapshot(pg); p=preview(pg)
    assert snapshot(pg)==before and len(p.rows)==2
    assert submit(pg,p)
    after=snapshot(pg)
    for old,new in zip(before[0],after[0]):
        assert old["id_externo"]!=new["id_externo"]
        assert {k:v for k,v in old.items() if k not in ("id_externo","fecha_actualizacion","actualizado_por")}=={k:v for k,v in new.items() if k not in ("id_externo","fecha_actualizacion","actualizado_por")}
    for ident in PS:
        oldrev,old=before[1][ident]; rev,new=after[1][ident]
        assert rev==oldrev+1 and new["linked_creative_task_id"]!=old["linked_creative_task_id"]
        assert new["history"][:-1]==old["history"] and new["history"][-1]["action"]==EVENT
        assert {k:v for k,v in new.items() if k not in ("linked_creative_task_id","history")}=={k:v for k,v in old.items() if k not in ("linked_creative_task_id","history")}
    with pytest.raises(ValueError): submit(pg,p)
    assert snapshot(pg)==after
    # New internal event is not visible in client's or unauthorized staff's projection.
    client=Editorial(pg.engine,Access("client","cliente",("Fixture",)),"Fixture")
    other=Editorial(pg.engine,Access("other","staff",("Fixture",)),"Fixture")
    other.internal_review_policy=pg.internal_review_policy
    assert all(EVENT not in str(x["history"]) and "linked_creative_task_id" not in x for x in client.pieces())
    assert all(EVENT not in str(x["history"]) for x in other.pieces())


def test_gate_role_stale_and_revoked(pg,monkeypatch):
    p=preview(pg); before=snapshot(pg)
    for options in (dict(role="admin"),dict(username="other"),dict(confirmed=False)):
        with pytest.raises(PermissionError): submit(pg,p,**options)
    monkeypatch.delenv(FLAG)
    with pytest.raises(PermissionError): submit(pg,p)
    monkeypatch.setenv(FLAG,"1")
    pg.can_assign_creative_editor=lambda who:False
    with pytest.raises(PermissionError): submit(pg,p)
    pg.can_assign_creative_editor=lambda who:True
    assert snapshot(pg)==before
    with pg.engine.begin() as c: c.execute(text("UPDATE tareas SET descripcion='Changed' WHERE id='T1'"))
    changed=snapshot(pg)
    with pytest.raises(ValueError): submit(pg,p)
    assert snapshot(pg)==changed


@pytest.mark.parametrize("sql",[
    "UPDATE tareas SET estado='Pendiente' WHERE id='T1'",
    "UPDATE tareas SET cliente='Otro' WHERE id='T1'",
    "UPDATE tareas SET responsable_am='otra' WHERE id='T1'",
    "UPDATE tareas SET id_externo='editorial:piece:v1:"+A+"' WHERE id='T2'",
    "INSERT INTO tareas SELECT 'T3',cliente,tarea,responsable_am,estado,fecha_limite,categoria,id_externo,fecha_actualizacion,actualizado_por,descripcion,avance FROM tareas WHERE id='T1'",
])
def test_invalid_task_scope_or_duplicate_holds(pg,sql):
    with pg.engine.begin() as c:c.execute(text(sql))
    before=snapshot(pg)
    with pytest.raises(ValueError): preview(pg)
    assert snapshot(pg)==before


def test_other_doc_backlink_and_other_piece_state_hold(pg):
    with pg.engine.begin() as c: pg._save(c,"piece",C,0,body("T1","Competing"))
    with pytest.raises(ValueError): preview(pg)
    with pg.engine.begin() as c:
        c.execute(text("DELETE FROM amhub_editorial_documents WHERE id=:id"),{"id":C})
        rev,doc=pg._read(c,"piece",B); doc["versions"][-1]["state"]="Aprobado"; pg._save(c,"piece",B,rev,doc)
    with pytest.raises(ValueError): preview(pg)


def test_concurrent_same_preview_only_one_swap(pg):
    p=preview(pg); barrier=Barrier(2)
    def run():
        barrier.wait()
        try:return submit(pg,p)
        except ValueError:return False
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _:run(),range(2)))==[False,True]
    assert [r["id_externo"] for r in snapshot(pg)[0]]==[PREFIX+B,PREFIX+A]


def test_transaction_rolls_back_if_second_save_fails(pg,monkeypatch):
    p=preview(pg); before=snapshot(pg); save=pg._save
    def fail(c,kind,ident,rev,doc):
        if ident==B:raise RuntimeError("fixture")
        save(c,kind,ident,rev,doc)
    monkeypatch.setattr(pg,"_save",fail)
    with pytest.raises(RuntimeError): submit(pg,p)
    assert snapshot(pg)==before
