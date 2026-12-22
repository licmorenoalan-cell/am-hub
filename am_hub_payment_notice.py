"""Human-reviewed payment notices. No email sending or external PDF processing."""
import hashlib
import html
import io
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from email import policy
from urllib.parse import urlencode

MAX_BYTES = 15 * 1024 * 1024
PARSER_REVISION = "unified-ddjj-vep-v4"

def pdf_text(data):
    from pypdf import PdfReader
    if len(data) > MAX_BYTES or not data.startswith(b'%PDF-'):
        raise ValueError('PDF inválido o mayor a 15 MB.')
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError('El PDF está protegido. Usá una copia sin contraseña.')
    if len(reader.pages) > 40:
        raise ValueError('El PDF supera 40 páginas.')
    return '\n'.join((p.extract_text(extraction_mode='layout') or '') if '/Contents' in p else '' for p in reader.pages)

def parse_vep(text):
    """Only explicit labelled values; ambiguous or absent values stay blank."""
    patterns = {
        'impuesto': r'(?im)^\s*Impuesto\s*[:\-]?\s*([^\n]+)',
        'periodo': r'(?im)^\s*Per[ií]odo(?:\s+fiscal)?\s*[:\-]?\s*(\d{4}[-/]\d{2}|\d{2}[-/]\d{4})\b',
        'monto': r'(?im)^\s*(?:Importe\s+total|Total\s+a\s+pagar|Importe\s+a\s+pagar)\s*[:\-]?\s*\$?\s*([\d.,]+)',
        'vencimiento': r'(?im)^\s*(?:Fecha\s+de\s+expiraci[oó]n|Fecha\s+de\s+vencimiento|Vencimiento)\s*[:\-]?\s*(\d{2}[/\-]\d{2}[/\-]\d{4})\b',
        'cuit': r'(?im)^\s*CUIT(?:\s+del\s+contribuyente)?\s*[:\-]?\s*(\d{2}-?\d{8}-?\d)\b',
    }
    result = {}; warnings = []
    for field, pattern in patterns.items():
        vals = list(dict.fromkeys(v.strip() for v in re.findall(pattern, text)))
        result[field] = vals[0] if len(vals) == 1 else ''
        if len(vals) != 1: warnings.append(f'{field}: no identificado de forma única; completar/revisar.')
    result['advertencias'] = warnings
    return result

def amount(value, allow_zero=False):
    s = value.strip().replace('$','').replace(' ','')
    # Argentine notation only; dot decimals without comma are ambiguous.
    if not re.fullmatch(r'(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d{1,2})?', s):
        raise ValueError('Ingresá el monto en pesos: 123456,78 o 123.456,78.')
    n = Decimal(s.replace('.','').replace(',','.'))
    if n < 0 or (n == 0 and not allow_zero): raise ValueError('El monto debe ser mayor a cero.')
    return n.quantize(Decimal('.01'))

def is_payable(fields):
    kind=fields.get('resultado','A pagar')
    if kind not in ('A pagar','Saldo a favor','Sin saldo'):
        raise ValueError('Seleccioná A pagar, Saldo a favor o Sin saldo explícitamente.')
    return kind == 'A pagar'

def parse_credit(text):
    result=parse_vep(text)
    # Never infer sign or take an unlabeled total as a taxpayer credit.
    vals=list(dict.fromkeys(v.strip() for v in re.findall(r'(?im)^\s*Saldo\s+a\s+favor\s+del\s+contribuyente\s*:?\s*\$?\s*([\d.,]+)\s*$',text)))
    result['monto']=vals[0] if len(vals)==1 else ''
    result['vencimiento']=''
    if len(vals)!=1: result['advertencias'].append('Saldo a favor no identificado de forma única: completar manualmente; no usar saldo a favor del fisco.')
    return result

def validate(fields):
    if not fields.get('cliente','').strip() or not fields.get('impuesto','').strip():
        raise ValueError('Completá cliente e impuesto.')
    if not re.fullmatch(r'(?:\d{4}[-/](?:0[1-9]|1[0-2])|(?:0[1-9]|1[0-2])[-/]\d{4})',fields.get('periodo','')):
        raise ValueError('Período inválido: usá AAAA-MM o MM/AAAA.')
    zero=fields.get('resultado')=='Sin saldo'
    value=amount(fields.get('monto',''),allow_zero=zero)
    if zero and value != 0: raise ValueError('Sin saldo requiere importe cero; revisá el resultado seleccionado.')
    if is_payable(fields):
        try: datetime.strptime(fields.get('vencimiento','').replace('-','/'),'%d/%m/%Y')
        except ValueError: raise ValueError('Vencimiento inválido: usá DD/MM/AAAA.')
    emails = [x.strip() for x in fields.get('email','').split(',') if x.strip()]
    if not emails or any(not re.fullmatch(r'[^\s@,<>]+@[^\s@,<>]+\.[^\s@,<>]+',x) for x in emails):
        raise ValueError('Completá destinatarios válidos separados por coma.')
    if any('\n' in str(v) or '\r' in str(v) for v in fields.values()):
        raise ValueError('Los campos no deben contener saltos de línea.')
    return fields

def notice_items(fields):
    items = fields.get('avisos')
    if items is None:
        return [validate(fields)]
    if not isinstance(items, list) or not 1 <= len(items) <= 10:
        raise ValueError('Cargá entre 1 y 10 impuestos por correo.')
    validated = []
    for index, item in enumerate(items, 1):
        try:
            validated.append(validate(dict(item, cliente=fields['cliente'], email=fields['email'])))
        except ValueError as exc:
            # A shared error below the final PDF must identify the actual
            # obligation, rather than implicating an unrelated credit balance.
            label = 'Aviso ' + str(index) + ' · ' + str(item.get('impuesto') or 'Impuesto sin completar')
            if item.get('periodo'):
                label += ' · ' + str(item['periodo'])
            raise ValueError(label + ': ' + str(exc)) from exc
    return validated

def normalized_notice_period(value):
    parts=re.split(r'[-/]',value)
    if len(parts)!=2: return value
    return parts[1]+'/'+parts[0] if len(parts[0])==4 else parts[0]+'/'+parts[1]

def joined_taxes(labels):
    labels=list(dict.fromkeys(labels))
    if set(labels)=={'IVA','INGRESOS BRUTOS'}: return 'IVA e INGRESOS BRUTOS'
    if len(labels)==1: return labels[0]
    return ', '.join(labels[:-1])+(' e ' if labels[-1].startswith(('I','HI')) else ' y ')+labels[-1]

def notice_subject(fields):
    items = notice_items(fields)
    groups={}
    for item in items:
        period=normalized_notice_period(item['periodo'])
        groups.setdefault(period,[]).append(tax_label(item['impuesto']).upper())
    detail='; '.join(joined_taxes(labels)+' '+period for period,labels in groups.items())
    return 'DDJJ '+detail+' - '+fields['cliente'].strip()

def unique_pdfs(attachments):
    seen=set(); result=[]; names=set()
    for name,data in attachments:
        digest=hashlib.sha256(data).hexdigest()
        if digest in seen: continue
        seen.add(digest)
        name=name.split('/')[-1].split('\\')[-1]
        if name in names: name=digest[:8]+'_'+name
        names.add(name); result.append((name,data))
    return result

def named_attachments(fields, attachments):
    """Only rename PDFs explicitly mapped to reviewed document metadata."""
    mapping=fields.get('documentos',{})
    result=[];used=set()
    for original,data in unique_pdfs(attachments):
        meta=mapping.get(hashlib.sha256(data).hexdigest())
        name=original
        if meta and meta.get('tipo')!='Respaldo':
            if meta.get('tipo') not in ('DDJJ','VEP'):
                raise ValueError('Confirmá el tipo del documento adjunto.')
            tax=tax_label(meta.get('impuesto',''))
            if tax not in ('IVA','Ingresos brutos'):
                raise ValueError('Confirmá IVA o Ingresos brutos para nombrar el adjunto.')
            period=normalized_notice_period(meta.get('periodo',''))
            if not re.fullmatch(r'(0[1-9]|1[0-2])/20\d{2}',period):
                raise ValueError('Período del adjunto inválido.')
            name=('VEP ' if meta['tipo']=='VEP' else '')+period.replace('/','')+' DDJJ '+('IVA' if tax=='IVA' else 'IIBB')+'.pdf'
        base=name[:-4] if name.lower().endswith('.pdf') else name
        n=2
        while name.casefold() in used:
            name=base+' ('+str(n)+').pdf';n+=1
        used.add(name.casefold());result.append((name,data))
    return result

def calendar_attachments(fields):
    items=[item for item in notice_items(fields) if is_payable(item)]
    return [('vencimiento.ics' if len(items)==1 else f'vencimiento_{i+1:02d}.ics', calendar_outputs(item)[1]) for i,item in enumerate(items)]

def tax_label(value):
    # Only normalize recognized names, never infer another tax from a document.
    normalized=re.sub(r'^\d+\s*[-:]\s*','',value.strip()).upper()
    if normalized in ('IVA','IMPUESTO AL VALOR AGREGADO'): return 'IVA'
    if normalized in ('IIBB','INGRESOS BRUTOS','INGRESOS BRUTOS LOCAL','INGRESOS BRUTOS AGIP','INGRESOS BRUTOS CONVENIO MULTILATERAL'):
        return 'Ingresos brutos'
    return value.strip()

def notice_opening(items):
    labels=list(dict.fromkeys(tax_label(x['impuesto']).upper() for x in items))
    # Conventional order for the requested IVA / IIBB combination.
    if set(labels)=={'IVA','INGRESOS BRUTOS'}: names='IVA e INGRESOS BRUTOS'
    elif len(labels)==1: names=labels[0]
    else:
        conjunction=' e ' if labels[-1].startswith(('I','HI')) else ' y '
        names=', '.join(labels[:-1])+conjunction+labels[-1]
    return 'Adjuntamos la documentación de '+names+' del periodo de referencia.'

NOTICE_COLUMNS = ("Impuesto", "Importe", "N.º de VEP", "Vencimiento", "Calendario")


def _notice_row(item):
    label = tax_label(item["impuesto"])
    if not is_payable(item):
        total = "Sin saldo" if item["resultado"] == "Sin saldo" else "Saldo a favor: $ " + item["monto"]
        return (label, total, "—", "—", "—"), None
    number = item.get("numero_vep", "")
    if not re.fullmatch(r"[0-9]{1,20}", number) or not number.strip("0"):
        raise ValueError("Falta el número de VEP verificado para el aviso.")
    due = item["vencimiento"]
    if item.get("vencimiento_fiscal") and item.get("expiracion_vep"):
        due = f"Vencimiento fiscal: {item['vencimiento_fiscal']} · Expiración del VEP: {item['expiracion_vep']}"
    url, _ = calendar_outputs(item)
    return (label, "$ " + item["monto"], number, due, "Agendar vencimiento"), url


def body(fields):
    items=notice_items(fields)
    if fields.get("formato_aviso") == "tabla_vep":
        rows = [" | ".join(NOTICE_COLUMNS)]
        for item in items:
            cells, url = _notice_row(item)
            rows.append(" | ".join(cells) + (f": {url}" if url else ""))
        return ("Buenos días!\n\n" + notice_opening(items) + "\n\n" + "\n".join(rows)
                + "\n\nCualquier duda, quedamos a disposición\n\nSaludos!")
    sections=[]
    for item in items:
        if item.get('resultado')=='Sin saldo':
            sections.append(tax_label(item['impuesto'])+'\nSin importe a pagar')
            continue
        if not is_payable(item):
            sections.append(f"{tax_label(item['impuesto'])}\n- Saldo a favor: $ {item['monto']}\n- Sin importe a pagar.")
            continue
        url,_=calendar_outputs(item)
        sections.append(f"{tax_label(item['impuesto'])}\n- Saldo a pagar: $ {item['monto']}\n- Vencimiento: {item['vencimiento']} (Agendar vencimiento: {url})")
        if item.get('vencimiento_fiscal') and item.get('expiracion_vep'):
            sections[-1] += f"\n- Vencimiento fiscal: {item['vencimiento_fiscal']}\n- Expiración del VEP: {item['expiracion_vep']}"
    return ('Buenos días!\n\n'+notice_opening(items)+'\n\n'+'\n\n'.join(sections)+
            '\n\nCualquier duda, quedamos a disposición\n\nSaludos!')

def body_html(fields):
    items=notice_items(fields)
    parts=['<p>Buenos días!</p>','<p>'+html.escape(notice_opening(items))+'</p>']
    if fields.get("formato_aviso") == "tabla_vep":
        parts.append('<table style="border-collapse:collapse" border="1" cellpadding="6"><thead><tr>'
                     + ''.join(f'<th scope="col">{html.escape(h)}</th>' for h in NOTICE_COLUMNS)
                     + '</tr></thead><tbody>')
        for item in items:
            cells, url = _notice_row(item)
            escaped = [html.escape(cell) for cell in cells]
            if url:
                escaped[-1] = f'<a href="{html.escape(url, quote=True)}">{escaped[-1]}</a>'
            parts.append('<tr>' + ''.join(f'<td>{cell}</td>' for cell in escaped) + '</tr>')
        parts.append('</tbody></table>')
        return ''.join(parts)+ '<p>Cualquier duda, quedamos a disposición</p><p>Saludos!</p>'
    for item in items:
        if item.get('resultado')=='Sin saldo':
            parts.append('<p><strong>'+html.escape(tax_label(item['impuesto']))+'</strong><br>Sin importe a pagar</p>')
            continue
        if not is_payable(item):
            parts.append('<p><strong>'+html.escape(tax_label(item['impuesto']))+'</strong><br>'+
                         '- Saldo a favor: $ '+html.escape(item['monto'])+'<br>- Sin importe a pagar.</p>')
            continue
        url,_=calendar_outputs(item)
        parts.append('<p><strong>'+html.escape(tax_label(item['impuesto']))+'</strong><br>'+
                     '- Saldo a pagar: $ '+html.escape(item['monto'])+'<br>'+
                     '- Vencimiento: '+html.escape(item['vencimiento'])+
                     ' (<a href="'+html.escape(url,quote=True)+'">Agendar vencimiento</a>)')
        if item.get('vencimiento_fiscal') and item.get('expiracion_vep'):
            parts[-1] += ('<br>- Vencimiento fiscal: '+html.escape(item['vencimiento_fiscal'])+
                          '<br>- Expiración del VEP: '+html.escape(item['expiracion_vep']))
        parts[-1] += '</p>'
    parts+=['<p>Cualquier duda, quedamos a disposición</p>','<p>Saludos!</p>']
    return ''.join(parts)

def calendar_outputs(fields):
    validate(fields)
    if not is_payable(fields): raise ValueError('Saldo a favor no genera calendario de pago.')
    day = datetime.strptime(fields['vencimiento'].replace('-','/'),'%d/%m/%Y').date()
    end = day + timedelta(days=1)
    title = f"Pago {fields['impuesto']} — {fields['cliente']} — {fields['periodo']}"
    details = f"Importe: $ {fields['monto']}. Vencimiento indicado en VEP; verificar vigencia antes del pago."
    url='https://calendar.google.com/calendar/render?'+urlencode(dict(action='TEMPLATE',text=title,dates=f'{day:%Y%m%d}/{end:%Y%m%d}',details=details))
    def escape(s): return s.replace('\\','\\\\').replace('\n','\\n').replace(';','\\;').replace(',','\\,')
    uid=hashlib.sha256((title+str(day)).encode()).hexdigest()+'@am-hub'
    stamp = fields.get("marca_calendario")
    if stamp is None:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    elif not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", stamp):
        raise ValueError("Marca de calendario inválida.")
    lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//AM Hub//Aviso de pago//ES','BEGIN:VEVENT',
           'UID:'+uid,'DTSTAMP:'+stamp,
           f'DTSTART;VALUE=DATE:{day:%Y%m%d}',f'DTEND;VALUE=DATE:{end:%Y%m%d}',
           'SUMMARY:'+escape(title),'DESCRIPTION:'+escape(details),
           'BEGIN:VALARM','ACTION:DISPLAY','TRIGGER:-P1D',
           'DESCRIPTION:'+escape('Recordatorio: '+title),'END:VALARM','END:VEVENT','END:VCALENDAR']
    # Fold UTF-8 lines without splitting a codepoint (RFC 5545).
    folded=[]
    for line in lines:
        chunk=''
        for ch in line:
            if len((chunk+ch).encode())>74:
                folded.append(chunk);chunk=' '+ch
            else: chunk+=ch
        folded.append(chunk)
    return url, ('\r\n'.join(folded)+'\r\n').encode()

def email_draft(fields, attachments):
    notice_items(fields)
    msg=EmailMessage(policy=policy.SMTP)
    msg['To']=fields['email'];msg['Subject']=notice_subject(fields)
    msg['X-Unsent']='1';msg.set_content(body(fields))
    msg.add_alternative(body_html(fields),subtype='html')
    for name,data in named_attachments(fields,attachments):
        if not data.startswith(b'%PDF-') or len(data)>MAX_BYTES: raise ValueError('Adjunto PDF inválido.')
        msg.add_attachment(data,maintype='application',subtype='pdf',filename=name.split('/')[-1].split('\\')[-1])
    for name,ics in calendar_attachments(fields):
        msg.add_attachment(ics, maintype='text', subtype='calendar', filename=name)
    return msg.as_bytes()

def detect_document_type(text):
    """Classify by document text, never by filename or a guessed tax amount."""
    ddjj=bool(re.search(r'IVA SIMPLE|F\.2051|IMPUESTO AL VALOR\s+AGREGADO|CONTRIBUYENTES LOCALES|DJ MENSUAL\s*-?\s*CM03',text,re.I))
    vep=bool(re.search(r'VOLANTE ELECTR[OÓ]NICO DE PAGO|(?:N[ÚU]MERO|NRO\.?|N[°º])\s*(?:DE\s*)?VEP|VEP\s*(?:N[°º]|NRO)',text,re.I))
    return 'DDJJ' if ddjj and not vep else ('VEP' if vep and not ddjj else '')

def extraction_state_key(key,index,reread=0):
    """Version parsed data AND widget state; retain separate draft receipt keys."""
    return key+'_'+str(index)+'_'+PARSER_REVISION+'_'+str(reread)

def render_payment_notice(cliente, perfil, tasks=()):
    import streamlit as st
    with st.expander('Preparar aviso de pago · DDJJ / VEP',expanded=False):
        st.caption('Borrador asistido. Los PDF se procesan en AM Hub, sin enviarse a servicios de IA. No se envían correos ni se crean eventos automáticamente.')
        base='aviso_'+hashlib.sha256(cliente.encode()).hexdigest()[:12]
        uploads=st.file_uploader('DDJJ y VEP (PDF, uno o varios)',type=['pdf'],accept_multiple_files=True,key=base+'_documents')
        if not uploads: return
        files=unique_pdfs([(x.name,x.getvalue()) for x in uploads])
        if len(files)>10 or sum(len(x[1]) for x in files)>25*1024*1024:
            st.error('Máximo 10 PDF y 25 MB por correo.');return
        source_files=[];document_kinds={}
        for filename,raw in files:
            docid=hashlib.sha256(raw).hexdigest()
            textkey=base+'_text_'+docid+'_'+PARSER_REVISION
            try:
                if textkey not in st.session_state: st.session_state[textkey]=pdf_text(raw)
                detected_type=detect_document_type(st.session_state[textkey])
            except Exception:
                st.error('No se pudo leer '+filename+'. Usá PDF legible sin contraseña, hasta 15 MB / 40 páginas.');return
            choices=['Seleccionar','DDJJ','VEP','Respaldo']
            kind=st.selectbox('Tipo de documento · '+filename,choices,index=choices.index(detected_type) if detected_type else 0,key=textkey+'_type')
            if kind=='Seleccionar':
                st.warning('No se pudo identificar el tipo de '+filename+'. Seleccionalo tras revisar el PDF.');return
            document_kinds[docid]=kind
            if kind!='Respaldo':source_files.append((filename,raw,'A pagar' if kind=='VEP' else 'Saldo a favor'))
        if not source_files:
            st.warning('Cargá al menos una DDJJ o VEP para obtener los datos del aviso.');return
        digest=hashlib.sha256(b''.join(x[1] for x in files)+repr([(n,k) for n,_,k in source_files]).encode()).hexdigest()[:16]
        key=base+'_'+digest
        reread_key=key+'_reread'
        if st.button('Volver a leer los PDF (descartar correcciones de estos campos)',key=key+'_reread_button'):
            st.session_state[reread_key]=st.session_state.get(reread_key,0)+1
        st.caption('Lectura automática: '+PARSER_REVISION+'. Releer reemplaza los campos por los datos detectados y requiere confirmarlos otra vez; no crea borradores.')
        notices=[];documentos={}
        for i,(filename,raw,source_kind) in enumerate(source_files):
            subkey=extraction_state_key(key,i,st.session_state.get(reread_key,0))
            st.markdown('**Documento '+str(i+1)+' · '+filename+'**')
            try:
                if subkey+'_parsed' not in st.session_state:
                    text=pdf_text(raw)
                    from am_hub_notice_extract import parse_ddjj
                    parsed=parse_ddjj(text) if source_kind=='Saldo a favor' else parse_vep(text)
                    st.session_state[subkey+'_parsed']=(text,parsed)
                text,data=st.session_state[subkey+'_parsed']
            except Exception:
                st.error('No se pudo leer este documento. Usá PDF legible sin contraseña, hasta 15 MB / 40 páginas.');return
            if not text.strip(): st.warning('PDF sin texto: completá este documento manualmente contrastando el documento.')
            if st.checkbox('Mostrar evidencia del documento '+str(i+1),key=subkey+'_evidence'): st.text(text[:30000])
            detected=re.sub(r'\D','',data['cuit']);expected=re.sub(r'\D','',str(perfil.get('cuit','')))
            if detected and expected and detected!=expected:
                st.error('El CUIT de este documento no coincide con el cliente.');return
            if not detected or not expected: st.warning('Revisá CUIT de este documento y ficha del cliente: contraste automático no disponible.')
            if data.get('nota_saldo'): st.warning(data['nota_saldo'])
            detected_kind=data.get('resultado') or ('A pagar' if source_kind=='A pagar' else 'Seleccionar')
            kinds=['Seleccionar','A pagar','Saldo a favor','Sin saldo']
            selected=st.selectbox('Resultado de la declaración',kinds,index=kinds.index(detected_kind),key=subkey+'_kind')
            if selected=='Seleccionar':
                st.warning('Elegí el tipo de saldo luego de revisar la DDJJ.');return
            item={'resultado':selected}
            for warn in data['advertencias']:
                if is_payable(item) or not warn.lower().startswith('vencimiento'):
                    st.caption(warn)
            if is_payable(item) and data.get('fuente_fecha'):
                st.caption(data['fuente_fecha'])
            labels=[('impuesto','Impuesto'),('periodo','Período fiscal'),('monto','Saldo a pagar en pesos' if is_payable(item) else ('Importe cero (sin saldo)' if selected=='Sin saldo' else 'Saldo a favor del contribuyente en pesos'))]
            if is_payable(item): labels.append(('vencimiento','Vencimiento / expiración del VEP (DD/MM/AAAA)'))
            else:
                item['vencimiento']=''
                st.caption('No se generará enlace ni recordatorio de pago para este impuesto.')
            for name,label in labels:
                source=''
                default='0' if name=='monto' and selected=='Sin saldo' else data[name]
                if name=='vencimiento' and tax_label(item.get('impuesto','')) in ('IVA','Ingresos brutos'):
                    from am_hub_notice_extract import card_deadline
                    default,source=card_deadline(cliente,perfil.get('cuit',''),data.get('cuit',''),item.get('periodo',''),tasks,impuesto=item.get('impuesto',''))
                    st.caption(source)
                fieldkey=subkey+'_'+name
                if name=='monto': fieldkey+='_'+selected
                if name=='vencimiento': fieldkey+='_'+hashlib.sha256((item.get('impuesto','')+'|'+item.get('periodo','')+'|'+str(perfil.get('cuit',''))+'|'+str(default)+'|'+str(source)).encode()).hexdigest()[:10]
                item[name]=st.text_input(label,value=default,key=fieldkey)
            if source_kind=='Saldo a favor' and is_payable(item):
                if not st.checkbox('Confirmé el saldo final a pagar contra la DDJJ y el VEP, incluyendo compensaciones y percepciones.',key=subkey+'_final_payment'):
                    item['_unreviewed']=True
            reviewkey=subkey+hashlib.sha256(repr(sorted(item.items())).encode()).hexdigest()[:12]
            if not st.checkbox('Verifiqué impuesto, período, tipo de saldo e importe del documento '+str(i+1),key=reviewkey):
                st.caption('Revisá este documento antes de preparar el correo.')
                notices.append(dict(item,_unreviewed=True))
            else: notices.append(item)
            documentos[hashlib.sha256(raw).hexdigest()]={'tipo':'VEP' if source_kind=='A pagar' else 'DDJJ','impuesto':item['impuesto'],'periodo':item['periodo']}
        # Unknown/support files remain attached without inventing document identity.
        for filename,raw in files:
            docid=hashlib.sha256(raw).hexdigest()
            if docid not in documentos:documentos[docid]={'tipo':'Respaldo'}
        # Multiple PDFs can document one obligation. Require a reviewed primary
        # source rather than duplicate amounts/events or silently net balances.
        groups={}
        for i,item in enumerate(notices):
            ident=(tax_label(item['impuesto']).casefold(),normalized_notice_period(item['periodo']))
            groups.setdefault(ident,[]).append(i)
        selected_notices=[]
        for ident,indices in groups.items():
            if len(indices)==1:selected_notices.append(notices[indices[0]]);continue
            labels=['Seleccionar']+[str(i+1)+' · '+source_files[i][0] for i in indices]
            st.warning('Hay DDJJ/VEP del mismo impuesto y período. Verificá saldos y elegí la fuente del importe y vencimiento; se adjuntan todos, pero se genera un solo aviso.')
            choice=st.selectbox('Datos principales · '+ident[0]+' · '+ident[1],labels,key=key+'_primary_'+str(indices))
            if choice=='Seleccionar':return
            selected_notices.append(notices[indices[labels.index(choice)-1]])
        notices=selected_notices
        fields={'cliente':cliente,'avisos':notices,'documentos':documentos}
        st.caption('Nombres PDF: MMAAAA DDJJ IVA/IIBB; los volantes llevan prefijo VEP. Los respaldos conservan su nombre.')
        fields['email']=st.text_input('Destinatarios (coma para separar)',value=str(perfil.get('email_destinatarios','') or ''),key=key+'_email')
        if any(x.get('_unreviewed') for x in notices): return
        identities=[(tax_label(x['impuesto']).casefold(),normalized_notice_period(x['periodo'])) for x in notices]
        if len(set(identities))<len(identities):
            st.error('Hay más de un aviso del mismo impuesto y período. Dejá la DDJJ o el VEP en documentos a analizar, y el otro en respaldos, para no duplicar importes ni recordatorios.');return
        approval_key=key+hashlib.sha256(repr(sorted(fields.items())).encode()).hexdigest()[:12]
        reviewed=st.checkbox('Verifiqué cliente/CUIT, destinatarios, importes, período, fecha y todos los adjuntos contra los PDF.',key=approval_key)
        if not reviewed: return
        try:
            notice_items(fields);files=named_attachments(fields,files);eml=email_draft(fields,files)
        except ValueError as exc: st.error(str(exc));return
        st.text('Asunto: '+notice_subject(fields))
        st.markdown(body_html(fields), unsafe_allow_html=True)
        st.caption('Calendario: usar el enlace o importar el ICS (no ambos). El ICS solicita aviso un día antes; el cliente debe revisar notificaciones, fecha y zona horaria. En Google debe guardar el evento y configurar el aviso.')
        st.text_area('Texto listo para copiar',value=body(fields),height=230,disabled=True,key=approval_key+'_body')
        for index,(name,content) in enumerate(files):
            st.download_button('Descargar '+name,content,file_name=name,mime='application/pdf',key=key+'_pdf_'+str(index))
        # OAuth secrets are deployment-only, never user inputs or repository data.
        zoho_settings = st.secrets.get('zoho_drafts', {})
        if zoho_settings:
            from am_hub_zoho_drafts import ZohoConfig, ZohoDraftClient, ZohoDraftError
            draft_state = approval_key + '_zoho_result'
            result = st.session_state.get(draft_state)
            st.caption('Guardar en Zoho transfiere estos campos y PDF a la cuenta AM Consultora. Se crea sólo un borrador: el envío se realiza manualmente en Zoho.')
            if result:
                if result.get('message_id'):
                    st.success('Borrador guardado en Zoho con los PDF. No enviado.')
                else:
                    st.warning('El resultado de este intento no pudo confirmarse. Revisá Borradores antes de crear otro aviso para evitar duplicados.')
                st.link_button('Abrir Borradores de Zoho', 'https://mail.zoho.com/zm/#mail/folder/drafts')
            elif st.button('Guardar borrador en Zoho (no enviar)', key=approval_key+'_zoho'):
                # Mark before networking; reruns/double clicks never repeat an uncertain POST.
                st.session_state[draft_state] = {'uncertain': True}
                try:
                    config = ZohoConfig(**dict(zoho_settings))
                    st.session_state[draft_state] = ZohoDraftClient(config).create_draft(fields, files)
                    st.rerun()
                except (ZohoDraftError, ValueError) as exc:
                    st.error(str(exc))
                except Exception:
                    st.error('No se pudo confirmar el borrador. Revisá Zoho antes de reintentar.')
        else:
            st.warning('La conexión Zoho aún no está configurada en este servidor. El .eml NO guarda un borrador en Zoho; podés copiar el texto y adjuntar los PDF manualmente.')
        st.download_button('Descargar correo preparado (.eml con PDF)',eml,file_name='aviso_pago.eml',mime='message/rfc822',key=key+'_eml')
        for i,item in enumerate(notice_items(fields)):
            if not is_payable(item): continue
            url,ics=calendar_outputs(item)
            st.download_button('Descargar recordatorio VEP '+str(i+1),ics,file_name=f'vencimiento_{i+1:02d}.ics',mime='text/calendar',key=key+'_ics_'+str(i))
            st.link_button('Google Calendar · VEP '+str(i+1),url,help='Requiere guardar y configurar el aviso en Google.')
