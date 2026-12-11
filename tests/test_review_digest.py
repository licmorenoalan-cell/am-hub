from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import create_engine
from am_hub_editorial import META, Editorial, Access, Conflict
from am_hub_editorial_tracking_resources import save_tracking,share_tracking
from am_hub_tracking_mail import MailPolicy,Recipient
from am_hub_review_digest import prepare,confirm,choices

@pytest.fixture
def setup(tmp_path):
    from review_pg_fixture import isolated_engine
    e=isolated_engine(tmp_path);META.create_all(e)
    r=Editorial(e,Access('internal-test','staff',('Cliente ficticio',)),'Cliente ficticio')
    sent=[];allowed=[Recipient('test-client','alanmoreno@amconsultora.ar',r.client,True,True)]
    r.tracking_mail=MailPolicy(lambda c,cl:allowed,lambda m,k:sent.append((m,k)) or k,
                              'https://amconsultora.streamlit.app',frozenset({'alanmoreno@amconsultora.ar'}),True)
    r.review_actor_check=lambda:True
    ids=[]
    for n in (1,2):
        i=save_tracking(r,f'Tarjeta ficticia {n}','En revisión',None,f'Actualización de prueba {n}.','',None,'Revisar y responder en AM Hub.')
        share_tracking(r,i,1);ids.append((i,2))
    return r,sent,allowed,ids


def test_exact_two_card_mail_single_confirmation(setup):
    r,s,a,ids=setup;t,p=prepare(r,ids)
    assert not s and p['html'].count('Ver y responder en AM Hub')==1
    assert confirm(r,t)=='sent' and confirm(r,t)=='sent' and len(s)==1
    other,_=prepare(r,ids)
    with pytest.raises(Conflict):confirm(r,other)
    assert all(row[3]=='sent' for row in choices(r))


def test_content_change_revocation_cross_client_and_actor(setup):
    r,s,a,ids=setup;t,p=prepare(r,ids)
    other=Editorial(r.engine,Access('other','staff',('Other',)),'Other')
    other.tracking_mail=r.tracking_mail;other.review_actor_check=lambda:True
    with pytest.raises(PermissionError):confirm(other,t)
    r.review_actor_check=lambda:False
    with pytest.raises(PermissionError):confirm(r,t)
    r.review_actor_check=lambda:True
    a.clear()
    with pytest.raises(PermissionError):confirm(r,t)
    a.append(Recipient('test-client','alanmoreno@amconsultora.ar',r.client,True,True))
    save_tracking(r,'Changed','En revisión',None,'New','',None,'Review',ids[0][0],2)
    with pytest.raises(Conflict):confirm(r,t)
    assert not s


def test_uncertain_and_race_no_resend(setup):
    r,s,a,ids=setup
    def lose(m,k):s.append(k);raise TimeoutError()
    r.tracking_mail=replace(r.tracking_mail,sender=lose)
    t,_=prepare(r,ids)
    def call():
        try:return confirm(r,t)
        except Exception:return 'conflict'
    with ThreadPoolExecutor(2) as pool:list(pool.map(lambda _:call(),range(2)))
    assert len(s)==1 and confirm(r,t)=='uncertain'


def test_draft_edit_does_not_create_new_notifiable_shared_version(setup):
    r,s,a,ids=setup;t,_=prepare(r,ids);confirm(r,t)
    save_tracking(r,'Draft only','En revisión',None,'Private new text','',None,'Review',ids[0][0],2)
    assert all(row[3]=='sent' for row in choices(r))


def test_real_tracking_ui_preview_and_capture(setup):
    from streamlit.testing.v1 import AppTest
    r,s,a,ids=setup
    app=AppTest.from_string('''import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
tracking_view(st.session_state.repo,'trial',None,False)
''');app.session_state.repo=r;app.session_state['track_detail_trial']=ids[0][0];app.run();assert not app.exception
    for c in app.checkbox:
        if c.label.startswith('Tarjeta ficticia'):c.check()
    next(b for b in app.button if b.label=='Preparar vista previa').click().run()
    assert not app.exception and not s
    next(c for c in app.checkbox if c.label=='Confirmo enviar exactamente este resumen').check()
    next(b for b in app.button if b.label=='Enviar resumen de revisión').click().run()
    assert not app.exception and len(s)==1
    app.run();assert not app.exception and len(s)==1


def test_expiration_no_provider_and_private_draft_not_in_preview(setup):
    from datetime import timedelta
    from am_hub_editorial import now
    r,s,a,ids=setup
    with r.engine.begin() as c:
        v,d=r._read(c,'tracking',ids[0][0]);d['draft']['step']='PRIVATE DRAFT';d['private_notes']='PRIVATE NOTE'
        r._save(c,'tracking',ids[0][0],v,d)
    ids[0]=(ids[0][0],3)
    t,p=prepare(r,ids)
    assert 'PRIVATE' not in p['html']
    with r.engine.begin() as c:
        v,d=r._read(c,'review_digest',t);d['expires']=(now()-timedelta(seconds=1)).isoformat();r._save(c,'review_digest',t,v,d)
    with pytest.raises(PermissionError):confirm(r,t)
    assert not s
    del r.review_actor_check
    with pytest.raises(PermissionError):prepare(r,ids)


def test_two_previews_racing_same_shared_versions(setup):
    r,s,a,ids=setup;t1,_=prepare(r,ids);t2,_=prepare(r,ids)
    def call(t):
        try:return confirm(r,t)
        except Exception:return 'conflict'
    with ThreadPoolExecutor(2) as pool:list(pool.map(call,[t1,t2]))
    assert len(s)==1
