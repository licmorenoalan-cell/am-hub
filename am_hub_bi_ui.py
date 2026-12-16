"""Real BI portal; host identity and persistent scoped repository are mandatory."""
import io
from xml.sax.saxutils import escape
import streamlit as st
from am_hub_bi import SERVICE, ADMINS, analysis, save_analysis
from am_hub_editorial_ui import calendar_view
from am_hub_content_request import request_content


def settings(service, users):
    actor = service.actor()
    if actor['role'] not in ADMINS: raise PermissionError('Solo administración.')
    revision, cfg = service.configuration()
    st.subheader(SERVICE)
    st.caption('Servicio independiente. Cada sede tiene datos propios y usuarios cliente expresamente seleccionados. No activa IA ni envíos.')
    names = [s['name'] for s in cfg['sites']] or ['Principal']
    site = st.selectbox('Sede a configurar', names, key='bi_config_site_'+service.client)
    with st.form('bi_settings_'+service.client+'_'+site):
        enabled = st.checkbox('Servicio contratado: '+SERVICE, value=cfg['enabled'])
        new_site = st.text_input('Nueva sede (opcional)', max_chars=100)
        eligible = [u for u, v in users.items() if v.get('role') == 'cliente' and v.get('cliente') == service.client]
        old = next((s for s in cfg['sites'] if s['name'] == site), {'members': []})
        members = st.multiselect('Usuarios cliente habilitados en esta sede', eligible, default=[u for u in old['members'] if u in eligible], key='bi_members_'+service.client+'_'+site)
        if st.form_submit_button('Guardar servicio BI + IA'):
            target = new_site.strip() or site
            sites = [s for s in cfg['sites'] if s['name'] != target] + [{'name': target, 'members': members}]
            service.configure(enabled, sites, revision)
            st.success('Asignación guardada. No se cargaron datos ni se activaron conectores.')
            st.rerun()


def analysis_pdf(repo):
    _, row = analysis(repo)  # Current authorization, not caller-provided data.
    if not row: raise ValueError('No hay análisis compartido.')
    values = [row['title'], f"{row['metric']}: {row['value']}", 'Fuente: '+row['source'],
              row['recommendation'], 'Carga y análisis manual · '+row['at']]
    return document_pdf(values)


def document_pdf(values):
    """Shared PDF renderer; callers must obtain values through authorized repositories."""
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    out = io.BytesIO()
    story = []
    for value in values: story += [Paragraph(escape(str(value)), getSampleStyleSheet()['Normal']), Spacer(1, 10)]
    SimpleDocTemplate(out).build(story)
    return out.getvalue()


def render(service):
    # Widget drafts are private to the current authenticated principal and grant.
    try:
        actor = service.actor()
        revision, _ = service.configuration()
        boundary = (service.client, actor['username'], actor['role'], revision)
    except Exception:
        for key in st.session_state.pop('_bi_widget_keys', []):
            st.session_state.pop(key, None)
        st.session_state.pop('_bi_boundary', None)
        raise
    if st.session_state.get('_bi_boundary') != boundary:
        for key in st.session_state.pop('_bi_widget_keys', []):
            st.session_state.pop(key, None)
    st.session_state['_bi_boundary'] = boundary
    before = set(st.session_state)
    try:
        return _render(service)
    finally:
        created = set(st.session_state) - before
        st.session_state['_bi_widget_keys'] = sorted(set(st.session_state.get('_bi_widget_keys', [])) | created)


def _render(service):
    st.header(SERVICE)
    sites = service.sites()
    if not sites:
        st.info('El servicio no está asignado o no tenés una sede habilitada.')
        return
    actor = service.actor()
    key = 'bi_'+service.client+'_'+actor['username']
    site = st.selectbox('Sede', sites, key=key+'_site')
    repo = service.repository(site)
    repo.display_client = service.client + " · " + site
    st.caption('Datos de '+service.client+' · '+site+'. IA y conectores externos sin configurar. No se realizan envíos automáticos.')
    section = st.radio('Módulo BI + IA', ('Calendario', 'Seguimiento', 'Pedidos', 'Reportes / PDF', 'BI / Análisis', 'Fuentes y recomendaciones') + (('Radar de entorno',) if actor['role'] in ADMINS else ()), key=key+'_section', horizontal=True)
    if section == 'Radar de entorno':
        from am_hub_bi_radar_ui import render_radar
        from am_hub_bi_radar_provider import configured_provider
        provider = None
        try:
            provider = configured_provider(st.secrets.get('bi_radar', {}))
        except Exception:
            pass  # Missing/invalid secure configuration is closed, never printed.
        render_radar(service, site, provider, provider is not None)
    elif section in ('Calendario', 'Seguimiento', 'Reportes / PDF'):
        calendar_view(repo, client_section={'Reportes / PDF':'Reportes'}.get(section, section),
                      reports=section == 'Reportes / PDF',
                      legacy=None, materials=lambda: [],
                      sources=lambda period: dict(legacy=[], campaigns=[], milestones=[], recordings=[], previous=[]))
    elif section == 'Pedidos':
        if repo.access.role == 'cliente':
            with st.form(key+'_request_'+site, clear_on_submit=True):
                title = st.text_input('Tema o título', max_chars=160)
                detail = st.text_area('Detalle', max_chars=2000)
                if st.form_submit_button('Enviar pedido al equipo'):
                    request_content(repo, title, detail)
                    st.success('Pedido registrado en Seguimiento. No se envió correo.')
        else:
            st.info('Los pedidos del cliente se registran como tarjetas en Seguimiento.')
    else:
        revision, row = analysis(repo)
        if repo.access.role == 'staff':
            with st.expander('Cargar análisis y fuente'):
                with st.form(key+'_analysis_'+site):
                    current = row or {}
                    title = st.text_input('Título del análisis', value=current.get('title',''), max_chars=160)
                    metric = st.text_input('Indicador', value=current.get('metric',''), max_chars=160)
                    value = st.number_input('Valor observado', min_value=0.0, value=float(current.get('value',0)))
                    source = st.text_input('Fuente HTTPS verificable', value=current.get('source',''))
                    recommendation = st.text_area('Recomendación y fundamento (carga manual)', value=current.get('recommendation',''), max_chars=4000)
                    shared = st.checkbox('Compartir este análisis con la sede')
                    if st.form_submit_button('Guardar análisis'):
                        save_analysis(repo,title,metric,value,source,recommendation,revision,shared)
                        st.rerun()
        if not row:
            st.info('Todavía no hay datos ni fuentes compartidas. El equipo puede cargarlos y documentar su origen.')
            return
        st.subheader(row['title'])
        st.write(row['metric']+': '+str(row['value']))
        st.link_button('Consultar fuente', row['source'])
        st.write(row['recommendation'])
        st.caption('Análisis manual · '+row['at'])
        if section == 'BI / Análisis':
            percent = st.slider('Escenario de variación (%)', -100, 200, 0, key=key+'_scenario_'+site)
            st.metric('Escenario calculado', round(row['value']*(1+percent/100),2))
            st.caption('Simulación matemática sobre el dato observado; no es un pronóstico de IA.')
        import base64
        encoded = base64.b64encode(analysis_pdf(repo)).decode('ascii')
        st.markdown('<a download="analisis-bi.pdf" href="data:application/pdf;base64,'+encoded+'">Descargar análisis PDF</a>', unsafe_allow_html=True)
