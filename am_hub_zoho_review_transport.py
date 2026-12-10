"""Zoho-only transport. Host configuration; no credentials in client documents."""
from email.message import EmailMessage
from email.utils import formataddr
import re
import ssl
import smtplib

SMTP_HOSTS = {'smtp.zoho.com', 'smtppro.zoho.com', 'smtp.zoho.eu', 'smtppro.zoho.eu',
              'smtp.zoho.in', 'smtppro.zoho.in', 'smtp.zoho.com.au', 'smtppro.zoho.com.au'}
API_ORIGINS = {'https://mail.zoho.com', 'https://mail.zoho.eu', 'https://mail.zoho.in', 'https://mail.zoho.com.au'}


def send_zoho(payload, key, config, *, post=None, smtp_factory=None):
    from am_hub_review_contact import email
    if config.get('AMHUB_TRACKING_CREDENTIAL_PURPOSE') != 'amhub-exclusive':
        raise ValueError('Falta configurar la credencial exclusiva de AM Hub.')
    sender = email(config.get('AMHUB_TRACKING_MAIL_FROM', ''))
    if not sender or payload['to'] != 'contabilidad@amconsultora.ar':
        raise ValueError('Sólo está habilitado el destinatario interno de prueba.')
    mode = config.get('AMHUB_TRACKING_TRANSPORT')
    if mode == 'zoho-api':
        origin = config.get('AMHUB_TRACKING_ZOHO_ORIGIN', '')
        account = config.get('AMHUB_TRACKING_ZOHO_ACCOUNT', '')
        token = config.get('AMHUB_TRACKING_ZOHO_TOKEN', '')
        if origin not in API_ORIGINS or not re.fullmatch(r'[0-9]+', account) or not token:
            raise ValueError('Configuración Zoho API incompleta.')
        if post is None:
            from requests import post
        response = post(origin+'/api/accounts/'+account+'/messages',
                        headers={'Authorization': 'Zoho-oauthtoken '+token},
                        json=dict(fromAddress=sender, toAddress=payload['to'], subject=payload['subject'],
                                  content=payload['html'], mailFormat='html', encoding='UTF-8'),
                        timeout=20, allow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError('Zoho no confirmó el envío; no reintentar automáticamente.')
        result = response.json()
        if result.get('status', {}).get('code') != 200 or not result.get('data', {}).get('messageId'):
            raise RuntimeError('Zoho no devolvió recibo confirmado.')
        return str(result['data']['messageId'])
    if mode != 'zoho-smtp':
        raise ValueError('Seleccioná un transporte institucional Zoho explícito.')
    host = config.get('AMHUB_TRACKING_SMTP_HOST', '')
    if host not in SMTP_HOSTS or config.get('AMHUB_TRACKING_SMTP_PORT', '465') != '465':
        raise ValueError('SMTP requiere host Zoho verificado y TLS implícito en 465.')
    user, password = config.get('AMHUB_TRACKING_SMTP_USER', ''), config.get('AMHUB_TRACKING_SMTP_PASSWORD', '')
    if not user or not password:
        raise ValueError('Falta la credencial exclusiva del remitente institucional.')
    msg = EmailMessage()
    msg['From'] = formataddr(('AM Hub | AM Consultora', sender))
    msg['To'], msg['Subject'] = payload['to'], payload['subject']
    msg['Message-ID'] = '<'+key+'@am-hub.internal>'
    msg.set_content('Hay una actualización compartida en AM Hub. Abrí la versión HTML para acceder.')
    msg.add_alternative(payload['html'], subtype='html')
    with (smtp_factory or smtplib.SMTP_SSL)(host, 465, context=ssl.create_default_context(), timeout=20) as smtp:
        smtp.login(user, password)
        if smtp.send_message(msg):
            raise RuntimeError('Entrega no confirmada.')
    return key
