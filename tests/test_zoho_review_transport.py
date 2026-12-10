import pytest
from am_hub_zoho_review_transport import send_zoho


def config():
    return {'AMHUB_TRACKING_CREDENTIAL_PURPOSE':'amhub-exclusive','AMHUB_TRACKING_MAIL_FROM':'avisos@amconsultora.ar',
            'AMHUB_TRACKING_TRANSPORT':'zeptomail-smtp','AMHUB_TRACKING_SMTP_HOST':'smtp.zeptomail.com',
            'AMHUB_TRACKING_SMTP_USER':'synthetic-user','AMHUB_TRACKING_SMTP_PASSWORD':'synthetic-only'}


def payload():
    return dict(to='contabilidad@amconsultora.ar',subject='Synthetic',html='<p>Test</p>')


@pytest.mark.parametrize('change',[
    {'AMHUB_TRACKING_TRANSPORT':'zoho-api'}, {'AMHUB_TRACKING_TRANSPORT':'zoho-smtp'},
    {'AMHUB_TRACKING_TRANSPORT':''}, {'AMHUB_TRACKING_SMTP_HOST':'smtp.zoho.com'},
    {'AMHUB_TRACKING_SMTP_HOST':'smtppro.zoho.com'}, {'AMHUB_TRACKING_SMTP_HOST':'evil.example.test'},
    {'AMHUB_TRACKING_MAIL_FROM':'personal@example.test'}, {'AMHUB_TRACKING_CREDENTIAL_PURPOSE':''},
    {'AMHUB_TRACKING_SMTP_PORT':'25'}, {'AMHUB_TRACKING_SMTP_PASSWORD':''}])
def test_denied_before_network(change):
    with pytest.raises(ValueError):
        send_zoho(payload(),'key',dict(config(),**change),
                  post=lambda *a,**k:pytest.fail('HTTP forbidden'),
                  smtp_factory=lambda *a,**k:pytest.fail('SMTP forbidden'))


def test_external_recipient_denied():
    with pytest.raises(ValueError):
        send_zoho(dict(payload(),to='client@example.test'),'key',config(),
                  smtp_factory=lambda *a,**k:pytest.fail('SMTP forbidden'))


def test_smtp_display_name_and_tls():
    calls=[]
    class SMTP:
        def __init__(self,host,port,**kwargs):
            assert host=='smtp.zeptomail.com' and port==465 and kwargs['context'].check_hostname
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def login(self,user,password):assert user=='synthetic-user' and password=='synthetic-only'
        def send_message(self,msg):calls.append(msg);return {}
    assert send_zoho(payload(),'stable-key',config(),smtp_factory=SMTP)=='stable-key'
    assert str(calls[0]['From'])=='AM Hub | AM Consultora <avisos@amconsultora.ar>'
    assert str(calls[0]['To'])=='contabilidad@amconsultora.ar'


def test_no_retry_on_lost_response():
    calls=[]
    def failed(*a,**k):calls.append(1);raise TimeoutError('synthetic')
    with pytest.raises(TimeoutError):send_zoho(payload(),'key',config(),smtp_factory=failed)
    assert calls==[1]
