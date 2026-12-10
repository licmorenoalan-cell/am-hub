"""Isolated CPaaS authentication probe. Deliberately has no mail delivery API."""
import smtplib
import ssl

HOST = 'smtp.zeptomail.com'
PORT = 465
SENDER = 'avisos@amconsultora.ar'


def readiness(config):
    if config.get('private_preview_ready') is not True:
        return 'disabled'
    if not isinstance(config.get('smtp_user'), str) or not config['smtp_user'].strip():
        return 'credential_required'
    if not isinstance(config.get('smtp_password'), str) or not config['smtp_password']:
        return 'credential_required'
    return 'ready'


def check(config, *, smtp_factory=None):
    """Only TLS, AUTH, NOOP and QUIT; no envelope, recipients, body or raw errors."""
    status = readiness(config)
    if status != 'ready':
        return status
    try:
        with (smtp_factory or smtplib.SMTP_SSL)(
            HOST, PORT, context=ssl.create_default_context(), timeout=15
        ) as smtp:
            smtp.login(config['smtp_user'], config['smtp_password'])
            code, _ = smtp.noop()
            return 'authenticated_no_mail_sent' if code == 250 else 'connection_not_confirmed'
    except smtplib.SMTPAuthenticationError:
        return 'authentication_rejected'
    except Exception:
        return 'connection_not_confirmed'
