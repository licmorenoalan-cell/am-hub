from datetime import timedelta
import pytest
from sqlalchemy import create_engine
from am_hub_editorial import Access, Editorial, META, Conflict, now, planned_piece
from am_hub_editorial_external_approval import register

@pytest.fixture
def setup():
    engine=create_engine('sqlite://')
    META.create_all(engine)
    admin=Editorial(engine, Access('Admin QA','staff',('QA',)), 'QA')
    admin.calendar_admin_check=lambda: True
    client=Editorial(engine, Access('Client QA','cliente',('QA',)), 'QA')
    ident=admin.save_piece(planned_piece('Feed QA',now()+timedelta(days=3),'Instagram','Feed','Copy intacto','https://canva.link/qa'))
    admin.transition([(ident,1)],'Enviado')
    return admin,client,ident

def call(repo, ident, expected=2, version=1, **kwargs):
    args=dict(approved_on=now().date()-timedelta(days=2),source='WhatsApp',reference='Mensaje QA verificado',confirmed=True)
    args.update(kwargs)
    return register(repo,ident,expected,version,**args)

def test_record_audit_retry_and_new_version(setup):
    admin,client,ident=setup
    before=client.pieces()[0]
    result=call(admin,ident)
    after=client.pieces()[0]
    assert after['state']=='Aprobado' and after['approved'] and not after['review_open']
    assert all(after[k]==before[k] for k in ('title','scheduled','copy','url','number','asset'))
    event=after['history'][-1]
    assert event['action']=='Aprobación externa registrada' and event['actor']=='Admin QA'
    assert event['external_approval']==result and result['recorded_by']=='Admin QA'
    assert result['approved_on']!=result['recorded_at'][:10]
    with pytest.raises(Conflict): call(admin,ident)
    assert len(client.pieces()[0]['history'])==len(after['history'])
    admin.save_piece(dict(before, copy="Otra revisión"),ident=ident,expected=3)
    assert admin.pieces()[0]['state']=='Borrador' and not admin.pieces()[0]['approved']
    assert 'external_approval' not in admin.pieces()[0]
    assert admin.pieces()[0]['versions'][0]['external_approval']==result

@pytest.mark.parametrize('args',[{'confirmed':False},{'reference':''},{'source':'Email'},{'approved_on':None},{'approved_on':now().date()+timedelta(days=1)}])
def test_invalid_evidence(setup,args):
    admin,client,ident=setup
    with pytest.raises(ValueError): call(admin,ident,**args)
    assert client.pieces()[0]['state']=='Enviado'

def test_permissions_revocation_and_foreign_client(setup):
    admin,client,ident=setup
    with pytest.raises(PermissionError): call(client,ident)
    admin.calendar_admin_check=lambda: False
    with pytest.raises(PermissionError): call(admin,ident)
    calls=iter([True,False]);admin.calendar_admin_check=lambda: next(calls)
    with pytest.raises(PermissionError): call(admin,ident)
    other=Editorial(admin.engine,Access('Other admin','staff',('Other',)),'Other')
    other.calendar_admin_check=lambda: True
    with pytest.raises(Conflict): call(other,ident)
    assert client.pieces()[0]['revision']==2

@pytest.mark.parametrize('channel,fmt,state',[('Instagram','Story','Enviado'),('LinkedIn','Placa','Enviado'),('Instagram','Feed','Cancelado'),('Instagram','Feed','Borrador')])
def test_excluded_and_unshared(setup,channel,fmt,state):
    admin,_,_=setup
    ident=admin.save_piece(planned_piece('Excluded',now(),'Instagram' if channel=='Instagram' else channel,fmt,'',''))
    revision=1
    if state!='Borrador':
        admin.transition([(ident,revision)],'Enviado');revision+=1
    if state=='Cancelado':
        admin.transition([(ident,revision)],'Cancelado');revision+=1
    with pytest.raises(Conflict):call(admin,ident,expected=revision)

def test_wrong_version_and_rollback(setup,monkeypatch):
    admin,client,ident=setup
    with pytest.raises(Conflict):call(admin,ident,version=2)
    original=admin._save
    def fail(*args):
        original(*args)
        raise RuntimeError('synthetic failure')
    monkeypatch.setattr(admin,'_save',fail)
    with pytest.raises(RuntimeError):call(admin,ident)
    assert client.pieces()[0]['revision']==2 and client.pieces()[0]['state']=='Enviado'

def test_ui_entrypoint(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from test_editorial_weekly_ui import APP, shown
    import streamlit as st
    st.cache_resource.clear()
    script=APP.replace("('Saludo semanal','Instagram','Story'", "('Saludo semanal','Instagram','Feed'")
    script=script.replace('    return client','    staff.calendar_admin_check=lambda: True\n    return staff')
    script=script.replace('        calendar_view(fixture(), client_section=\'Calendario\')', '''        repo=fixture()
        piece=next(p for p in repo.pieces() if p['title']=='Saludo semanal')
        st.session_state['editorial_panel_Cuenta Piloto QA_True_False']=('piece',piece['id'])
        calendar_view(repo,client_section='Calendario')''')
    app=AppTest.from_string(script).run(timeout=15)
    shown(app,'Registrar aprobación externa')[0].click().run()
    assert app.error and not app.exception
    app.date_input[0].set_value(now().date()-timedelta(days=2))
    app.text_area[0].set_value('Mensaje ficticio verificado')
    app.checkbox[0].check()
    shown(app,'Registrar aprobación externa')[0].click().run()
    text='\n'.join(m.value for m in app.markdown)
    assert not app.exception and 'Aprobación externa registrada' in text and 'Staff' in text
    assert not shown(app,'Registrar aprobación externa')
    st.cache_resource.clear()


def test_only_selected_piece_changes(setup):
    admin, client, ident = setup
    excluded=[]
    for title in ('Correction A QA', 'Correction B QA', 'Other feed QA'):
        item=admin.save_piece(planned_piece(title,now(),'Instagram','Feed','Unchanged',''))
        admin.transition([(item,1)],'Enviado')
        excluded.append(item)
    before={p['id']:p for p in client.pieces() if p['id'] in excluded}
    call(admin,ident)
    assert {p['id']:p for p in client.pieces() if p['id'] in excluded}==before
