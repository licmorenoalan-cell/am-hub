"""Session-only simulator: no production repositories, accounts or transports."""
import hashlib
import hmac
import io
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st
from am_hub_demo_data import SCHOOLS, PERIOD, PIECES, TRACKS, SOURCES, INSIGHTS, SIGNALS

VERSION = 'interactive-demo-v1'
FINGERPRINT = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
MODE = '_am_demo_mode'
GRANT = '_am_demo_grant'
DATA = '_am_demo_data'
CONFIG = Path(__file__).with_name('am_hub_demo_interactive_access.json')


def config():
    try:
        value = json.loads(CONFIG.read_text(encoding='utf-8'))
        expires = datetime.fromisoformat(value['expires_utc'].replace('Z', '+00:00'))
        digest = value['key_sha256']
        if (value['username'] != 'demo' or expires.tzinfo is None
                or datetime.now(timezone.utc) >= expires or len(digest) != 64
                or any(c not in '0123456789abcdef' for c in digest)):
            return None
        return value
    except (OSError, ValueError, KeyError, TypeError):
        return None


def reset(*, logout=False):
    grant = None if logout else st.session_state.get(GRANT)
    st.session_state.clear()
    st.session_state[MODE] = True
    if grant:
        st.session_state[GRANT] = grant


def enter():
    if not st.session_state.get(MODE):
        reset(logout=True)
    cfg = config()
    if not cfg:
        reset(logout=True)
        st.info('El acceso de demostración no está habilitado o venció.')
        return False
    binding = (cfg['username'], cfg['key_sha256'], cfg['expires_utc'])
    if st.session_state.get(GRANT) == binding:
        return True
    if GRANT in st.session_state:
        reset(logout=True)
    with st.form('demo_login', clear_on_submit=True):
        user = st.text_input('Usuario demo', max_chars=40)
        password = st.text_input('Clave demo', type='password', max_chars=128)
        submit = st.form_submit_button('Entrar a la demo')
    if submit:
        if user == cfg['username'] and hmac.compare_digest(
                hashlib.sha256(password.encode()).hexdigest(), cfg['key_sha256']):
            st.session_state[GRANT] = binding
            st.rerun()
        else:
            st.error('Usuario o clave de demo incorrectos.')
    return False


def fresh():
    return dict(pieces=[dict(school=r[0], day=r[1], channel=r[2], format=r[3], title=r[4], state=r[5]) for r in PIECES],
                cards=[dict(school=r[0], day=r[1], title=r[2], state=r[3], progress=r[4], description=r[5], history=[]) for r in TRACKS],
                requests=[], notes='', signals=deepcopy(SIGNALS))


def visible(rows, school):
    return [(i, r) for i, r in enumerate(rows) if school == 'Toda la red' or SCHOOLS[r['school']] == school]


def pdf_bytes(data, school):
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from xml.sax.saxutils import escape
    out = io.BytesIO(); styles = getSampleStyleSheet()
    lines = ['AM Hub | DEMO INTERACTIVA', 'Datos ficticios · Sin publicación ni persistencia', school, PERIOD]
    lines += [r['title']+' — '+r['state'] for _,r in visible(data['cards'],school)]
    lines += ['Piezas del calendario']+[r['title']+' — '+r['state'] for _,r in visible(data['pieces'],school)]
    lines += ['Conclusiones de la sesión', data['notes']]
    story=[]
    for line in lines:
        story.extend([Paragraph(escape(line),styles['Normal']),Spacer(1,10)])
    SimpleDocTemplate(out).build(story)
    return out.getvalue()


def render():
    st.title('AM Hub · Demo interactiva')
    st.caption('Datos ficticios · Sin base de datos ni integraciones · '+VERSION+' · '+FINGERPRINT)
    if not enter():
        return
    st.info('Simulador: tus cambios duran solo en esta sesión. No cargues información real. Ninguna acción envía ni publica contenido.')
    st.sidebar.button('Reiniciar ejemplo', on_click=reset)
    st.sidebar.button('Salir de la demo', on_click=reset, kwargs={'logout':True})
    data=st.session_state.setdefault(DATA,fresh())
    school=st.selectbox('Ámbito',('Toda la red',)+SCHOOLS)
    section=st.radio('Sección',('Inicio','Calendario','Tarjetas','Pedidos','Reportes / PDF','BI / Análisis','Fuentes'),horizontal=True)
    if section=='Inicio':
        st.write('Perfil integral de muestra para redes educativas, reutilizable con otros clientes sin importar sus datos.')
        st.write('Probá editar contenido, autorizar una tarjeta, pedir cambios, crear un pedido, analizar escenarios y descargar el informe de tu sesión.')
    elif section=='Calendario':
        for i,row in visible(data['pieces'],school):
            with st.expander(row['title']):
                with st.form('piece_'+str(i)):
                    title=st.text_input('Título',value=row['title'],max_chars=160)
                    day=st.number_input('Día de marzo 2027',1,31,value=row['day'])
                    states=('Borrador','Enviado','Aprobado','Programado','Publicado')
                    state=st.selectbox('Estado simulado',states,index=states.index(row['state']))
                    st.caption('Incluso Publicado es solo una simulación; no existe conexión con redes.')
                    if st.form_submit_button('Guardar en mi sesión'):
                        if title.strip():row.update(title=title.strip(),day=day,state=state);st.rerun()
                        else:st.warning('Indicá un título.')
    elif section=='Tarjetas':
        for i,row in visible(data['cards'],school):
            with st.expander(row['title'],expanded=True):
                st.write(row['state']);st.write(row['description'])
                with st.form('card_'+str(i)):
                    note=st.text_area('Devolución',max_chars=2000)
                    comment=st.form_submit_button('Registrar devolución')
                    change=st.form_submit_button('Pedir cambios',disabled=row['state']!='En revisión')
                    approve=st.form_submit_button('Autorizar',disabled=row['state']!='En revisión')
                    reopen=st.form_submit_button('Simular nueva revisión')
                if comment or change or approve or reopen:
                    if (comment or change) and not note.strip():st.warning('Escribí tu devolución.')
                    else:
                        action='Nueva revisión' if reopen else 'Autorizar' if approve else 'Pedir cambios' if change else 'Devolución'
                        row['state']='En revisión' if reopen else 'Autorizado' if approve else 'Cambios solicitados' if change else row['state']
                        row['history'].append(dict(action=action,note=note.strip(),at=datetime.now(timezone.utc).isoformat()))
                        st.rerun()
                for event in row['history']:st.text(event['action']+' · '+event['at']+'\n'+event['note'])
    elif section=='Pedidos':
        with st.form('demo_request',clear_on_submit=True):
            target=st.selectbox('Colegio',SCHOOLS)
            title=st.text_input('Pedido de contenido',max_chars=160)
            detail=st.text_area('Detalle ficticio',max_chars=1000)
            if st.form_submit_button('Simular pedido'):
                if len(data['requests']) >= 50:st.warning('Reiniciá el ejemplo para crear más pedidos.')
                elif title.strip():data['requests'].append(dict(school=SCHOOLS.index(target),title=title.strip(),detail=detail));st.success('Pedido simulado en tu sesión.')
                else:st.warning('Indicá un pedido.')
        for _,row in visible(data['requests'],school):st.text(row['title']+'\n'+row['detail'])
    elif section=='Reportes / PDF':
        st.dataframe([{'Tarjeta':r['title'],'Estado':r['state']} for _,r in visible(data['cards'],school)],hide_index=True)
        data['notes']=st.text_area('Conclusiones de muestra',value=data['notes'],max_chars=2000)
        st.download_button('Descargar PDF de mi sesión',pdf_bytes(data,school),'am-hub-demo.pdf','application/pdf')
    elif section=='BI / Análisis':
        indexes=range(len(SCHOOLS)) if school=='Toda la red' else [SCHOOLS.index(school)]
        counts=[sum(SIGNALS[i][j] for i in indexes) for j in range(3)]
        st.dataframe([dict(Indicador=n,Valor=v) for n,v in zip(('Consultas','Visitas','Solicitudes'),counts)],hide_index=True)
        uplift=st.slider('Escenario: variación de consultas (%)',-50,100,0)
        st.metric('Consultas proyectadas (simuladas)',round(counts[0]*(1+uplift/100)))
        st.caption('Escenario matemático, no pronóstico ni análisis de datos reales.')
        for r in INSIGHTS:
            if school=='Toda la red' or SCHOOLS[r[0]]==school:st.write(r[1]+' · '+r[3]+' → '+r[4])
    else:
        st.dataframe([dict(Origen=r[0],Fuente=r[1],Aporte=r[2],Estado=r[3]) for r in SOURCES],hide_index=True)
        st.write('Sin APIs, correo, pagos, archivos privados, cargas de datos, publicación de redes, contabilidad ni fiscal real. No se simulan estas operaciones.')
