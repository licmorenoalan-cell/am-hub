"""Internal draft-only Radar UI. No client publication or notification action."""
from uuid import uuid4
import streamlit as st
from am_hub_bi_radar import Radar, ZONES, TOPICS


def render_radar(service,site,provider=None,enabled=False):
    radar=Radar(service,provider,enabled)
    radar.repo(site)  # Deny direct client entry as well as hiding the menu.
    st.subheader('Radar de entorno')
    st.caption('Fuentes públicas · Borrador interno · Sin publicación ni notificaciones. No ingreses datos personales.')
    if not enabled or provider is None:
        st.info('Radar desactivado: falta proveedor, modelo y presupuesto aprobados en la configuración segura del servidor.')
    actor=service.actor()['username']
    scope='radar_'+service.client+'_'+site+'_'+actor
    zone=st.selectbox('Zona pública',ZONES,key=scope+'_zone')
    topic=st.selectbox('Tema público',TOPICS,key=scope+'_topic')
    token_key=scope+'_command'
    if token_key not in st.session_state:st.session_state[token_key]=uuid4().hex
    token=st.session_state[token_key]
    if st.button('Investigar ahora',disabled=not enabled or provider is None,key=scope+'_run'):
        try:
            result=radar.run(site,zone,topic,token)
            st.info(result['status'])
        except (ValueError,PermissionError):st.warning('Solicitud rechazada: verificá permisos, selección y límite diario.')
        except Exception:st.warning('No se pudo confirmar el resultado. No reintentes automáticamente.')
    if st.button('Preparar otra investigación',key=scope+'_new'):
        st.session_state[token_key]=uuid4().hex
        st.rerun()
    for ident,revision,doc in radar.drafts(site):
        with st.expander(doc['topic']+' · '+doc['zone']+' · '+doc['at']):
            st.text(doc['status'])
            for row in doc['findings']:
                st.text(row['kind']+': '+row['text'])
                st.link_button('Fuente pública',row['url'])
                st.caption('Consultada: '+row['consulted_at'])
            if doc.get('reviewed_by'):st.caption('Revisado internamente · '+doc['reviewed_at'])
            if doc['findings'] and st.button('Marcar revisión interna',key=scope+ident+'_review'):
                radar.mark_reviewed(site,ident,revision);st.rerun()
            if doc['findings']:
                from am_hub_bi_ui import document_pdf
                import base64
                # Re-read under current site/actor permissions; never export a stale UI-only object.
                current=next(d for i,_,d in radar.drafts(site) if i==ident)
                lines=['Radar · BORRADOR INTERNO',current['topic'],current['zone'],current['at']]
                for row in current['findings']:
                    lines += [row['kind']+': '+row['text'],row['url'],'Consultada: '+row['consulted_at']]
                data=base64.b64encode(document_pdf(lines)).decode('ascii')
                st.markdown('<a download="radar-interno.pdf" href="data:application/pdf;base64,'+data+'">Descargar borrador PDF</a>',unsafe_allow_html=True)
