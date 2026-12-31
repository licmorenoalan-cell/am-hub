"""Only an explicit exact-art confirmation can create a new frozen attachment."""
from datetime import timedelta
from sqlalchemy import create_engine, delete, select, update
from streamlit.testing.v1 import AppTest
import pytest

from am_hub_editorial import Access, ASSETS, Editorial, META, planned_piece, _scope
from am_hub_editorial_internal_review import Policy, READY, decide, request, set_brief
from am_hub_editorial_publication_source import source
from test_editorial_internal_review import DATE, FILE, accounts
from test_editorial_weekly_ui import APP, shown

def create_with_link(repo, *, media=FILE):
    return repo.save_piece(planned_piece("Pieza QA", DATE, "Instagram", "Feed", "Texto",
        "https://canva.link/exact"), media=media)

def asset_rows(repo, ident):
    with repo.engine.connect() as conn:
        return conn.execute(select(ASSETS.c.version, ASSETS.c.name, ASSETS.c.mime, ASSETS.c.payload)
                            .where(_scope(ASSETS,repo.client,piece=ident)).order_by(ASSETS.c.version)).all()

@pytest.mark.parametrize("field,value",[("copy","Copy corregido"),("title","Título corregido")])
def test_explicit_keep_creates_byte_exact_current_asset_and_requires_fresh_approval(accounts,field,value):
    alan,lali,_,jaz=accounts
    ident=create_with_link(alan)
    set_brief(alan,ident,1,"Briefing QA")
    request(lali,ident,2)
    decide(alan,ident,3,approve=True)
    alan.transition([(ident,4)],"Enviado")
    jaz.transition([(ident,5)],"Aprobado")
    original=lali.pieces()[0]
    assert source(alan,ident,6,1)["payload"]==FILE[2]
    lali.save_piece(dict(original,**{field:value}),ident,6,keep_media=True)
    fresh=lali.pieces()[0]
    assert fresh["number"]==2 and fresh["asset"]==2 and fresh["state"]=="Borrador"
    assert not fresh["approved"] and not fresh["shared"] and "internal_review" not in fresh
    assert [(r.version,r.name,r.mime,r.payload) for r in asset_rows(lali,ident)]==[(1,*FILE),(2,*FILE)]
    assert any(e["action"]=="Creatividad conservada sin cambios" for e in fresh["history"])
    assert not jaz.asset(ident,2) and source(alan,ident,7,2)["kind"]=="pending"
    request(lali,ident,7); decide(alan,ident,8,approve=True)
    alan.transition([(ident,9)],"Enviado")
    assert source(alan,ident,10,2)["kind"]=="pending"
    jaz.transition([(ident,10)],"Aprobado")
    assert source(alan,ident,11,2)["payload"]==FILE[2]
    assert jaz.asset(ident,2).payload==FILE[2]

@pytest.mark.parametrize("changed",[
    {"url":"https://canva.link/other"},
    {"channel":"Facebook"}, {"format":"Story"}, {"adaptation":True},
])
def test_explicit_keep_with_changed_creative_context_does_not_clone(accounts,changed):
    alan,lali,_,_=accounts
    ident=create_with_link(alan)
    set_brief(alan,ident,1,"Briefing")
    old=lali.pieces()[0]
    lali.save_piece(dict(old,**changed),ident,2,keep_media=True)
    fresh=lali.pieces()[0]
    assert fresh["asset"] is None and len(asset_rows(lali,ident))==1
    with pytest.raises(ValueError,match="archivo anterior"):
        request(lali,ident,fresh["revision"])

def test_changed_strategy_does_not_clone_exact_asset(accounts):
    alan,lali,_,_=accounts
    ident=create_with_link(alan)
    alan.save_strategy("2027-01",0,{"objective":"Fixture","audience":"Fixture"},{})
    current=lali.pieces()[0]
    lali.save_piece(dict(current,strategy="2027-01"),ident,current["revision"],keep_media=True)
    updated=lali.pieces()[0]
    assert updated["number"]==2 and updated["asset"] is None
    assert len(asset_rows(lali,ident))==1


def test_implicit_and_stale_explicit_pointer_never_promote(accounts):
    alan,lali,_,_=accounts
    ident=create_with_link(alan);set_brief(alan,ident,1,"Briefing")
    current=lali.pieces()[0]
    lali.save_piece(dict(current,copy="Cambio implícito"),ident,2)
    current=lali.pieces()[0]
    assert current["number"]==2 and current["asset"]==1
    with pytest.raises(ValueError,match="archivo anterior"):
        request(lali,ident,current["revision"])
    lali.save_piece(dict(current,copy="Otro cambio explícito"),ident,current["revision"],keep_media=True)
    fresh=lali.pieces()[0]
    assert fresh["number"]==3 and fresh["asset"] is None and len(asset_rows(lali,ident))==1
    with pytest.raises(ValueError,match="archivo anterior"):
        request(lali,ident,fresh["revision"])

def test_explicit_false_or_new_upload_do_not_clone(accounts):
    alan,lali,_,_=accounts
    ident=create_with_link(alan);old=lali.pieces()[0]
    lali.save_piece(dict(old,copy="Retirar arte"),ident,old["revision"],keep_media=False)
    fresh=lali.pieces()[0]
    assert fresh["asset"] is None and len(asset_rows(lali,ident))==1
    replacement=("nueva.png","image/png",b"\x89PNG\r\n\x1a\nreplacement")
    lali.save_piece(dict(fresh,copy="Archivo nuevo"),ident,fresh["revision"],media=replacement,keep_media=True)
    latest=lali.pieces()[0]
    assert latest["asset"]==3 and asset_rows(lali,ident)[-1].payload==replacement[2]

def test_explicit_date_only_preserves_version_and_approval(accounts):
    alan,lali,_,jaz=accounts
    ident=create_with_link(alan);set_brief(alan,ident,1,"Briefing")
    request(lali,ident,2)
    old=lali.pieces()[0]
    lali.save_piece(dict(old,scheduled=(DATE+timedelta(days=1)).isoformat()),ident,old["revision"],keep_media=True)
    fresh=lali.pieces()[0]
    assert fresh["number"]==1 and fresh["asset"]==1 and len(asset_rows(lali,ident))==1
    assert fresh["internal_review"]==old["internal_review"]
    assert fresh["revision"]==old["revision"]+1

@pytest.mark.parametrize("corrupt",[False,True])
def test_missing_or_corrupt_prior_asset_fails_closed(accounts,corrupt):
    alan,lali,_,_=accounts
    ident=create_with_link(alan);old=lali.pieces()[0]
    foreign=Editorial(alan.engine,Access("foreign","staff",("Other",)),"Other")
    other_piece=alan.save_piece(planned_piece("Otra pieza",DATE,"Instagram","Feed","Texto"),media=FILE)
    # Create same exact ID/version in a different tenant; cannot be used as fallback.
    foreign.save_piece(planned_piece("Otra cuenta",DATE,"Instagram","Feed","Texto"),ident=ident,media=FILE)
    with alan.engine.begin() as conn:
        target=_scope(ASSETS,alan.client,piece=ident,version=1)
        if corrupt:
            conn.execute(update(ASSETS).where(target).values(payload=b"not media"))
        else:
            conn.execute(delete(ASSETS).where(target))
    with pytest.raises(ValueError):
        lali.save_piece(dict(old,copy="Texto nuevo"),ident,old["revision"],keep_media=True)
    unchanged=next(p for p in lali.pieces() if p["id"]==ident)
    assert unchanged["number"]==1 and unchanged["revision"]==old["revision"]
    assert not any(r.version==2 for r in asset_rows(lali,ident))
    assert asset_rows(foreign,ident)[0].payload==FILE[2] and asset_rows(alan,other_piece)[0].payload==FILE[2]

def test_staff_edit_control_retains_exact_art_on_copy_only(monkeypatch):
    monkeypatch.setenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS","Cuenta Piloto QA")
    script=APP.replace("    return client", """    fields=planned_piece('Arte QA',day,'Instagram','Feed','copy','https://canva.link/fixture')
    ident=staff.save_piece(fields,media=('fixture.png','image/png',b'\\x89PNG\\r\\n\\x1a\\nfixture'))
    return staff""").replace("calendar_view(fixture(), client_section='Calendario')",
        "calendar_view(fixture(), marketing=True, staff_weekly=True, client_section='Calendario')\n        st.session_state['asset_qa'] = next(p['asset'] for p in fixture().pieces() if p['title']=='Arte QA')")
    app=AppTest.from_string(script).run(timeout=20)
    app.selectbox(key="editorial_week_pick_Cuenta Piloto QA_True_False_marketing_2026-12-01").set_value("2026-12-21").run(timeout=20)
    next(b for b in shown(app,"Ver detalle") if b.proto.help=="Arte QA").click().run(timeout=20)
    shown(app,"Editar")[0].click().run(timeout=20)
    keep=next(x for x in app.checkbox if x.label.startswith("Conservar exactamente"))
    assert keep.value is True
    next(x for x in app.text_area if x.label=="Copy").set_value("copy corregido")
    shown(app,"Guardar cambios")[0].click().run(timeout=20)
    assert not app.exception and not app.error
    assert app.session_state["asset_qa"]==2
