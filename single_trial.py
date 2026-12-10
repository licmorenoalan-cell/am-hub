"""One fixed synthetic mail. Durable host reservation + process-bound consume gate."""
import json
import secrets
import threading
import ssl
import smtplib
from pathlib import Path
from hashlib import sha256
from datetime import datetime, timezone
from email.message import EmailMessage
from urllib.request import urlopen, Request
from connection_check import readiness

TRIAL = 'review-digest-20261210-once'
BODY_HASH = '5513b64e96b30d1d4d97499e0fe9ff0ba4bee75c98299c553ef877bbe1ce055f'
GATE_URL = 'https://raw.githubusercontent.com/licmorenoalan-cell/am-hub/mail-trial-control/trial.json'
MESSAGE_ID = '<review-digest-20261210-once@amconsultora.ar>'
FROM = 'AM Hub | AM Consultora <avisos@amconsultora.ar>'
TO = 'alanmoreno@amconsultora.ar'
SUBJECT = 'AM Hub: resumen de revisión'


def approved_body():
    body = Path(__file__).with_name('approved_body.html').read_text()
    if sha256(body.encode()).hexdigest() != BODY_HASH:
        raise ValueError('Contenido no aprobado')
    return body


def read_gate():
    # Fixed public metadata only; no secret, recipient/body or caller URL is transmitted.
    try:
        req = Request(GATE_URL, headers={'Cache-Control':'no-cache'})
        with urlopen(req, timeout=10) as response:
            if response.url != GATE_URL:
                return None
            return json.loads(response.read(4097))
    except Exception:
        return None


class Runtime:
    def __init__(self):
        self.instance = secrets.token_hex(24)  # non-secret instance identity, never a credential
        self.lock = threading.Lock()
        self.consumed = False
        self.result = None

    def allowed(self, gate, at=None):
        try:
            expiry=datetime.fromisoformat(gate['expires_at'])
            at=at or datetime.now(timezone.utc)
            return (gate['trial']==TRIAL and gate['state']=='reserved'
                and gate['instance']==self.instance and gate['body_sha256']==BODY_HASH
                and expiry.tzinfo is not None and 0 < (expiry-at).total_seconds() <= 900)
        except Exception:
            return False

    def execute(self, config, gate_provider=read_gate, smtp_factory=None):
        # Serialize all sessions/double clicks in this process. A restart generates a
        # different instance and cannot use the old durable GitHub reservation.
        with self.lock:
            if self.consumed:
                return self.result or 'attempt_recorded_outcome_unknown'
            if not self.allowed(gate_provider()):
                return 'not_reserved_for_this_instance'
            if readiness(config) != 'ready':
                return 'credential_unavailable'
            body=approved_body()
            self.consumed=True  # BEFORE any transport attempt, no rollback/retry
            self.result='attempt_recorded_outcome_unknown'
            msg=EmailMessage()
            msg['From']=FROM;msg['To']=TO;msg['Subject']=SUBJECT;msg['Message-ID']=MESSAGE_ID
            msg.set_content('Hay una actualización compartida en AM Hub. Abrí la versión HTML para acceder.')
            msg.add_alternative(body,subtype='html')
            try:
                with (smtp_factory or smtplib.SMTP_SSL)('smtp.zeptomail.com',465,
                     context=ssl.create_default_context(),timeout=20) as smtp:
                    smtp.login(config['smtp_user'],config['smtp_password'])
                    refused=smtp.send_message(msg,from_addr='avisos@amconsultora.ar',to_addrs=[TO])
                self.result='smtp_accepted' if not refused else 'attempt_recorded_outcome_unknown'
            except Exception:
                self.result='attempt_recorded_outcome_unknown'
            return self.result


def render(st, config, runtime, gate_provider=None):
    gate_provider = gate_provider or read_gate
    st.subheader('Prueba única del resumen')
    st.caption('Dos tarjetas ficticias. No modifica AM Hub ni habilita envíos a clientes.')
    st.text('De: '+FROM+'\nPara: '+TO+'\nAsunto: '+SUBJECT)
    st.markdown(approved_body(),unsafe_allow_html=True)
    st.warning('Los enlaces identifican tarjetas ficticias; no prueban acceso a tarjetas productivas.')
    st.code('Prueba: '+TRIAL+'\nInstancia: '+runtime.instance+'\nSHA-256: '+BODY_HASH)
    gate=gate_provider()
    if not runtime.allowed(gate):
        st.info('Sin reserva para esta instancia. El root debe reservar el único intento; no recrear la reserva tras reinicio o resultado incierto.')
    accepted=st.checkbox('Confirmo el único envío de este contenido exacto')
    if st.button('Enviar una única prueba interna',disabled=not accepted or runtime.consumed or not runtime.allowed(gate) or readiness(config)!='ready'):
        runtime.execute(config,gate_provider)
    if runtime.consumed:
        st.write('Intento bloqueado para reenvío. ID de mensaje: '+MESSAGE_ID)
        st.write('Aceptado por SMTP; entrega pendiente de comprobar.' if runtime.result=='smtp_accepted' else 'Resultado no confirmado. No reintentar.')
