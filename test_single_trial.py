from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
import pytest
import single_trial as m

CFG=dict(private_preview_ready=True,smtp_user='fake',smtp_password='fake-only')
def reservation(r):
    return dict(trial=m.TRIAL,state='reserved',instance=r.instance,body_sha256=m.BODY_HASH,
                expires_at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat())

class SMTP:
    calls=[]
    def __init__(self,host,port,context,timeout):assert host=='smtp.zeptomail.com' and port==465 and context.check_hostname
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def login(self,u,p):assert (u,p)==('fake','fake-only')
    def send_message(self,msg,from_addr,to_addrs):
        assert from_addr=='avisos@amconsultora.ar' and to_addrs==[m.TO]
        assert msg['To']==m.TO and not msg['Cc'] and not msg['Bcc']
        assert msg['Subject']==m.SUBJECT and msg['Message-ID']==m.MESSAGE_ID
        assert msg.get_body(preferencelist=('html',)).get_content().rstrip('\n')==m.approved_body()
        self.calls.append(msg['Message-ID']);return {}

@pytest.fixture(autouse=True)
def isolate():
    SMTP.calls=[]
    with patch('single_trial.read_gate',return_value=None):yield

def test_double_click_and_restart_cannot_reuse_durable_reservation():
    r=m.Runtime();gate=reservation(r)
    with ThreadPoolExecutor(4) as pool:
        results=list(pool.map(lambda _:r.execute(CFG,lambda:gate,SMTP),range(4)))
    assert results==['smtp_accepted']*4 and len(SMTP.calls)==1
    restarted=m.Runtime()
    assert restarted.execute(CFG,lambda:gate,SMTP)=='not_reserved_for_this_instance'
    assert len(SMTP.calls)==1

def test_uncertain_consumed_forever_and_new_instance_denied():
    r=m.Runtime();gate=reservation(r)
    class Lost(SMTP):
        def send_message(self,*a,**k):super().send_message(*a,**k);raise TimeoutError()
    assert r.execute(CFG,lambda:gate,Lost)=='attempt_recorded_outcome_unknown'
    assert r.execute(CFG,lambda:gate,SMTP)=='attempt_recorded_outcome_unknown'
    assert m.Runtime().execute(CFG,lambda:gate,SMTP)=='not_reserved_for_this_instance'
    assert len(SMTP.calls)==1

@pytest.mark.parametrize('field,value',[('state','pending'),('instance','other'),('trial','other'),('body_sha256','wrong'),('expires_at','2000-01-01T00:00:00+00:00')])
def test_invalid_gate_no_transport(field,value):
    r=m.Runtime();gate=reservation(r);gate[field]=value
    assert r.execute(CFG,lambda:gate,SMTP)=='not_reserved_for_this_instance'
    assert not SMTP.calls

def test_revalidation_and_entrypoint_captured_only():
    r=m.Runtime();gate=reservation(r)
    at=AppTest.from_string('''import streamlit as st
from single_trial import render
render(st,st.session_state.config,st.session_state.runtime,lambda:st.session_state.gate)
''')
    at.session_state.config=CFG;at.session_state.runtime=r;at.session_state.gate=gate
    with patch('single_trial.smtplib.SMTP_SSL',SMTP):
        at.run();assert not at.exception and not SMTP.calls
        at.checkbox[0].check().run();at.button[0].click().run()
        assert not at.exception and len(SMTP.calls)==1
        at.run();assert not at.exception and at.button[0].disabled and len(SMTP.calls)==1

def test_full_entrypoint_remains_disabled_without_reservation():
    at=AppTest.from_file('connection_preview.py');at.secrets['connection_preview']=CFG
    with patch('single_trial.smtplib.SMTP_SSL',side_effect=AssertionError('No real transport')):
        at.run();assert not at.exception
        next(c for c in at.checkbox if c.label.startswith('Confirmo el único')).check().run()
        assert next(b for b in at.button if b.label=='Enviar una única prueba interna').disabled

def test_missing_credential_no_attempt():
    r=m.Runtime();gate=reservation(r)
    assert r.execute({},lambda:gate,SMTP)=='credential_unavailable'
    assert not r.consumed and not SMTP.calls
