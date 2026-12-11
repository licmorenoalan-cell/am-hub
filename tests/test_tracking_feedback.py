from copy import deepcopy
from unittest.mock import patch
import pytest
from sqlalchemy import create_engine
from streamlit.testing.v1 import AppTest
from am_hub_editorial import META, Editorial, Access, Conflict
from am_hub_editorial_tracking_resources import save_tracking, share_tracking, list_tracking
from am_hub_tracking_feedback import review_tracking
from am_hub_editorial_period import tracking_matches

@pytest.fixture
def fixture(tmp_path):
    e=create_engine('sqlite:///'+str(tmp_path/'fixture.db'));META.create_all(e)
    staff=Editorial(e,Access('team','staff',('Synthetic',)),'Synthetic')
    client=Editorial(e,Access('client','cliente',('Synthetic',)),'Synthetic');client.tracking_actor_check=lambda:True
    ident=save_tracking(staff,'Synthetic review','En revisión',None,'Visible','',None,'');share_tracking(staff,ident,1)
    yield staff,client,ident
    e.dispose()

def read(repo,i):
    with repo.engine.connect() as c:return repo._read(c,'tracking',i)

def test_feedback_changes_approval_and_draft_preserved(fixture):
    s,c,i=fixture;before=deepcopy(read(s,i)[1])
    review_tracking(c,i,2,'Devolución','Mi comentario')
    assert read(c,i)[1]['shared']['state']=='En revisión'
    with pytest.raises(ValueError):review_tracking(c,i,3,'Pedir cambios',' ')
    review_tracking(c,i,3,'Pedir cambios','Ajustar texto')
    rev,doc=read(c,i);assert doc['shared']['state']=='Cambios solicitados'
    assert doc['draft']==before['draft'] and len(doc['review_history'])==2
    with pytest.raises(Conflict):review_tracking(c,i,rev,'Autorizar')
    # Deliberately share a new review. Prior feedback remains historical, not approval.
    share_tracking(s,i,rev);rev,doc=read(c,i)
    assert doc['shared']['state']=='En revisión' and 'review_decision' not in doc
    old_version=doc['review_history'][0]['version'];assert doc['review_version']!=old_version
    review_tracking(c,i,rev,'Autorizar')
    rev,doc=read(c,i);assert doc['shared']['state']=='Autorizado' and doc['draft']==before['draft']
    assert doc['review_history'][-1]['version']!=old_version
    assert list_tracking(s)[0]['state']=='Autorizado' and list_tracking(c)[0]['state']=='Autorizado'
    assert tracking_matches(list_tracking(s)[0],'Autorizado')
    assert not s._list('piece') and not s._list('tracking_mail') and not s._list('review_digest')

def test_internal_draft_never_disclosed_or_replaced(fixture):
    s,c,i=fixture
    save_tracking(s,'PRIVATE DRAFT','En revisión',None,'PRIVATE STEP','',None,'',i,2)
    draft=deepcopy(read(s,i)[1]['draft'])
    review_tracking(c,i,3,'Autorizar','Visible feedback')
    assert read(s,i)[1]['draft']==draft
    assert list_tracking(s)[0]['state']=='En revisión'
    assert 'PRIVATE' not in str(list_tracking(c))
    assert list_tracking(c)[0]['state']=='Autorizado'

def test_stale_double_click_revocation_and_other_client(fixture):
    s,c,i=fixture
    for bad in (s,Editorial(c.engine,Access('other','cliente',('Other',)),'Other')):
        bad.tracking_actor_check=lambda:True
        with pytest.raises((PermissionError,Conflict)):review_tracking(bad,i,2,'Autorizar')
    c.tracking_actor_check=lambda:False
    with pytest.raises(PermissionError):review_tracking(c,i,2,'Autorizar')
    c.tracking_actor_check=lambda:True
    review_tracking(c,i,2,'Autorizar')
    with pytest.raises(Conflict):review_tracking(c,i,2,'Autorizar')
    assert len(read(c,i)[1]['review_history'])==1

def test_missing_provider_unshared_and_stale_new_share(fixture):
    s,c,i=fixture;del c.tracking_actor_check
    with pytest.raises(PermissionError):review_tracking(c,i,2,'Autorizar')
    c.tracking_actor_check=lambda:True
    other=save_tracking(s,'Private','En revisión',None,'','',None,'')
    with pytest.raises(Conflict):review_tracking(c,other,1,'Autorizar')
    save_tracking(s,'New','En revisión',None,'New','',None,'',i,2);share_tracking(s,i,3)
    with pytest.raises(Conflict):review_tracking(c,i,2,'Autorizar')
    assert not read(c,i)[1].get('review_history')

def test_revoked_inside_transaction_no_history(fixture):
    s,c,i=fixture;calls=[]
    def check():calls.append(1);return len(calls)==1
    c.tracking_actor_check=check
    with pytest.raises(PermissionError):review_tracking(c,i,2,'Autorizar')
    assert read(s,i)[0]==2 and not read(s,i)[1].get('review_history')

def test_staff_cannot_manufacture_authorization(fixture):
    s,c,i=fixture
    with pytest.raises(ValueError):save_tracking(s,'Fake','Autorizado',None,'','',None,'',i,2)

def test_real_tracking_screen_feedback_and_reopen(fixture):
    s,c,i=fixture
    app=AppTest.from_string('''import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
tracking_view(st.session_state.repo,'review',None,False)
''');app.session_state.repo=c;app.session_state['track_detail_review']=i
    with patch('smtplib.SMTP_SSL',side_effect=AssertionError('no mail')):
        app.run();assert not app.exception
        next(b for b in app.button if b.label=='Pedir cambios').click().run()
        assert not app.exception and app.warning and read(c,i)[0]==2
        next(t for t in app.text_area if t.label=='Devolución').set_value('Cambiar color')
        next(b for b in app.button if b.label=='Registrar devolución').click().run()
        assert not app.exception and read(c,i)[1]['shared']['state']=='En revisión'
        assert any('Cambiar color' in t.value for t in app.text)
        next(b for b in app.button if b.label=='Autorizar').click().run()
        assert not app.exception and read(c,i)[1]['shared']['state']=='Autorizado'
        assert not any(b.label=='Autorizar' for b in app.button)
        rev,_=read(s,i);share_tracking(s,i,rev)
        app.run();assert not app.exception and any(b.label=='Autorizar' for b in app.button)
        assert next(t for t in app.text_area if t.label=='Devolución').value==''
        app.session_state.repo=s;app.run();assert not app.exception
        assert any('Cambiar color' in t.value for t in app.text)
        assert not any(b.label=='Autorizar' for b in app.button)

def test_real_host_revalidates_client_account_and_session(fixture):
    import ast
    from pathlib import Path
    from types import SimpleNamespace
    s,c,i=fixture
    # Exact host function, no entrypoint import/bootstrap or real config.
    source=(Path(__file__).resolve().parents[1] / 'app.py').read_text()
    nodes=[n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='editorial_repo']
    assert len(nodes)==1
    users={'client':{'role':'cliente','cliente':'Synthetic'}}
    state={'username':'client','role':'cliente','cliente':'Synthetic'}
    env={'st':SimpleNamespace(session_state=state,error=lambda *_:None),
         'load_users':lambda:users,'editorial_para_cliente':lambda client:True,
         'open_editorial':lambda *args:c,'usar_postgres':lambda:False}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),'host-function','exec'),env)
    assert env['editorial_repo']('Synthetic') is c
    assert c.tracking_actor_check()
    users.clear();assert not c.tracking_actor_check()
    users['client']={'role':'cliente','cliente':'Other'};assert not c.tracking_actor_check()
    users['client']={'role':'cliente','cliente':'Synthetic'}
    state['username']='different';assert not c.tracking_actor_check()
