from copy import deepcopy
from unittest.mock import patch
import pytest
from test_review_digest import setup
from am_hub_review_contact import save_contact
from am_hub_review_mail_config import configure, OFF, INCOMPLETE, READY
from am_hub_review_digest import prepare, confirm

CONFIG = dict(mode='internal-test', clients_enabled=False, portal_url='https://amconsultora.streamlit.app',
              recipients={'test-client':'alanmoreno@amconsultora.ar'}, smtp_user='synthetic', smtp_password='synthetic-only')

@pytest.mark.parametrize('value', [{}, {'mode':'production'}, {**CONFIG,'clients_enabled':True}, {**CONFIG,'smtp_password':''},
                                  {**CONFIG,'recipients':{'test-client':'client@example.test'}}])
def test_missing_invalid_or_external_disabled_share_works(setup,value):
    from am_hub_editorial_tracking_resources import save_tracking, share_tracking
    r,s,a,ids=setup
    with patch('smtplib.SMTP_SSL',side_effect=AssertionError('network forbidden')) as network:
        assert configure(r,lambda:{},lambda:value,allow_internal_delivery=True) in (OFF,INCOMPLETE)
        with pytest.raises(PermissionError):prepare(r,ids)
        i=save_tracking(r,'Ficticia','En revisión',None,'Visible','',None,'Revisar')
        share_tracking(r,i,1,notify=True)
        assert not r._list('review_digest') and not r._list('tracking_mail')
        network.assert_not_called()

def test_provider_failure_is_redacted_and_nonfatal(setup):
    r,*_=setup
    def broken():raise RuntimeError('DO NOT DISPLAY')
    assert configure(r,lambda:{},broken,allow_internal_delivery=True)==INCOMPLETE
    assert r.tracking_mail is None

def configured(r):
    users={'test-client':dict(role='cliente',cliente=r.client)}
    save_contact(r,'alanmoreno@amconsultora.ar','test-client',0,lambda:users)
    config=deepcopy(CONFIG)
    assert configure(r,lambda:users,lambda:config,allow_internal_delivery=True)==READY
    return config

def test_revoke_before_claim_no_false_attempt(setup):
    r,s,a,ids=setup;config=configured(r)
    t,_=prepare(r,ids);config['smtp_password']=''
    with pytest.raises(PermissionError):confirm(r,t)
    assert not r._list('digest_mark') and r._list('review_digest')[0][2]['status']=='preview'

def test_normal_tracking_entrypoint_uses_secure_config_and_transport(setup):
    from streamlit.testing.v1 import AppTest
    r,s,a,ids=setup;configured(r)
    calls=[]
    class SMTP:
        def __init__(self,host,port,context,timeout):
            assert host=='smtp.zeptomail.com' and port==465 and context.check_hostname
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def login(self,u,p):assert (u,p)==('synthetic','synthetic-only')
        def send_message(self,m):calls.append(m);return {}
    app=AppTest.from_string("""import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
tracking_view(st.session_state.repo,'configured',None,False)
""")
    app.session_state.repo=r;app.session_state['track_detail_configured']=ids[0][0]
    with patch('smtplib.SMTP_SSL',SMTP):
        app.run();assert not app.exception and not calls
        for c in app.checkbox:
            if c.label.startswith('Tarjeta ficticia'):c.check()
        next(b for b in app.button if b.label=='Preparar vista previa').click().run()
        assert not app.exception and not calls
        next(c for c in app.checkbox if c.label=='Confirmo enviar exactamente este resumen').check()
        next(b for b in app.button if b.label=='Enviar resumen de revisión').click().run()
        assert not app.exception and len(calls)==1
        app.run();assert not app.exception and len(calls)==1
        assert calls[0]['To']=='alanmoreno@amconsultora.ar'
        assert calls[0].get_body(preferencelist=('html',)).get_content().count('Ver y responder en AM Hub')==1

        plain=calls[0].get_body(preferencelist=('plain',)).get_content()
        assert 'Tarjeta ficticia 1' in plain and 'Tarjeta ficticia 2' in plain
        assert 'En revisión' not in plain and 'Actualización de prueba' not in plain


def test_production_release_gate_does_not_read_secrets(setup):
    r,*_=setup
    def forbidden():raise AssertionError('must not read configured credentials')
    assert configure(r,lambda:{},forbidden)==OFF
    assert r.tracking_mail is None


def test_actual_host_factory_stays_off_and_client_has_no_controls(setup):
    from am_hub_tracking_mail import configure_tracking_mail
    from am_hub_editorial import Editorial,Access
    from streamlit.testing.v1 import AppTest
    r,s,a,ids=setup
    def forbidden():raise AssertionError('must not read SMTP configuration')
    assert configure_tracking_mail(r,lambda:{},forbidden)==OFF
    client=Editorial(r.engine,Access('test-client','cliente',(r.client,)),r.client)
    app=AppTest.from_string('''import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
tracking_view(st.session_state.repo,'client-gate',None,False)
''')
    app.session_state.repo=client;app.session_state['track_detail_client-gate']=ids[0][0]
    with patch('smtplib.SMTP_SSL',side_effect=AssertionError('no transport')) as smtp:
        app.run();assert not app.exception
        assert not any('resumen' in b.label.lower() for b in app.button)
        assert not any('resumen' in e.label.lower() for e in app.expander)
        smtp.assert_not_called()
