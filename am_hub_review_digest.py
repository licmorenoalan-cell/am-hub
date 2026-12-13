"""Manual, exact-preview review digest. No background or historical queue processing."""
import json
from datetime import timedelta, datetime
from hashlib import sha256
from uuid import uuid4
from html import escape
from urllib.parse import urlsplit, urlencode
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from am_hub_editorial import DOCS, Conflict, now
from am_hub_tracking_mail import MailPolicy, recipients, recipient_details, message
from am_hub_review_links import shared_links

SENDER = 'AM Hub | AM Consultora <avisos@amconsultora.ar>'
SUBJECT = 'AM Hub: resumen de revisión'
INTRO = 'Te compartimos las principales actualizaciones de las tareas en curso:'

def greeting(contact_name, client_name):
    # Never derive a person's name from an email or username.
    def clean(value):
        return ' '.join(value.split()) if isinstance(value, str) else ''
    name = clean(contact_name) or clean(client_name)
    return 'Hola ' + name + ',' if name else 'Hola,'



def authorize_read(repo):
    repo._staff()
    check = getattr(repo, 'review_actor_check', None)
    if not callable(check) or not check():
        raise PermissionError('No se pudo verificar tu permiso vigente para este cliente.')
    if not repo.access.name or repo.client not in repo.access.clients:
        raise PermissionError('Cuenta fuera de alcance.')


def authorize(repo):
    authorize_read(repo)
    policy = getattr(repo, 'tracking_mail', None)
    if not isinstance(policy, MailPolicy) or not policy.enabled:
        raise PermissionError(getattr(repo, 'review_mail_status', 'Envíos a clientes apagados. Canal interno no habilitado.'))
    if callable(policy.ready) and not policy.ready():
        raise PermissionError('Canal interno incompleto o revocado. No se inició el envío.')
    return policy


def fingerprint(payload):
    return sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def shared_version(doc):
    return sha256(json.dumps([doc["shared"], doc.get("shared_resources", [])], sort_keys=True).encode()).hexdigest()


def marker(ident, revision, address):
    return sha256(f'{ident}|{revision}|{address}'.encode()).hexdigest()[:36]


def build(repo, conn, selection):
    policy = authorize(repo)
    allowed = recipient_details(policy, conn, repo.client)
    if len(allowed) != 1 or next(iter(allowed)) != 'alanmoreno@amconsultora.ar':
        raise PermissionError('Falta destinatario de ficha con cuenta activa vinculada.')
    address, recipient = next(iter(allowed.items()))
    subject = recipient.subject
    hello = greeting(recipient.name, repo.client)
    parsed = urlsplit(policy.base_url)
    if parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.query or parsed.fragment:
        raise ValueError('Falta URL autenticada HTTPS del portal.')
    if not selection or len(selection) > 50 or len({i for i,v in selection}) != len(selection):
        raise ValueError('Seleccioná entre 1 y 50 tarjetas distintas.')
    result = render_selection(repo, conn, selection, policy.base_url, hello)
    return dict(result, to=address, recipient_subject=subject)


def render_selection(repo, conn, selection, base_url, hello):
    # Shared projection and renderer for read-only and send previews alike.
    authorize_read(repo)
    if not selection or len(selection) > 50 or len({i for i,v in selection}) != len(selection):
        raise ValueError('Seleccioná entre 1 y 50 tarjetas distintas.')
    parts=[];texts=[];cards=[]
    for ident, expected in selection:
        revision, doc = repo._read(conn,'tracking',ident)
        shared=(doc or {}).get('shared')
        if revision != expected or not shared or shared.get('state') != 'En revisión' or doc['draft'].get('state') != 'En revisión':
            raise Conflict('Cambió una tarjeta o ya no está en revisión. Prepará otra vista previa.')
        public={'title':str(shared.get('title') or '')}
        public['description']=str((shared.get('content_request') or {}).get('detail') or '')
        public['links']=shared_links(doc)
        url=base_url.rstrip('/')+'/?'+urlencode(dict(tracking_client=repo.client,tracking_card=ident))
        rendered=message(public,'',url)
        parts.append(rendered['html']);texts.append(rendered['text'])
        cards.append(dict(id=ident,revision=revision,title=public['title'],shared_version=shared_version(doc)))
    portal=base_url.rstrip('/')+'/?'+urlencode(dict(tracking_client=repo.client))
    html='<p>'+escape(hello)+'</p><p>'+INTRO+'</p>'+''.join(parts)+'<p><a href="'+escape(portal,quote=True)+'">Ver y responder en AM Hub</a></p>'
    plain=hello+'\n\n'+INTRO+'\n\n'+'\n\n'.join(texts)+'\n\nVer y responder en AM Hub: '+portal
    return dict(sender=SENDER,subject=SUBJECT,html=html,text=plain,cards=cards)



def readonly_choices(repo):
    authorize_read(repo)
    result = [(ident, rev, doc['shared']['title'])
              for ident, rev, doc in repo._list('tracking')
              if (doc.get('shared') or {}).get('state') == 'En revisión'
              and (doc.get('draft') or {}).get('state') == 'En revisión']
    authorize_read(repo)
    return result


def readonly_preview(repo, selection):
    # No recipients, credentials, mutations, reservation or delivery capability.
    authorize_read(repo)
    with repo.engine.connect() as conn:
        result = render_selection(repo, conn, selection,
                                  'https://amconsultora.streamlit.app',
                                  greeting('', repo.client))
    authorize_read(repo)
    return result


def render_readonly_preview(st, repo, scope):
    # Never cache rendered content or a preview token across reruns/identities.
    with st.expander('Vista previa del resumen (solo lectura)'):
        st.caption('No guarda registros ni envía correos. Saludo por cliente; destinatario sin resolver.')
        try:
            rows = readonly_choices(repo)
            key = 'digest_readonly_' + scope + '_' + repo.client + '_' + repo.access.name
            selected = [(i,v) for i,v,title in rows if st.checkbox(
                title, value=False, key=key+i+str(v))]
            if not rows:
                st.info('No hay tarjetas compartidas y actuales en revisión.')
            if st.button('Ver vista previa sin envío', key=key+'view', disabled=not selected):
                p = readonly_preview(repo, selected)
                st.markdown(p['html'], unsafe_allow_html=True)
                st.text(p['text'])
        except (ValueError, PermissionError, Conflict) as exc:
            st.warning(str(exc))
        except SQLAlchemyError:
            st.warning('No se pudo leer la vista previa. No se guardó ni envió nada.')


def choices(repo):
    policy=authorize(repo)
    with repo.engine.connect() as conn:
        allowed=recipients(policy,conn,repo.client)
        if len(allowed)!=1 or 'alanmoreno@amconsultora.ar' not in allowed:
            raise PermissionError('Falta destinatario de ficha con cuenta activa vinculada.')
        rows=[]
        for ident, rev, doc in repo._list('tracking'):
            shared=doc.get('shared') or {}
            if shared.get('state')=='En revisión' and doc['draft'].get('state')=='En revisión':
                _, mark=repo._read(conn,'digest_mark',marker(ident,shared_version(doc),'alanmoreno@amconsultora.ar'))
                rows.append((ident,rev,shared['title'],(mark or {}).get('status','')))
        return rows


def prepare(repo,selection):
    with repo.engine.begin() as conn:
        payload=build(repo,conn,selection)
        ident=str(uuid4())
        doc=dict(actor=repo.access.name,selection=selection,payload=payload,status='preview',
                 expires=(now()+timedelta(minutes=15)).isoformat())
        repo._save(conn,'review_digest',ident,0,doc)
    return ident, payload


def confirm(repo,ident, *, expected_fingerprint=None):
    policy=authorize(repo)
    with repo.engine.begin() as conn:
        # Locks coordinate with ordinary task updates on PostgreSQL; CAS protects digest claim.
        conn.execute(select(DOCS.c.id).where(DOCS.c.client==repo.client,DOCS.c.kind=='review_digest',DOCS.c.id==ident).with_for_update()).all()
        rev,doc=repo._read(conn,'review_digest',ident)
        if not doc or doc['actor']!=repo.access.name:
            raise PermissionError('Confirmación ajena o inexistente.')
        payload=doc['payload']
        if expected_fingerprint is not None:
            if not isinstance(expected_fingerprint, str) or expected_fingerprint != fingerprint(payload):
                raise Conflict('La confirmación no corresponde al contenido exacto.')
        current=recipients(policy,conn,repo.client)
        if current.get(payload['to'])!=payload['recipient_subject']:
            raise PermissionError('El destinatario perdió acceso o cambió.')
        if doc['status']!='preview':
            return doc['status']
        if now()>datetime.fromisoformat(doc['expires']):
            raise PermissionError('Vista previa vencida.')
        ids=[i for i,v in doc['selection']]
        conn.execute(select(DOCS.c.id).where(DOCS.c.client==repo.client,DOCS.c.kind=='tracking',DOCS.c.id.in_(ids)).with_for_update()).all()
        if build(repo,conn,doc['selection'])!=payload:
            raise Conflict('Cambió el contenido o destinatario de la vista previa.')
        for card in payload['cards']:
            key=marker(card['id'],card['shared_version'],payload['to'])
            _, prior=repo._read(conn,'digest_mark',key)
            if prior:
                raise Conflict('Esta versión ya fue notificada o tiene entrega pendiente/incierta.')
            repo._save(conn,'digest_mark',key,0,dict(status='sending',digest=ident))
        doc['status']='sending';doc['confirmed_at']=now().isoformat();repo._save(conn,'review_digest',ident,rev,doc)
    try:
        receipt=policy.sender(payload,ident)
        status='sent' if receipt else 'uncertain'
    except Exception:
        status='uncertain'
    with repo.engine.begin() as conn:
        rev,doc=repo._read(conn,'review_digest',ident)
        doc['status']=status;doc['completed_at']=now().isoformat();repo._save(conn,'review_digest',ident,rev,doc)
        for card in payload['cards']:
            key=marker(card['id'],card['shared_version'],payload['to']);mr,mark=repo._read(conn,'digest_mark',key)
            mark['status']=status;repo._save(conn,'digest_mark',key,mr,mark)
    return status


def render_digest(st,repo,scope):
    policy = getattr(repo, "tracking_mail", None)
    if not isinstance(policy, MailPolicy) or not policy.enabled:
        st.caption(getattr(repo, "review_mail_status", "Envíos apagados."))
        render_readonly_preview(st, repo, scope)
        return
    # Identity/client scoped state; previews remain server-owned, not widget payloads.
    key='digest_'+scope+'_'+repo.client+'_'+repo.access.name
    with st.expander('Enviar resumen de revisión'):
        st.caption(getattr(repo, 'review_mail_status', 'Envíos a clientes apagados. Sólo prueba interna.'))
        try:
            rows=choices(repo)
            selected=[]
            for i,v,title,status in rows:
                label=title+((' · Ya notificada' if status=='sent' else ' · Entrega pendiente/incierta') if status else '')
                if st.checkbox(label,value=False,disabled=bool(status),key=key+i+str(v)+status):
                    selected.append((i,v))
            if st.button('Preparar vista previa',key=key+'prepare',disabled=not selected):
                token,payload=prepare(repo,selected);st.session_state[key]=token
            token=st.session_state.get(key)
            if token:
                with repo.engine.connect() as conn:
                    _,doc=repo._read(conn,'review_digest',token)
                    if not doc or doc['actor']!=repo.access.name:
                        raise PermissionError('Vista previa no disponible.')
                    if doc['status']=='preview' and sorted(selected)!=sorted(tuple(x) for x in doc['selection']):
                        raise Conflict('Cambió la selección. Prepará otra vista previa.')
                    p=build(repo,conn,doc['selection'])
                    if p!=doc['payload']:raise Conflict('Vista previa desactualizada.')
                st.caption('Estado: '+doc['status'])
                st.text('De: '+p['sender']+'\nPara: '+p['to']+'\nAsunto: '+p['subject'])
                st.markdown(p['html'],unsafe_allow_html=True)
                accepted=st.checkbox('Confirmo enviar exactamente este resumen',key=key+token+'accept')
                if st.button('Enviar resumen de revisión',key=key+token+'send',disabled=not accepted or doc['status']!='preview'):
                    result=confirm(repo,token)
                    st.info({'sent':'Envío confirmado.','sending':'Entrega pendiente: no reintentar.','uncertain':'Entrega incierta: no reenviar sin reconciliar.'}[result])
        except (ValueError,PermissionError,Conflict) as exc:
            st.session_state.pop(key,None)
            st.warning(str(exc))

        except SQLAlchemyError:
            st.warning('No se pudo comprobar el resultado. No reenviar hasta revisar el registro de entrega.')
