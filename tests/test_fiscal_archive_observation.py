from base64 import b64encode
from hashlib import sha256
import json,os
from datetime import datetime
import pytest
from sqlalchemy import create_engine,text
from am_hub_fiscal import id_periodo_fiscal
from am_hub_fiscal_archive_observation import observe_archived_native,_inspect
from am_hub_fiscal_stage_key import ART
from test_fiscal_acquisition_queue import snapshot,iva,run
from test_fiscal_mc_capture_review import workbook,row

NOW=datetime(2027,1,2,10,tzinfo=ART);PERIOD="2026-12"
S=snapshot(iva()); C=S["clients"][0]["cliente"]; OWNER=S["profiles"][0]["cuit"]; PID=id_periodo_fiscal(C,PERIOD)
PLAN=run(S,now=NOW)["plans"][0]
ARGS=dict(role="admin_general",allowed={C},client=C,period=PERIOD,
          plan_id=PLAN["id"],revision=PLAN["revision"],now=NOW)

def test_native_only_facts_not_computability():
    raw=workbook("ventas",[row("ventas")],owner=OWNER)
    r=_inspect(raw,owner=OWNER,side="ventas",period=PERIOD)
    assert r["Filas"]==1 and r["Cobertura"].startswith("No verificada")
    assert OWNER not in json.dumps(r)
    for invalid_owner,period in (("00000000019",PERIOD),(OWNER,"2026-11")):
        with pytest.raises(ValueError): _inspect(raw,owner=invalid_owner,side="ventas",period=period)
    with pytest.raises(ValueError):_inspect(workbook("ventas",[],owner=OWNER),owner=OWNER,side="ventas",period=PERIOD)

@pytest.fixture
def db():
    dedicated=os.getenv("AMHUB_TEST_ARCHIVE_PG_PORT")
    port=dedicated or os.getenv("AMHUB_TEST_FISCAL_POSTGRES_PORT")
    if not port:pytest.skip("dedicated synthetic PG required")
    assert port.isdecimal() and int(port)>1024
    dbname="archive_fixture" if dedicated else "fiscal_fixture"
    e=create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/{dbname}",hide_parameters=True)
    with e.begin() as c:
        assert c.execute(text("select current_database()=:dbname"),{"dbname":dbname}).scalar_one()
        assert c.execute(text("""SELECT count(*) FROM information_schema.tables
            WHERE table_schema='public' AND table_name IN
            ('clientes','fiscal_clientes','tareas','fiscal_periodos','fiscal_archivos')""")).scalar_one()==0
        for table,rows,cols in (
            ("clientes",S["clients"],["cliente","estado"]),
            ("fiscal_clientes",S["profiles"],["id","cliente","cuit","condicion_iva","iibb_regimen","iibb_jurisdiccion"]),
            ("tareas",S["tasks"],["id","cliente","estado","recurrente","serie_id","frecuencia","intervalo","ocurrencia","fecha_limite","id_externo","tarea","categoria","descripcion"])):
            c.execute(text(f'CREATE TABLE public.{table} ('+",".join(f'"{k}" text' for k in cols)+')'))
            for r in rows:
                c.execute(text(f'INSERT INTO public.{table} VALUES ('+",".join(":"+k for k in cols)+')'),{k:str(r[k]) if k in r else None for k in cols})
        c.execute(text("CREATE TABLE fiscal_periodos(id text,cliente text,periodo text)"))
        c.execute(text("INSERT INTO fiscal_periodos VALUES(:pid,:c,:p)"),{"pid":PID,"c":C,"p":PERIOD})
        c.execute(text("CREATE TABLE fiscal_archivos(id text,periodo_id text,cliente text,periodo text,categoria text,familia text,nombre text,tamano text,sha256 text,visible_cliente text,contenido_base64 text)"))
    yield e
    with e.begin() as c:c.execute(text("DROP TABLE fiscal_archivos,fiscal_periodos,tareas,fiscal_clientes,clientes"))
    e.dispose()

def insert(db, *, side="ventas", raw=None, override=None):
    category="comprobantes_emitidos" if side=="ventas" else "comprobantes_recibidos"
    if raw is None:raw=workbook(side,[row(side,**({"Nro. Doc. Receptor":OWNER[2:10]} if side=="compras" else {}))],owner=OWNER)
    r=dict(id=side,periodo_id=PID,cliente=C,periodo=PERIOD,categoria=category,familia=category,
           nombre="private-source.xlsx",tamano=str(len(raw)),sha256=sha256(raw).hexdigest(),
           visible_cliente="No",contenido_base64=b64encode(raw).decode())
    r.update(override or {})
    with db.begin() as c:c.execute(text("INSERT INTO fiscal_archivos VALUES("+",".join(":"+k for k in r)+")"),r)

def test_actual_pg_exact_document_and_no_writes(db):
    insert(db);insert(db,side="compras")
    before=db.connect()
    try:
        n=before.execute(text("SELECT count(*) FROM fiscal_archivos")).scalar_one()
    finally:before.close()
    out=observe_archived_native(db,**ARGS)
    assert out["status"]=="Revisión documental archivada",out
    assert [r["Filas"] for r in out["documentos"]]==[1,1],out
    assert out["calculation"]=="HOLD" and not out["coverage_verified"] and not out["source_authority_verified"] and not out["stage_written"]
    ser=json.dumps(out)
    assert OWNER not in ser and "private-source" not in ser and "sha256" not in ser and PLAN["id"] not in ser
    with db.connect() as c:assert c.execute(text("SELECT count(*) FROM fiscal_archivos")).scalar_one()==n

@pytest.mark.parametrize("case",["wrong_owner","wrong_period","corrupt","hash","public","duplicate","wrong_scope","stale","open","missing_period"])
def test_fail_closed(db,case):
    kw=dict(ARGS)
    if case=="wrong_owner":insert(db,raw=workbook("ventas",[row("ventas")],owner="00000000019"))
    elif case=="wrong_period":insert(db,raw=workbook("ventas",[row("ventas",Fecha="28/11/2026")],owner=OWNER))
    elif case=="corrupt":insert(db,raw=b"not xlsx")
    elif case=="hash":insert(db,override={"sha256":"0"*64})
    elif case=="public":insert(db,override={"visible_cliente":"Sí"})
    elif case=="duplicate":insert(db);insert(db,override={"id":"second"})
    elif case=="wrong_scope":insert(db,override={"cliente":"other"})
    elif case=="stale":insert(db);kw["revision"]="0"*64
    elif case=="open":kw["period"]="2027-01"
    elif case=="missing_period":
        with db.begin() as c:c.execute(text("DELETE FROM fiscal_periodos"))
    out=observe_archived_native(db,**kw)
    assert not any(r.get("Filas") for r in out["documentos"]),out
    assert out["calculation"]=="HOLD" and not out["source_authority_verified"] and not out["stage_written"]

def test_role_denial_pre_db():
    with pytest.raises(PermissionError):observe_archived_native(None,**{**ARGS,"role":"cliente"})
    with pytest.raises(PermissionError):observe_archived_native(None,**{**ARGS,"allowed":set()})

@pytest.mark.parametrize("sql",[
    "INSERT INTO clientes VALUES ('cliente ficticio a','Activo')",
    "INSERT INTO fiscal_clientes SELECT 'other','Other',cuit,condicion_iva,iibb_regimen,iibb_jurisdiccion FROM fiscal_clientes",
    "INSERT INTO tareas SELECT id,'Other',estado,recurrente,serie_id,frecuencia,intervalo,ocurrencia,fecha_limite,id_externo,tarea,categoria,descripcion FROM tareas",
    "INSERT INTO fiscal_periodos SELECT id,'Other',periodo FROM fiscal_periodos",
])
def test_global_collision_only_holds(db,sql):
    insert(db)
    with db.begin() as c:c.execute(text(sql))
    out=observe_archived_native(db,**ARGS)
    assert out["status"]=="HOLD" and out["documentos"]==[]

def test_empty_archive_not_verified_zero(db):
    out=observe_archived_native(db,**ARGS)
    assert out["status"]=="Revisión documental archivada"
    assert [r["Estado"] for r in out["documentos"]]==["No verificado","No verificado"]
    assert not any("Filas" in r for r in out["documentos"])

def test_ui_admin_exact_filters_and_default_closed(monkeypatch):
    import am_hub_fiscal_acquisition_queue_ui as ui
    import am_hub_fiscal_archive_observation as obs
    calls=[]
    monkeypatch.setattr(ui,"snapshot_acquisition",lambda _:S)
    def fake_read(engine,**kw):
        calls.append(kw);return {"reason":"No verificado","documentos":[{"Lado":"ventas","Estado":"No verificado"}]}
    monkeypatch.setattr(obs,"observe_archived_native",fake_read)
    class Fake:
        def __init__(self,role,selected=False,click=False):
            self.session_state={"role":role};self.selected=selected;self.click=click;self.out=[];self.buttons=[]
        def __getattr__(self,name):
            def f(*a,**kw):self.out.extend(a)
            return f
        def button(self,label,**kw):self.buttons.append(label);return self.click
    def choose(st,label,opts,default,key,**kw):
        return {"Período":PERIOD,"Impuesto":"IVA","Cliente":C}.get(label,default) if st.selected else default
    monkeypatch.setattr(ui,"_safe_selectbox",choose)
    team=Fake("cliente",True,True);ui.render(team,object());assert not team.out and not calls
    admin_default=Fake("admin_general");ui.render(admin_default,object());assert not admin_default.buttons and not calls
    admin_no_click=Fake("admin_general",True,False);ui.render(admin_no_click,object())
    assert admin_no_click.buttons and not calls
    admin=Fake("admin_general",True,True);ui.render(admin,object())
    assert len(calls)==1 and calls[0]["client"]==C and calls[0]["period"]==PERIOD
    assert OWNER not in json.dumps(admin.out,default=str)
    assert calls[0]["plan_id"] not in json.dumps(admin.out,default=str)
