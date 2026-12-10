import json
from dataclasses import replace
import pytest
from sqlalchemy import create_engine
from am_hub_editorial import META, Editorial, Access, Conflict
from am_hub_editorial_tracking_resources import save_tracking, share_tracking, list_tracking
from am_hub_tracking_mail import MailPolicy, Recipient, dispatch, client_destination

@pytest.fixture
def fixture(tmp_path):
    engine = create_engine('sqlite:///'+str(tmp_path/'fixture.db'))
    META.create_all(engine)
    repo = Editorial(engine, Access('staff-test','staff',('Ficticio',)), 'Ficticio')
    sent=[]
    people=[Recipient('test-client','internal@example.test','Ficticio',True,True),
            Recipient('wrong','external@example.test','Other',True,True)]
    repo.tracking_mail=MailPolicy(lambda c,cl: people, lambda m,k: sent.append((m,k)) or k,
                                  'https://portal.example.test',frozenset({'internal@example.test'}),True)
    return repo,sent,people

def card(repo,state='En revisión'):
    return save_tracking(repo,'Tarjeta ficticia',state,None,'Texto visible','',None,'Revisar propuesta')

def test_explicit_share_only_and_retry(fixture):
    r,s,p=fixture;i=card(r)
    assert not s and not r._list('tracking_mail')
    share_tracking(r,i,1,notify=True)
    assert len(s)==1
    event=r._list('tracking_mail')[0]
    dispatch(r,event[0]); assert len(s)==1
    with pytest.raises(Conflict):share_tracking(r,i,1,notify=True)
    share_tracking(r,i,2,notify=True);assert len(s)==1
    save_tracking(r,'Corregida','En revisión',None,'Nuevo texto','',None,'Revisar propuesta',i,2)
    share_tracking(r,i,3,notify=True);assert len(s)==2 and s[0][1]!=s[1][1]

def test_other_actions_no_backfill(fixture):
    r,s,p=fixture;i=card(r,'En curso');share_tracking(r,i,1,notify=True)
    j=card(r);share_tracking(r,j,1)
    share_tracking(r,j,2,notify=True)
    assert not s and not r._list('tracking_mail')

def test_failure_after_commit_never_resends(fixture):
    r,s,p=fixture
    def lost(m,k):s.append((m,k));raise TimeoutError()
    r.tracking_mail=replace(r.tracking_mail,sender=lost)
    i=card(r);share_tracking(r,i,1,notify=True)
    e=r._list('tracking_mail')[0]
    assert e[2]['deliveries']['internal@example.test']['status']=='uncertain'
    assert list_tracking(r)[0]['shared_current']
    dispatch(r,e[0]);assert len(s)==1

def test_no_leak_recipients_revocation_and_client_denial(fixture):
    r,s,p=fixture;i=card(r)
    with r.engine.begin() as c:
        rev,d=r._read(c,'tracking',i);d['private_notes']='DO NOT SEND';d['draft']['content_request']={'detail':'Descripción visible','ideal':''}
        r._save(c,'tracking',i,rev,d)
    share_tracking(r,i,2,notify=True)
    assert s[0][0]['to']=='internal@example.test' and 'DO NOT SEND' not in json.dumps(s)
    assert 'Descripción visible' in s[0][0]['html'] and 'tracking_card=' in s[0][0]['html']
    customer=Editorial(r.engine,Access('test-client','cliente',('Ficticio',)),'Ficticio')
    with pytest.raises(PermissionError):share_tracking(customer,i,3,notify=True)
    p[:]=[replace(p[0],active=False)]
    j=card(r);share_tracking(r,j,1,notify=True);assert len(s)==1

def test_queue_atomic_rollback(fixture,monkeypatch):
    r,s,p=fixture;i=card(r)
    import am_hub_tracking_mail
    monkeypatch.setattr(am_hub_tracking_mail,'enqueue',lambda *a: (_ for _ in ()).throw(RuntimeError('storage')))
    with pytest.raises(RuntimeError):share_tracking(r,i,1,notify=True)
    assert not list_tracking(r)[0]['shared_current'] and not s

def test_disabled_and_links(fixture):
    r,s,p=fixture;del r.tracking_mail;i=card(r);share_tracking(r,i,1,notify=True)
    assert not s and r._list('tracking_mail')[0][2]['status']=='disabled'
    assert client_destination({'tracking_client':'Ficticio','tracking_card':i},'Ficticio')==i
    assert client_destination({'tracking_client':'Other','tracking_card':i},'Ficticio') is None

def test_actual_tracking_button_apptest(fixture):
    from streamlit.testing.v1 import AppTest
    r,s,p=fixture;i=card(r)
    app=AppTest.from_string('''import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
st.title("Marketing digital")
st.subheader("Seguimiento")
repo=st.session_state["fixture_repo"]
tracking_view(repo,"test",None,False)
''')
    app.session_state['fixture_repo']=r
    app.session_state['track_detail_test']=i
    app.run()
    assert not app.exception
    next(b for b in app.button if b.label=='Compartir actualización').click().run()
    assert not app.exception and len(s)==1
    app.run();assert not app.exception and len(s)==1
    assert not any(b.label=='Compartir actualización' for b in app.button)


def test_save_same_content_then_share_does_not_notify(fixture):
    r,s,p=fixture;i=card(r);share_tracking(r,i,1,notify=True)
    save_tracking(r,'Tarjeta ficticia','En revisión',None,'Texto visible','',None,'Revisar propuesta',i,2)
    share_tracking(r,i,3,notify=True)
    assert len(s)==1 and len(r._list('tracking_mail'))==1


def test_revocation_before_dispatch_and_restart(fixture, monkeypatch):
    import am_hub_tracking_mail as mail
    r,s,p=fixture;i=card(r)
    with monkeypatch.context() as patch:
        patch.setattr(mail,'dispatch',lambda *a:None)
        share_tracking(r,i,1,notify=True)
    event=r._list('tracking_mail')[0][0]
    p[:]=[replace(p[0],active=False)]
    dispatch(r,event)
    assert not s and r._list('tracking_mail')[0][2]['deliveries']['internal@example.test']['status']=='revoked'
    p[:]=[replace(p[0],active=True)]
    dispatch(r,event);assert not s


def test_concurrent_dispatch_single_claim(fixture, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import am_hub_tracking_mail as mail
    r,s,p=fixture;i=card(r)
    with monkeypatch.context() as patch:
        patch.setattr(mail,'dispatch',lambda *a:None)
        share_tracking(r,i,1,notify=True)
    event=r._list('tracking_mail')[0][0]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _:dispatch(r,event),range(2)))
    assert len(s)==1
    fresh=Editorial(r.engine,r.access,r.client);fresh.tracking_mail=r.tracking_mail
    dispatch(fresh,event);assert len(s)==1


def test_invalid_config_keeps_share_and_disabled_has_no_backfill(fixture):
    r,s,p=fixture;r.tracking_mail=replace(r.tracking_mail,base_url='http://external.example.test')
    i=card(r);share_tracking(r,i,1,notify=True)
    assert list_tracking(r)[0]['shared_current'] and not s
    event=r._list('tracking_mail')[0];assert event[2]['status']=='configuration_unavailable'
    r.tracking_mail=replace(r.tracking_mail,base_url='https://portal.example.test')
    dispatch(r,event[0]);assert not s
