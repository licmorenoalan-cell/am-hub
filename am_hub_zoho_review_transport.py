"""Transactional Zoho CPaaS/ZeptoMail SMTP only. Ordinary Zoho Mail is denied."""
from email.message import EmailMessage
from email.utils import formataddr
import ssl
import smtplib

SMTP_HOSTS = {'smtp.zeptomail.com'}  # Add other datacenters only after verification.


def send_zoho(payload, key, config, *, post=None, smtp_factory=None):
    from am_hub_review_contact import email
    if config.get('AMHUB_TRACKING_CREDENTIAL_PURPOSE') != 'amhub-exclusive':
        raise ValueError('Falta configurar la credencial exclusiva de AM Hub.')
    sender = email(config.get('AMHUB_TRACKING_MAIL_FROM', ''))
    if sender != 'avisos@amconsultora.ar' or payload['to'] != 'alanmoreno@amconsultora.ar':
        raise ValueError('Sólo está habilitado el destinatario interno de prueba.')
    mode = config.get('AMHUB_TRACKING_TRANSPORT')
    if mode != 'zeptomail-smtp':
        raise ValueError('Zoho Mail ordinario está deshabilitado. Se requiere ZeptoMail transaccional.')
    host = config.get('AMHUB_TRACKING_SMTP_HOST', '')
    if host not in SMTP_HOSTS or config.get('AMHUB_TRACKING_SMTP_PORT', '465') != '465':
        raise ValueError('SMTP requiere host ZeptoMail verificado y TLS implícito en 465.')
    user, password = config.get('AMHUB_TRACKING_SMTP_USER', ''), config.get('AMHUB_TRACKING_SMTP_PASSWORD', '')
    if not user or not password:
        raise ValueError('Falta la credencial exclusiva del remitente institucional.')
    msg = EmailMessage()
    msg['From'] = formataddr(('AM Hub | AM Consultora', sender))
    msg['To'], msg['Subject'] = payload['to'], payload['subject']
    msg['Message-ID'] = '<'+key+'@am-hub.internal>'
    msg.set_content(payload.get('text') or 'Hay una actualización compartida en AM Hub. Abrí la versión HTML para acceder.')
    msg.add_alternative(payload['html'], subtype='html')
    with (smtp_factory or smtplib.SMTP_SSL)(host, 465, context=ssl.create_default_context(), timeout=20) as smtp:
        smtp.login(user, password)
        if smtp.send_message(msg):
            raise RuntimeError('Entrega no confirmada.')
    return key


def check_connection(config, *, smtp_factory=None):
    """Backend-only TLS/AUTH/NOOP check. No MAIL FROM, RCPT TO or DATA; no raw errors."""
    if (config.get('AMHUB_TRACKING_TRANSPORT') != 'zeptomail-smtp'
            or config.get('AMHUB_TRACKING_SMTP_HOST') not in SMTP_HOSTS
            or str(config.get('AMHUB_TRACKING_SMTP_PORT', '465')) != '465'
            or config.get('AMHUB_TRACKING_MAIL_FROM') != 'avisos@amconsultora.ar'
            or config.get('AMHUB_TRACKING_CREDENTIAL_PURPOSE') != 'amhub-exclusive'):
        return 'configuration_required'
    user=config.get('AMHUB_TRACKING_SMTP_USER')
    password=config.get('AMHUB_TRACKING_SMTP_PASSWORD')
    if not user or not password:
        return 'credential_required'
    try:
        with (smtp_factory or smtplib.SMTP_SSL)(config['AMHUB_TRACKING_SMTP_HOST'],465,
                                               context=ssl.create_default_context(),timeout=20) as smtp:
            smtp.login(user,password)
            code,_=smtp.noop()
            return 'authenticated_no_mail_sent' if code==250 else 'connection_not_confirmed'
    except smtplib.SMTPAuthenticationError:
        return 'authentication_rejected'
    except Exception:
        return 'connection_not_confirmed'
