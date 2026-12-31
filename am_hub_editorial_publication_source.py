"""Current-version publication references; no publication or external fetch."""
from urllib.parse import urlsplit
from sqlalchemy import select
from am_hub_editorial import ASSETS, MEDIA_TYPES, MOV_GUIDANCE, QUICKTIME_MIME, Conflict, _scope, now, valid_url
from am_hub_editorial_weekly import can_manage_calendar
from am_hub_editorial_internal_review import requires_portal_approval

APPROVED = ('Aprobado', 'Aprobada con cambios', 'Programado')

def current(repo, conn, ident, revision, number):
    repo._staff()
    rev, doc = repo._read(conn, 'piece', ident)
    if not doc or rev != revision or doc['versions'][-1]['number'] != number:
        raise Conflict('La versión cambió. Volvé a abrir el calendario.')
    return doc


def canva_url(value):
    try:
        value=valid_url(value)
        return value if urlsplit(value).hostname in ('canva.com','www.canva.com','canva.link') else ''
    except ValueError:
        return ''


def source(repo, ident, revision, number):
    with repo.engine.connect() as conn:
        doc=current(repo,conn,ident,revision,number)
        piece=doc['versions'][-1]
        if not piece.get('shared') or not piece.get('approved') or piece['state'] not in APPROVED:
            return dict(kind='pending',message=f'v{number} vigente pendiente o no habilitada para publicar. No usar una aprobación anterior.')
        # Never promote inherited artwork from another version or legacy import.
        strict = requires_portal_approval(piece)
        if strict and piece.get('portal_approval_version') != number:
            return dict(kind='pending', message=f'v{number} sin autorización del cliente en el portal.')
        if piece.get('asset') == number and (strict or not piece.get('legacy_id')):
            asset=conn.execute(select(ASSETS.c.name,ASSETS.c.mime,ASSETS.c.payload).where(
                _scope(ASSETS,repo.client,piece=ident,version=number))).first()
            if asset and asset.mime in MEDIA_TYPES:
                return dict(kind='asset',name=asset.name,mime=asset.mime,payload=asset.payload,number=number)
        if strict:
            return dict(kind='missing', message=f'v{number}: falta el archivo final exacto autorizado en el portal.')
        url=canva_url(piece.get('url',''))
        verified=piece.get('publication_copy',{})
        if url and verified.get('url')==url and verified.get('version')==number:
            return dict(kind='canva',url=url,number=number)
        return dict(kind='missing',message=f'v{number}: falta archivo final propio o copia Canva verificada. No se usa un archivo ni enlace anterior.')


def confirm_copy(repo, ident, revision, number, *, confirmed=False):
    if not can_manage_calendar(repo):
        raise PermissionError('Solo administración puede verificar la copia para publicar.')
    if confirmed is not True:
        raise ValueError('Confirmá que el enlace es la copia de esta versión, no el original.')
    with repo.engine.begin() as conn:
        doc=current(repo,conn,ident,revision,number);piece=doc['versions'][-1]
        url=canva_url(piece.get('url',''))
        if not url or not piece.get('shared') or not piece.get('approved') or piece['state'] not in APPROVED:
            raise Conflict('No hay una versión aprobada con enlace Canva verificable.')
        if not can_manage_calendar(repo):raise PermissionError('Permiso revocado.')
        piece['publication_copy']=dict(url=url,version=number,actor=repo.access.name,at=now().isoformat(timespec='seconds'))
        doc['history'].append(repo._event(number,'Copia para publicar verificada'))
        repo._save(conn,'piece',ident,revision,doc)


def render(repo,p,ui,attempt,*,opened=False):
    if repo.access.role!='staff':return
    try: target=source(repo,p['id'],p['revision'],p['number'])
    except (PermissionError,Conflict) as exc:
        ui.caption(str(exc));return
    key=f"publish_{repo.client}_{p['id']}_{p['revision']}"
    # Status badge already describes draft/in-review/approved/published. Keep
    # action-specific publication blockers, not a redundant generic warning.
    if target['kind']=='pending' and (not p.get('shared') or not p.get('approved') or p['state'] not in APPROVED):
        return
    if target['kind']=='canva':
        ui.caption(f"v{p['number']} vigente · copia Canva verificada de la versión aprobada. Es editable; no es una exportación congelada.")
        ui.link_button('Abrir versión para publicar',target['url'],type='primary')
    elif target['kind']=='asset':
        ui.caption(f"v{p['number']} vigente · archivo adjunto de esta versión aprobada: {target['name']}")
        if ui.button('Abrir versión para publicar',key=key,type='primary'):
            from am_hub_editorial_media_preview import inline_creative
            from streamlit import components
            tag, download = inline_creative(target["name"], target["mime"], target["payload"],
                                             alt="Archivo de la versión aprobada")
            if target["mime"] == QUICKTIME_MIME:
                ui.caption(MOV_GUIDANCE)
            components.v1.html('<style>img,video{max-width:100%;max-height:500px}</style>'+tag+download,
                               height=550 if download else 510)
    else:
        ui.caption(target['message'])
        if opened and target['kind']=='missing' and canva_url(p.get('url','')) and can_manage_calendar(repo):
            with ui.expander('Verificar copia Canva para publicar'):
                ui.caption('Abrí el enlace de esta pieza y comprobá su contenido y permisos antes de confirmar. No se cambia Canva ni se conceden accesos.')
                with ui.form(key+'_verify'):
                    confirmed=ui.checkbox('Verifiqué que el enlace vigente es la copia aprobada de esta versión, no el original.')
                    if ui.form_submit_button('Confirmar copia de esta versión'):
                        attempt(lambda:confirm_copy(repo,p['id'],p['revision'],p['number'],confirmed=confirmed))
