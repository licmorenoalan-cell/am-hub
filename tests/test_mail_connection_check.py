from am_hub_zoho_review_transport import check_connection
import smtplib

def config():
    return dict(AMHUB_TRACKING_TRANSPORT='zeptomail-smtp',AMHUB_TRACKING_SMTP_HOST='smtp.zeptomail.com',
                AMHUB_TRACKING_MAIL_FROM='avisos@amconsultora.ar',AMHUB_TRACKING_CREDENTIAL_PURPOSE='amhub-exclusive',
                AMHUB_TRACKING_SMTP_USER='synthetic',AMHUB_TRACKING_SMTP_PASSWORD='synthetic-secret')

def test_auth_without_sending():
    calls=[]
    class SMTP:
        def __init__(self,host,port,**kw):assert port==465 and kw['context'].check_hostname
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def login(self,*a):calls.append('AUTH')
        def noop(self):calls.append('NOOP');return 250,b'OK'
        def send_message(self,*a):raise AssertionError('No sending')
    assert check_connection(config(),smtp_factory=SMTP)=='authenticated_no_mail_sent'
    assert calls==['AUTH','NOOP']

def test_missing_credentials_and_error_redaction():
    c=config();c.pop('AMHUB_TRACKING_SMTP_PASSWORD')
    assert check_connection(c,smtp_factory=lambda *a,**k:None)=='credential_required'
    def reject(*a,**k):raise smtplib.SMTPAuthenticationError(535,b'synthetic-secret')
    assert check_connection(config(),smtp_factory=reject)=='authentication_rejected'
    c=config();c['AMHUB_TRACKING_SMTP_HOST']='smtp.zoho.com'
    assert check_connection(c,smtp_factory=reject)=='configuration_required'
