from datetime import timedelta
import pytest
from sqlalchemy import create_engine
from am_hub_editorial import Access, Editorial, META, Conflict, now, planned_piece
from am_hub_editorial_changes_closure import register, STATE, EVENT

@pytest.fixture
def setup():
    engine=create_engine('sqlite://')
    META.create_all(engine)
    admin=Editorial(engine, Access('Admin QA','staff',('QA',)), 'QA')
    admin.calendar_admin_check=lambda: True
    client=Editorial(engine, Access('Client QA','cliente',('QA',)), 'QA')
    ident=admin.save_piece(planned_piece('Story QA',now()+timedelta(days=3),'Instagram','Story','Copy intacto','https://canva.link/qa'))
    admin.transition([(ident,1)],'Enviado')
    return admin,client,ident

def call(repo,ident,expected=2,version=1,**kwargs):
    args=dict(reason='Cambios verificados por el equipo QA',confirmed=True);args.update(kwargs)
    return register(repo,ident,expected,version,**args)

def test_audit_versions_counts_and_no_publication(setup):
    from am_hub_editorial_service_plan import service_progress
    from am_hub_editorial_workspace_requests import editorial_board_approved,board_piece_html
    admin,client,ident=setup;before=client.pieces()[0]
    call(admin,ident);after=client.pieces()[0]
    assert after['state']==STATE and after['approved'] and not after['review_open']
    assert all(after[k]==before[k] for k in ('title','scheduled','copy','url','number','asset'))
    assert 'published_at' not in after and 'external_approval' not in after
    event=after['history'][-1]
    assert event['action']==EVENT and event['actor']=='Admin QA' and event['version']==1
    assert event['note']==after['internal_closure']['reason'] and event['at']==after['internal_closure']['at']
    from am_hub_report_samples import calendar_samples
    assert calendar_samples([after],after['scheduled'][:7])[0]['state']=='Aprobada con cambios, sin publicar'
    assert editorial_board_approved(after)
    html,_=board_piece_html(after);assert STATE in html and 'am-board-authorized' in html
    goal=dict(window='Mensual',start='2020-01-01',end='',channel='Instagram',formats=[],mode='Sin meta',label='QA',note='',target=None)
    day=now().date()+timedelta(days=3)
    row=service_progress([after],[goal],day,day)[0]
    assert row['approved']==1 and row['published']==0 and row['scheduled']==0
    with pytest.raises(Conflict):call(admin,ident)
    admin.save_piece(dict(before, copy="Otra revisión"),ident=ident,expected=3)
    current=admin.pieces()[0]
    assert current['state']=='Borrador' and not current['approved'] and 'internal_closure' not in current
    assert current['versions'][0]['internal_closure']==after['internal_closure']
    assert client.pieces()[0]['state']=='Revisión cerrada'
    admin.transition([(ident,4)],'Enviado')
    assert client.pieces()[0]['review_open'] and not client.pieces()[0]['approved']

@pytest.mark.parametrize('kwargs',[{'reason':''},{'reason':'  '},{'reason':'x'*2001},{'confirmed':False}])
def test_validation(setup,kwargs):
    admin,client,ident=setup
    with pytest.raises(ValueError):call(admin,ident,**kwargs)
    assert client.pieces()[0]['revision']==2

def test_authorization_revocation_cross_client_and_generic_transition(setup):
    admin,client,ident=setup
    with pytest.raises(PermissionError):call(client,ident)
    admin.calendar_admin_check=lambda:False
    with pytest.raises(PermissionError):call(admin,ident)
    calls=iter([True,False]);admin.calendar_admin_check=lambda:next(calls)
    with pytest.raises(PermissionError):call(admin,ident)
    other=Editorial(admin.engine,Access('Other','staff',('Other',)),'Other');other.calendar_admin_check=lambda:True
    with pytest.raises(Conflict):call(other,ident)
    with pytest.raises(ValueError):admin.transition([(ident,2)],STATE)
    assert client.pieces()[0]['state']=='Enviado'

def test_conflict_rollback_and_unselected(setup,monkeypatch):
    admin,client,ident=setup
    excluded=admin.save_piece(planned_piece('Other QA',now(),'LinkedIn','Placa','',''))
    admin.transition([(excluded,1)],'Enviado')
    before=client.pieces()
    with pytest.raises(Conflict):call(admin,ident,version=2)
    original=admin._save
    def fail(*args): original(*args);raise RuntimeError('fixture')
    monkeypatch.setattr(admin,'_save',fail)
    with pytest.raises(RuntimeError):call(admin,ident)
    assert client.pieces()==before
    monkeypatch.setattr(admin,'_save',original);call(admin,ident)
    assert next(p for p in client.pieces() if p['id']==excluded)==next(p for p in before if p['id']==excluded)

@pytest.mark.parametrize('state',['Borrador','Cancelado','Aprobado'])
def test_excludes_invalid_states(setup,state):
    admin,client,ident=setup
    if state=='Borrador':admin.save_piece(dict(admin.pieces()[0], copy="Otra revisión"),ident=ident,expected=2)
    elif state=='Aprobado':client.transition([(ident,2)],state)
    else:admin.transition([(ident,2)],state)
    with pytest.raises(Conflict):call(admin,ident,expected=3,version=2 if state=='Borrador' else 1)

def test_client_requested_changes_can_close(setup):
    admin,client,ident=setup;client.transition([(ident,2)],'Cambios solicitados','Ajustar texto')
    call(admin,ident,expected=3)
    assert client.pieces()[0]['state']==STATE

def test_actual_calendar_detail_and_client_board(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from test_editorial_weekly_ui import APP,shown
    import streamlit as st
    st.cache_resource.clear()
    script=APP.replace('    return client','    staff.calendar_admin_check=lambda: True\n    return staff')
    script=script.replace("        calendar_view(fixture(), client_section='Calendario')",'''        repo=fixture()
        piece=next(p for p in repo.pieces() if p['title']=='Saludo semanal')
        st.session_state['editorial_panel_Cuenta Piloto QA_True_False']=('piece',piece['id'])
        calendar_view(repo,client_section='Calendario')''')
    app=AppTest.from_string(script).run(timeout=15)
    shown(app,'Marcar Aprobada con cambios')[0].click().run()
    assert app.error and not app.exception
    next(x for x in app.text_area if x.label=='Motivo del cierre').set_value('Corrección QA aplicada')
    next(x for x in app.checkbox if x.label=='Confirmo que los cambios están aplicados en esta versión.').check()
    shown(app,'Marcar Aprobada con cambios')[0].click().run()
    text='\n'.join(x.value for x in app.markdown)
    assert not app.exception and STATE in text and EVENT in text and 'Staff' in text
    assert not shown(app,'Marcar Aprobada con cambios')
    st.cache_resource.clear()
    monkeypatch.setenv('AM_HUB_EDITORIAL_WEEKLY_CLIENTS','Cuenta Piloto QA')
    script=APP.replace('    return client', '''    staff.calendar_admin_check=lambda: True
    from am_hub_editorial_changes_closure import register
    piece=next(p for p in staff.pieces() if p['title']=='Saludo semanal')
    register(staff,piece['id'],piece['revision'],piece['number'],reason='QA',confirmed=True)
    return client''')
    app=AppTest.from_string(script).run(timeout=15)
    text='\n'.join(x.value for x in app.markdown)
    assert not app.exception and STATE in text and 'am-board-authorized' in text
    app.session_state['editorial_filter_values_Cuenta Piloto QA_False_False']={'net':['Instagram'],'format':[],'state':[]}
    app.run()
    shown(app,'Ver detalle')[0].click().run()
    assert not shown(app,'Autorizar') and not shown(app,'Pedir cambios') and not shown(app,'Marcar Aprobada con cambios')
    st.cache_resource.clear()
