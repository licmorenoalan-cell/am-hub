from datetime import datetime, timedelta, timezone
from dataclasses import replace
from unittest.mock import patch
import pytest
from sqlalchemy import create_engine
from streamlit.testing.v1 import AppTest
from am_hub_editorial import META, Editorial, Access, Conflict
from am_hub_editorial_tracking_resources import save_tracking, share_tracking
from am_hub_review_digest import prepare, confirm, readonly_preview
from am_hub_review_pilot import CLIENT, ADDRESS, PilotBinding, PilotTransport, configure_pilot, OFF, READY

@pytest.fixture
def pilot(tmp_path):
    e=create_engine('sqlite:///'+str(tmp_path/'synthetic.db'));META.create_all(e)
    r=Editorial(e,Access('synthetic-operator','staff',(CLIENT,)),CLIENT);r.review_actor_check=lambda:True
    sent=[];state={'binding':PilotBinding(r.access.name,'synthetic-authorization',datetime.now(timezone.utc)+timedelta(minutes=10)),'ready':True}
    transport=PilotTransport(lambda p,k:sent.append((p,k)) or k,lambda:state['ready'])
    ids=[]
    for n in (1,2):
        i=save_tracking(r,'Fiction '+str(n),'En revisión',None,'Shared','',None,'Review');share_tracking(r,i,1);ids.append((i,2))
    yield r,sent,state,transport,ids
    e.dispose()

def enable(pilot):
    r,s,state,t,ids=pilot
    from am_hub_tracking_mail import configure_tracking_mail
    assert configure_tracking_mail(r,lambda:{},allow_internal_pilot=True,
        pilot_binding_provider=lambda:state['binding'],pilot_transport=t)==READY
    return r,s,state,t,ids

def test_no_configuration_no_secret_read_or_delivery(pilot):
    r,s,state,t,ids=pilot
    def forbidden():raise AssertionError('provider must not run')
    assert configure_pilot(r,forbidden,t)==OFF
    for provider,transport in ((None,t),(lambda:state['binding'],None),(lambda:dict(verified=True),t)):
        assert configure_pilot(r,provider,transport,enabled=True)==OFF
        with pytest.raises(PermissionError):prepare(r,ids)
    assert len(readonly_preview(r,ids)['cards'])==2 and not s

@pytest.mark.parametrize('field',['actor','expires','revoked','transport','client'])
def test_revalidation_denies_before_claim(pilot,field):
    r,s,state,t,ids=enable(pilot);token,_=prepare(r,ids)
    if field=='actor':state['binding']=replace(state['binding'],actor='impostor')
    elif field=='expires':state['binding']=replace(state['binding'],expires_at=datetime.now(timezone.utc)-timedelta(seconds=1))
    elif field=='revoked':r.review_actor_check=lambda:False
    elif field=='transport':state['ready']=False
    else:r.client='Other'
    with pytest.raises(PermissionError):confirm(r,token)
    assert not s and not r._list('digest_mark')

def test_shared_drift_and_private_content(pilot):
    r,s,state,t,ids=enable(pilot);token,p=prepare(r,ids)
    with r.engine.begin() as c:
        rev,d=r._read(c,'tracking',ids[0][0]);d['shared']['title']='New shared';d['draft']['step']='PRIVATE';r._save(c,'tracking',ids[0][0],rev,d)
    with pytest.raises(Conflict):confirm(r,token)
    ids[0]=(ids[0][0],3);_,new=prepare(r,ids)
    assert 'New shared' in new['text'] and 'PRIVATE' not in new['text'] and not s

def test_no_client_contact_lookup_or_external_recipient(pilot):
    r,s,state,t,ids=enable(pilot)
    with patch('am_hub_review_contact.resolve_contact',side_effect=AssertionError('no client contact')):
        token,p=prepare(r,ids)
        assert p['to']==ADDRESS and 'Hola Alan,' in p['html']
        for address in ('other@example.test','alanmoreno@amconsultora.ar,other@example.test'):
            with pytest.raises(PermissionError):r.tracking_mail.sender(dict(p,to=address),token)
        assert confirm(r,token)=='sent' and confirm(r,token)=='sent' and len(s)==1
    assert not r._list('review_contact')

def test_normal_tracking_screen_exact_confirmation(pilot):
    r,s,state,t,ids=enable(pilot)
    app=AppTest.from_string('''import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
tracking_view(st.session_state.repo,'pilot',None,False)
''');app.session_state.repo=r;app.session_state['track_detail_pilot']=ids[0][0]
    with patch('smtplib.SMTP_SSL',side_effect=AssertionError('network forbidden')):
        app.run();assert not app.exception
        for box in app.checkbox:
            if box.label.startswith('Fiction'):box.check()
        next(b for b in app.button if b.label=='Preparar vista previa').click().run()
        assert not s and not app.exception
        assert next(b for b in app.button if b.label=='Enviar resumen de revisión').disabled
        next(b for b in app.checkbox if b.label=='Confirmo enviar exactamente este resumen').check()
        next(b for b in app.button if b.label=='Enviar resumen de revisión').click().run()
        assert not app.exception and len(s)==1 and s[0][0]['to']==ADDRESS and len(s[0][0]['cards'])==2
        app.run();assert not app.exception and len(s)==1


def test_host_default_does_not_activate_pilot_or_read_config(pilot):
    from am_hub_tracking_mail import configure_tracking_mail
    r,s,state,t,ids=pilot
    def forbidden():raise AssertionError("No secret/provider access")
    configure_tracking_mail(r,forbidden,forbidden,pilot_binding_provider=forbidden,pilot_transport=t)
    assert r.tracking_mail is None and not s
    with pytest.raises(PermissionError):prepare(r,ids)
