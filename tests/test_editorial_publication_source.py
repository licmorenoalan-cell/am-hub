import pytest
from datetime import timedelta
from sqlalchemy import create_engine
from am_hub_editorial import Editorial, Access, META, now, planned_piece, Conflict
from am_hub_editorial_publication_source import source,confirm_copy

@pytest.fixture
def setup():
    engine=create_engine('sqlite://');META.create_all(engine)
    staff=Editorial(engine,Access('Equipo QA','staff',('QA',)),'QA')
    admin=Editorial(engine,Access('Admin QA','staff',('QA',)),'QA');admin.calendar_admin_check=lambda:True
    client=Editorial(engine,Access('Cliente QA','cliente',('QA',)),'QA')
    return staff,admin,client

def create(staff,client,media=None):
    ident=staff.save_piece(planned_piece('QA',now()+timedelta(days=2),'Instagram','Feed','copy','https://www.canva.com/design/QA/view'),media=media)
    staff.transition([(ident,1)],'Enviado');client.transition([(ident,2)],'Aprobado')
    return ident

def test_exact_asset_then_new_version_no_inheritance(setup):
    staff,admin,client=setup;payload=b'\x89PNG\r\n\x1a\nfixture'
    ident=create(staff,client,('qa.png','image/png',payload))
    for repo in (staff,admin):assert source(repo,ident,3,1)['payload']==payload
    p=staff.pieces()[0];staff.save_piece(dict(p, copy="Otra revisión"),ident=ident,expected=3)
    with pytest.raises(Conflict):source(staff,ident,3,1)
    assert source(staff,ident,4,2)['kind']=='pending'
    staff.transition([(ident,4)],'Enviado');client.transition([(ident,5)],'Aprobado')
    assert source(staff,ident,6,2)['kind']=='missing' # inherited asset is never final v2

def test_canva_requires_admin_verification_bound_to_version(setup):
    staff,admin,client=setup;ident=create(staff,client)
    assert source(staff,ident,3,1)['kind']=='missing'
    with pytest.raises(PermissionError):confirm_copy(staff,ident,3,1,confirmed=True)
    with pytest.raises(ValueError):confirm_copy(admin,ident,3,1)
    confirm_copy(admin,ident,3,1,confirmed=True)
    assert source(staff,ident,4,1)['kind']=='canva'
    p=admin.pieces()[0];p['url']='https://canva.link/new-qa'
    admin.save_piece(p,ident=ident,expected=4)
    admin.transition([(ident,5)],'Enviado');client.transition([(ident,6)],'Aprobado')
    assert source(staff,ident,7,2)['kind']=='missing'
    assert 'publication_copy' not in staff.pieces()[0]
    with pytest.raises(Conflict):confirm_copy(admin,ident,4,1,confirmed=True)

def test_isolation_and_revocation(setup):
    staff,admin,client=setup;ident=create(staff,client)
    with pytest.raises(PermissionError):source(client,ident,3,1)
    other=Editorial(staff.engine,Access('Other','staff',('Other',)),'Other')
    with pytest.raises(Conflict):source(other,ident,3,1)
    check=iter([True,False]);admin.calendar_admin_check=lambda:next(check)
    with pytest.raises(PermissionError):confirm_copy(admin,ident,3,1,confirmed=True)
    assert source(staff,ident,3,1)['kind']=='missing'

def test_admin_calendar_entry_and_equipo_primary():
    from streamlit.testing.v1 import AppTest
    from test_editorial_weekly_ui import APP,shown
    import streamlit as st
    st.cache_resource.clear()
    script=APP.replace('    return client', '''    staff.calendar_admin_check=lambda: True
    piece=next(p for p in staff.pieces() if p['title']=='Saludo semanal')
    client.transition([(piece['id'],piece['revision'])],'Aprobado')
    return staff''').replace("        calendar_view(fixture(), client_section='Calendario')",'''        repo=fixture()
        piece=next(p for p in repo.pieces() if p['title']=='Saludo semanal')
        st.session_state['editorial_panel_Cuenta Piloto QA_True_False']=('piece',piece['id'])
        calendar_view(repo,client_section='Calendario')''')
    app=AppTest.from_string(script).run(timeout=15)
    app.run()
    assert not app.exception
    assert not [x for x in app.get('link_button') if x.label=='Abrir versión para publicar']
    next(x for x in app.checkbox if x.label.startswith('Verifiqué que el enlace vigente')).check()
    shown(app,'Confirmar copia de esta versión')[0].click().run()
    assert not app.exception and not app.error, str(app.error)
    assert len([x for x in app.get('link_button') if x.label=='Abrir versión para publicar'])==1, str(app)
    st.cache_resource.clear()
    script=APP.replace('    return client', '''    from am_hub_editorial_publication_source import confirm_copy
    staff.calendar_admin_check=lambda:True
    piece=next(p for p in staff.pieces() if p['title']=='Saludo semanal')
    client.transition([(piece['id'],piece['revision'])],'Aprobado')
    confirm_copy(staff,piece['id'],3,1,confirmed=True)
    staff.calendar_admin_check=lambda:False
    return staff''')
    app=AppTest.from_string(script).run(timeout=15)
    next(x for x in app.selectbox if x.label=="Semana").set_value("2026-12-21").run()
    assert not app.exception and not app.error, str(app.error)
    assert len([x for x in app.get('link_button') if x.label=='Abrir versión para publicar'])==1, str(app)
    st.cache_resource.clear()

def test_missing_legacy_asset_and_invalid_link(setup):
    staff,admin,client=setup
    ident=staff.save_piece(dict(planned_piece('Legacy QA',now(),'Instagram','Feed','','https://example.org/design'),legacy_id='synthetic-old'),media=('old.png','image/png',b'\x89PNG\r\n\x1a\nqa'))
    staff.transition([(ident,1)],'Enviado');client.transition([(ident,2)],'Aprobado')
    assert source(staff,ident,3,1)['kind']=='missing'
    with pytest.raises(Conflict):confirm_copy(admin,ident,3,1,confirmed=True)

def test_changes_closure_uses_exact_current_source(setup):
    from am_hub_editorial_changes_closure import register
    staff,admin,client=setup
    ident=staff.save_piece(planned_piece('Changes QA',now(),'Instagram','Story','',''),media=('final.mp4','video/mp4',b'0000ftyp0000'))
    staff.transition([(ident,1)],'Enviado')
    register(admin,ident,2,1,reason='QA changes',confirmed=True)
    assert source(staff,ident,3,1)['mime']=='video/mp4'


def test_asset_opens_inline_through_calendar():
    from streamlit.testing.v1 import AppTest
    from test_editorial_weekly_ui import APP,shown
    import streamlit as st
    st.cache_resource.clear()
    script=APP.replace('    return client', """    piece=next(p for p in staff.pieces() if p['title']=='Saludo semanal')
    staff.save_piece(piece,ident=piece['id'],expected=piece['revision'],media=('qa.png','image/png',b'\\x89PNG\\r\\n\\x1a\\nfixture'))
    staff.transition([(piece['id'],3)],'Enviado')
    client.transition([(piece['id'],4)],'Aprobado')
    return staff""")
    app=AppTest.from_string(script).run(timeout=15)
    next(x for x in app.selectbox if x.label=='Semana').set_value('2026-12-21').run()
    shown(app,'Abrir versión para publicar')[0].click().run()
    assert not app.exception and not app.error
    assert len(app.get('iframe'))==1
    st.cache_resource.clear()
