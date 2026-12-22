"""Zoho adapter deliberately restricted to drafts. Secrets never enter logs/UI."""
from dataclasses import dataclass, field
import re
import requests
from html.parser import HTMLParser


class _NoticeLinks(HTMLParser):
    def __init__(self, content):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.active = None
        self.feed(content)

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.active = (tuple(v for k, v in attrs if k == 'href'), [])

    def handle_data(self, text):
        if self.active is not None:
            self.active[1].append(text)

    def handle_endtag(self, tag):
        if tag == 'a' and self.active is not None:
            hrefs, text = self.active
            label = ' '.join(''.join(text).split())
            if label == 'Agendar vencimiento' or any(
                    value and value.startswith('https://calendar.google.com/calendar/render?') for value in hrefs):
                self.links.append((label, hrefs))
            self.active = None

class ZohoDraftError(RuntimeError):
    pass

@dataclass(frozen=True)
class ZohoConfig:
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)
    refresh_token: str = field(repr=False)
    account_id: str
    from_address: str
    accounts_url: str = 'https://accounts.zoho.com'
    mail_url: str = 'https://mail.zoho.com'

    def __post_init__(self):
        if self.accounts_url != 'https://accounts.zoho.com' or self.mail_url != 'https://mail.zoho.com':
            raise ValueError('Región Zoho no habilitada.')
        if not re.fullmatch(r'\d+',self.account_id) or not all((self.client_id,self.client_secret,self.refresh_token)):
            raise ValueError('Configuración Zoho incompleta.')
        if not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+',self.from_address):
            raise ValueError('Remitente Zoho inválido.')

class ZohoDraftClient:
    def __init__(self,config,session=None):
        self.config=config
        self.session=session or requests.Session()

    def _request(self,method,url,**kwargs):
        # Never retry POST: a timeout can mean the draft already exists.
        messages = self.config.mail_url+'/api/accounts/'+self.config.account_id+'/messages'
        if method not in ('GET','POST') or (method == 'POST' and not (
                url in (self.config.accounts_url+'/oauth/v2/token', messages+'/attachments')
                or (url == messages and (kwargs.get('json') or {}).get('mode') == 'draft'))):
            raise ZohoDraftError('Operación fuera del alcance de borradores de Zoho.')
        try:
            response=self.session.request(method,url,timeout=(10,45),allow_redirects=False,**kwargs)
            if not 200 <= response.status_code < 300:
                raise ZohoDraftError(f'Zoho rechazó la operación (HTTP {response.status_code}).')
            result=response.json()
            if not isinstance(result,dict): raise ValueError()
            status=result.get('status',{})
            if status and int(status.get('code',200)) >= 300:
                raise ZohoDraftError('Zoho no confirmó la operación.')
            return result
        except ZohoDraftError: raise
        except Exception:
            raise ZohoDraftError('No se pudo confirmar la operación. Revisá Borradores en Zoho antes de reintentar.') from None

    def _headers(self):
        token=self._request('POST',self.config.accounts_url+'/oauth/v2/token',data={
            'grant_type':'refresh_token','client_id':self.config.client_id,
            'client_secret':self.config.client_secret,'refresh_token':self.config.refresh_token})
        access=token.get('access_token')
        if not isinstance(access,str) or not access:
            raise ZohoDraftError('No se pudo renovar el acceso a Zoho.')
        return {'Authorization':'Zoho-oauthtoken '+access}

    def verify_draft(self, message_id, fields, attachments):
        """Read only an exact ID from this account's Drafts folder."""
        from collections import Counter
        from email.utils import getaddresses
        from html import unescape
        from am_hub_payment_notice import notice_subject, named_attachments, calendar_attachments, body_html
        if not re.fullmatch(r'\d+', str(message_id)):
            raise ValueError('Identificador Zoho inválido.')
        headers=self._headers()
        base=self.config.mail_url+'/api/accounts/'+self.config.account_id+'/folders'
        data=self._request('GET',base,headers=headers).get('data')
        folders=[str(x.get('folderId')) for x in data if isinstance(x,dict) and
                 x.get('folderType')=='Drafts'] if isinstance(data,list) else []
        if len(folders)!=1 or not re.fullmatch(r'\d+',folders[0]):
            raise ZohoDraftError('No se verificó la carpeta Borradores.')
        path=f'{base}/{folders[0]}/messages/{message_id}'
        detail=self._request('GET',path+'/details',headers=headers).get('data')
        def addresses(value):
            return sorted(a.casefold() for _,a in getaddresses([unescape(str(value))]) if a)
        if (not isinstance(detail,dict) or str(detail.get('folderId'))!=folders[0]
                or str(detail.get('messageId'))!=str(message_id)
                or detail.get('subject')!=notice_subject(fields)
                or addresses(detail.get('toAddress'))!=addresses(fields['email'])
                or addresses(detail.get('fromAddress'))!=addresses(self.config.from_address)
                or any(str(detail.get(k,'')).strip().casefold() not in ('','not provided')
                       for k in ('ccAddress','bccAddress'))):
            raise ZohoDraftError('No coincide el borrador, su asunto o sus destinatarios.')
        raw=self._request('GET',path+'/attachmentinfo',headers=headers).get('data')
        values=raw.get('attachments') if isinstance(raw,dict) else None
        expected=named_attachments(fields,attachments)+calendar_attachments(fields)
        if (not isinstance(values,list) or not all(isinstance(v,dict) for v in values)
                or Counter(str(v.get('attachmentName')) for v in values)!=Counter(n for n,_ in expected)):
            raise ZohoDraftError('Los adjuntos del borrador no coinciden.')
        expected_bytes=dict(expected)
        for attachment in values:
            ident=str(attachment.get('attachmentId'))
            if not re.fullmatch(r'\d+',ident):
                raise ZohoDraftError('Zoho no devolvió un identificador de adjunto verificable.')
            self._verify_attachment(path+'/attachments/'+ident,headers,
                                    expected_bytes[attachment['attachmentName']])
        body=self._request('GET',path+'/content',headers=headers).get('data')
        def visible(value):
            return ' '.join(unescape(re.sub(r'<[^>]*>', ' ', value)).split())
        expected_html = body_html(fields)
        if (not isinstance(body,dict) or not isinstance(body.get('content'),str)
                or visible(expected_html) not in visible(body['content'])):
            raise ZohoDraftError('No se confirmó el contenido del borrador.')
        if _NoticeLinks(expected_html).links != _NoticeLinks(body['content']).links:
            raise ZohoDraftError('No coinciden los enlaces de calendario del borrador.')
        return {'message_id':str(message_id),'attachments':len(values)}

    def _verify_attachment(self,url,headers,expected):
        """Compare the raw stream within the approved byte budget; never save it."""
        from hashlib import sha256
        digest=sha256()
        size=0
        try:
            with self.session.request('GET',url,timeout=(10,30),allow_redirects=False,
                                      headers={**headers,'Accept':'application/octet-stream'},stream=True) as response:
                if response.status_code!=200:
                    raise ValueError
                for chunk in response.iter_content(chunk_size=65536):
                    size+=len(chunk)
                    if size>len(expected):
                        raise ValueError
                    digest.update(chunk)
            if size!=len(expected) or digest.digest()!=sha256(expected).digest():
                raise ValueError
        except Exception:
            raise ZohoDraftError('No coincide el contenido descargado del adjunto; no recrear el borrador.') from None

    def create_draft(self,fields,attachments):
        from am_hub_payment_notice import notice_items,notice_subject,named_attachments,body_html,MAX_BYTES,calendar_attachments
        notice_items(fields)
        content = body_html(fields)
        attachments=named_attachments(fields,attachments)
        if not 1<=len(attachments)<=10 or sum(len(d) for _,d in attachments)>25*1024*1024:
            raise ValueError('Cantidad o tamaño de adjuntos inválidos.')
        prepared=[]
        for name,data in attachments:
            name=name.split('/')[-1].split('\\')[-1]
            if not name or '\n' in name or '\r' in name or not data.startswith(b'%PDF-') or len(data)>MAX_BYTES:
                raise ValueError('Adjunto PDF inválido.')
            prepared.append((name,data,'application/pdf'))
        for name,ics in calendar_attachments(fields):
            prepared.append((name,ics,'text/calendar'))
        headers=self._headers()
        signatures=self._request('GET',self.config.mail_url+'/api/accounts/signature',headers=headers)
        signature=select_accounting_signature(signatures)
        base=self.config.mail_url+'/api/accounts/'+self.config.account_id+'/messages'
        refs=[]
        for name,data,mimetype in prepared:
            uploaded=self._request('POST',base+'/attachments',headers=headers,
                params={'uploadType':'multipart','isInline':'false'},files={'attach':(name,data,mimetype)})
            entries=uploaded.get('data',[])
            if isinstance(entries,dict): entries=[entries]
            if len(entries)!=1 or not all(entries[0].get(k) for k in ('attachmentName','attachmentPath','storeName')):
                raise ZohoDraftError('Zoho no confirmó el adjunto. No se creó el borrador.')
            refs.append({k:entries[0][k] for k in ('attachmentName','attachmentPath','storeName')})
        result=self._request('POST',base,headers=headers,json={
            'fromAddress':self.config.from_address,'toAddress':fields['email'],
            'subject':notice_subject(fields),
            'content':content+'<br>'+signature,'mailFormat':'html','mode':'draft','attachments':refs})
        data=result.get('data',{})
        if not isinstance(data,dict) or not data.get('messageId'):
            raise ZohoDraftError('Respuesta sin identificador. Revisá Borradores antes de reintentar.')
        return {'message_id':str(data['messageId']),'attachments':len(refs)}


def select_accounting_signature(response):
    """Use the existing account signature, never invent a replacement."""
    entries=response.get('data',[])
    if isinstance(entries,dict): entries=[entries]
    matching=[x for x in entries if str(x.get('name','')).strip().casefold()=='contable']
    if len(matching)!=1:
        raise ZohoDraftError('No se encontró una única firma Contable en Zoho. No se creó el borrador.')
    content=matching[0].get('content','')
    if not isinstance(content,str) or not re.search(r'Depto\.?\s*Contable',content,re.I):
        raise ZohoDraftError('La firma Contable no coincide con Depto. Contable. Revisá Zoho.')
    return content
