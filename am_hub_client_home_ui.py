"""Shared home components. No database/bootstrap or transport configuration."""
from datetime import timedelta
from uuid import uuid4
import html
from sqlalchemy.exc import SQLAlchemyError

from am_hub_weekly_requests import CATEGORIES, first_week, week_label, submit_weekly, own_requests


def weekly_requests(st, repo, *, preview=False):
    st.subheader("¿Qué te gustaría comunicar esta semana?")
    st.caption("Sumá novedades a las propuestas de la agencia. Planificamos con una semana completa de anticipación; enviar una solicitud no programa una publicación.")
    if preview:
        st.info("Las solicitudes se envían desde la cuenta cliente. Esta vista es de solo lectura.")
        return
    scope = f"weekly_request_{repo.client}_{repo.access.name}"
    try:
        rows = own_requests(repo)
    except PermissionError as exc:
        st.warning(str(exc))
        return
    st.session_state.setdefault(scope + '_token', str(uuid4()))
    if st.session_state.get(scope + '_sent'):
        st.success("Solicitud recibida por el equipo para " + st.session_state[scope + '_sent'] + ". No se publicó contenido ni se enviaron avisos externos.")
        if st.button("Enviar otra solicitud", key=scope+'_another'):
            st.session_state.pop(scope + '_sent', None)
            st.session_state[scope + '_token'] = str(uuid4())
            st.rerun()
    else:
        start = first_week()
        with st.form(scope + '_form'):
            week = st.selectbox("Semana objetivo", [(start + timedelta(weeks=i)).isoformat() for i in range(52)], format_func=week_label)
            category = st.selectbox("Categoría", CATEGORIES)
            detail = st.text_area("¿Qué necesitás comunicar?", max_chars=2000)
            if st.form_submit_button("Enviar solicitud", type="primary"):
                try:
                    submit_weekly(repo, week, category, detail, st.session_state[scope+'_token'])
                except (PermissionError, ValueError) as exc:
                    st.error(str(exc))
                except SQLAlchemyError:
                    st.error("No pudimos confirmar la solicitud. Conservá el formulario y reintentá; no se duplicará el mismo envío.")
                else:
                    st.session_state[scope+'_sent'] = week_label(week)
                    st.rerun()
    st.markdown("### Mis solicitudes por semana")
    if not rows:
        st.caption("Todavía no enviaste solicitudes semanales.")
    current = None
    for row in rows:
        request = row['content_request']
        if request['week'] != current:
            current = request['week']
            st.markdown("**" + week_label(current) + "**")
        with st.container(border=True):
            st.text(request['category'] + " · " + row['state'])
            st.markdown('<div style="white-space:pre-wrap;overflow-wrap:anywhere">' + html.escape(request['detail']) + '</div>', unsafe_allow_html=True)


def attention_panel(st, cliente, approvals, reviews, deliveries, materials, *, checked=True, preview=False):
    st.subheader("¿Qué necesita tu atención?")
    if not checked:
        st.caption("No pudimos comprobar todos los pendientes editoriales en este momento.")
    def go(label, key, destination, ident=None):
        if st.button(label, key=key, disabled=preview):
            st.session_state['menu_cliente_destino'] = destination
            if ident:
                st.session_state['client_tracking_destination'] = (cliente, ident)
            st.rerun()
    with st.container(border=True):
        st.markdown("### Piezas por aprobar")
        st.write(f"{len(approvals)} pieza(s) listas para autorizar." if approvals else "No hay piezas por aprobar.")
        if approvals:
            go("Revisar piezas", "inicio_aprobaciones", "Aprobaciones")
    with st.container(border=True):
        st.markdown("### Tarjetas en revisión")
        if not reviews:
            st.caption("No hay tarjetas en revisión.")
        for row in reviews:
            st.text(row['title'])
            go("Ver tarjeta", "inicio_revision_"+row['id'], "Seguimiento", row['id'])
    if deliveries or materials:
        with st.container(border=True):
            st.markdown("### Insumos pendientes")
            if materials:
                st.write(f"{len(materials)} pedido(s) de material")
                go("Ver pedidos de material", "inicio_materiales", "Materiales")
            for row in deliveries:
                st.text(row['title'])
                go("Ver solicitud de insumo", "inicio_insumo_"+row['id'], "Seguimiento", row['id'])
