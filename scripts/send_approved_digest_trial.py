"""One approved synthetic digest; hidden terminal credential input, never logs secrets."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json,hashlib,getpass,os
from datetime import datetime,timezone
from sqlalchemy import create_engine
from am_hub_editorial import Editorial,Access
from am_hub_review_contact import resolve_contact
from am_hub_review_digest import prepare,confirm,build
from am_hub_tracking_mail import MailPolicy
from am_hub_zoho_review_transport import send_zoho

ROOT=Path('/tmp/amhub-digest-20261210')
APPROVED='5513b64e96b30d1d4d97499e0fe9ff0ba4bee75c98299c553ef877bbe1ce055f'
IDS=[('trk-'+str(n).zfill(32),2) for n in (1,2)]

def trial():
    if ROOT.resolve().parent!=Path('/tmp').resolve() or not (ROOT/'SYNTHETIC_ONLY').is_file() or not (ROOT/'trial.sqlite').is_file():
        raise RuntimeError('Missing synthetic fixture')
    e=create_engine('sqlite:///'+str(ROOT/'trial.sqlite'))
    r=Editorial(e,Access('internal-test','staff',('Cliente ficticio',)),'Cliente ficticio')
    users=lambda:{'recipient-test':dict(role='cliente',cliente=r.client)}
    bindings={'recipient-test':'alanmoreno@amconsultora.ar'}
    config={'AMHUB_TRACKING_CREDENTIAL_PURPOSE':'amhub-exclusive',
            'AMHUB_TRACKING_MAIL_FROM':'avisos@amconsultora.ar',
            'AMHUB_TRACKING_TRANSPORT':'zeptomail-smtp',
            'AMHUB_TRACKING_SMTP_HOST':'smtp.zeptomail.com','AMHUB_TRACKING_SMTP_PORT':'465'}
    r.tracking_mail=MailPolicy(lambda c,cl:resolve_contact(r,c,users,bindings),
                              lambda p,k:send_zoho(p,k,config),'https://amconsultora.streamlit.app',
                              frozenset({'alanmoreno@amconsultora.ar'}),True)
    r.review_actor_check=lambda:True  # isolated fixture, NOT a production identity mapping
    with e.connect() as c:
        p=build(r,c,IDS)
    if (hashlib.sha256(p['html'].encode()).hexdigest()!=APPROVED or p['subject']!='AM Hub: resumen de revisión'
        or p['sender']!='AM Hub | AM Consultora <avisos@amconsultora.ar>' or p['to']!='alanmoreno@amconsultora.ar'):
        raise RuntimeError('Approved content mismatch')
    return r,config


def main():
    if '--check' not in sys.argv:
        print('ENVÍO SUSPENDIDO: existe una prueba externa incierta. Sólo se permite comprobar conexión, sin correo.')
        return
    r,config=trial()
    attempt=ROOT/'approved-real-attempt.json'
    if attempt.exists():
        print('BLOQUEADO: ya existe un intento; revisar resultado, no reenviar.')
        return
    if '--check' in sys.argv:
        print('Preflight correcto: 2 tarjetas ficticias, contenido aprobado exacto, cero envíos.');return
    if not sys.stdin.isatty():raise RuntimeError('Hidden interactive terminal required')
    print('Prueba única aprobada: avisos@amconsultora.ar → alanmoreno@amconsultora.ar')
    print('Canal Zoho CPaaS AM-Hub 67a3f6b88f214c73. No usar contraseña del buzón.')
    print('Al ingresar la credencial SMTP se ejecutará UNA VEZ el resumen aprobado.')
    try:
        config['AMHUB_TRACKING_SMTP_USER']=getpass.getpass('Usuario SMTP del canal (entrada oculta): ')
        config['AMHUB_TRACKING_SMTP_PASSWORD']=getpass.getpass('Credencial SMTP del canal (entrada oculta): ')
        if not config['AMHUB_TRACKING_SMTP_USER'] or not config['AMHUB_TRACKING_SMTP_PASSWORD']:
            print('NO ENVIADO: credencial vacía.');return
        token,payload=prepare(r,IDS)
        record=dict(status='started',confirmation=token,at=datetime.now(timezone.utc).isoformat())
        fd=os.open(str(attempt),os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'w') as f:json.dump(record,f)
        status=confirm(r,token)
        record.update(status=status,finished_at=datetime.now(timezone.utc).isoformat(),message_id='<'+token+'@am-hub.internal>')
        attempt.write_text(json.dumps(record))
        print('ACEPTADO POR SMTP; recepción pendiente.' if status=='sent' else 'RESULTADO INCIERTO: no reenviar.')
        print('ID:',record['message_id'])
    except Exception:
        print('Operación detenida. No se muestran detalles ni credenciales. Revisar registro antes de reintentar.')
    finally:
        config.clear();r.engine.dispose()

if __name__=='__main__':main()
