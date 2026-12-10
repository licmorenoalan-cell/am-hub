import pytest
from am_hub_zoho_review_transport import send_zoho


def config():
    return {'AMHUB_TRACKING_CREDENTIAL_PURPOSE':'amhub-exclusive','AMHUB_TRACKING_MAIL_FROM':'hub@example.test',
            'AMHUB_TRACKING_TRANSPORT':'zoho-api','AMHUB_TRACKING_ZOHO_ORIGIN':'https://mail.zoho.com',
            'AMHUB_TRACKING_ZOHO_ACCOUNT':'123','AMHUB_TRACKING_ZOHO_TOKEN':'synthetic-token'}


def payload():
    return dict(to='contabilidad@amconsultora.ar',subject='Synthetic',html='<p>Test</p>')


def test_api_exact_endpoint_no_redirects_or_retries():
    calls=[]
    class Response:
        status_code=200
        def json(self):return {'status':{'code':200},'data':{'messageId':'synthetic-receipt'}}
    def post(*a,**k):calls.append((a,k));return Response()
    assert send_zoho(payload(),'key',config(),post=post)=='synthetic-receipt'
    assert len(calls)==1 and calls[0][0][0]=='https://mail.zoho.com/api/accounts/123/messages'
    assert calls[0][1]['allow_redirects'] is False
    def lost(*a,**k):raise TimeoutError('synthetic')
    with pytest.raises(TimeoutError):send_zoho(payload(),'key',config(),post=lost)


def test_denies_external_wrong_origin_missing_exclusive():
    for change in ({'AMHUB_TRACKING_CREDENTIAL_PURPOSE':''},{'AMHUB_TRACKING_ZOHO_ORIGIN':'https://evil.example.test'}):
        with pytest.raises(ValueError):send_zoho(payload(),'key',dict(config(),**change),post=lambda *a,**k:pytest.fail('network'))
    with pytest.raises(ValueError):send_zoho(dict(payload(),to='client@example.test'),'key',config(),post=lambda *a,**k:pytest.fail('network'))


def test_smtp_display_name_and_tls():
    calls=[]
    class SMTP:
        def __init__(self,host,port,**kwargs):
            assert host=='smtppro.zoho.com' and port==465 and kwargs['context'].check_hostname
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def login(self,user,password):assert user=='hub@example.test' and password=='synthetic'
        def send_message(self,msg):calls.append(msg);return {}
    c=dict(config(),AMHUB_TRACKING_TRANSPORT='zoho-smtp',AMHUB_TRACKING_SMTP_HOST='smtppro.zoho.com',
           AMHUB_TRACKING_SMTP_USER='hub@example.test',AMHUB_TRACKING_SMTP_PASSWORD='synthetic')
    assert send_zoho(payload(),'stable-key',c,smtp_factory=SMTP)=='stable-key'
    assert str(calls[0]['From'])=='AM Hub | AM Consultora <hub@example.test>'
