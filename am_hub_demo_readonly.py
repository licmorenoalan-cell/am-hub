"""Isolated preview. No production accounts, tables, APIs, media or write callbacks."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import hmac
import os
from datetime import date, datetime, timezone

import streamlit as st

from am_hub_editorial_workspace_requests import card_meta, render_pdf, tracking_card

SCHOOLS = ("Colegio Demo Norte", "Colegio Demo Sur")
PERIOD = "2027-03"
PIECES = (
    (0, 2, "Web", "Novedad", "Cómo elegir jardín: horarios, adaptación y visitas", "Publicado"),
    (1, 4, "Instagram", "Reel", "Qué preguntar en una visita de primaria", "Publicado"),
    (0, 10, "Instagram", "Carrusel", "Cómo es el ingreso a secundaria", "Programado"),
    (1, 12, "Web", "Novedad", "Preguntas frecuentes sobre el pase de colegio", "Enviado"),
    (0, 16, "Mailing", "Circular", "Invitación a conocer el nivel inicial", "Programado"),
    (1, 19, "LinkedIn", "Publicación", "Del trabajo de prensa a la web institucional", "Aprobado"),
)
TRACKS = (
    (0, 6, "Mapa de consultas de admisión en la zona", "En curso", 60, "Cruzar preguntas de familias con búsquedas por nivel y barrio."),
    (1, 12, "Preguntas frecuentes para el pase de colegio", "En revisión", 85, "Revisar lenguaje, datos de contacto y llamado a agendar una visita."),
    (0, 19, "Inventario de notas de prensa", "Autorizado", 100, "Identificar notas que ameriten enlace desde la web institucional."),
    (1, 24, "Medición de consultas y visitas", "Pendiente", 0, "Acordar definiciones y fuente para los indicadores de admisiones."),
)
SOURCES = (
    ("Admisiones", "Interna · CSV de muestra", "Consultas, visitas y solicitudes", "Simulada"),
    ("Agencia de pauta", "Proveedor · archivo de muestra", "Inversión y contactos por campaña", "Simulada"),
    ("Web / Search Console", "Externa · conector propuesto", "Consultas, clics y páginas", "No conectado"),
    ("Notas de prensa", "Externa · registro de muestra", "Temas, medios y enlaces", "Simulada"),
)
INSIGHTS = (
    (0, "Jardín · Zona Norte", "Familias en etapa de ingreso", "Horarios y adaptación", "Ficha de nivel inicial + guía de primera visita", "Consultas / visitas agendadas"),
    (1, "Primaria · Zona Sur", "Familias que evalúan un pase", "Vacantes y entrevistas", "FAQ de pases + formulario de consultas", "Solicitudes de entrevista"),
    (0, "Secundaria · Zona Norte", "Familias cerca del cambio de nivel", "Orientación y continuidad", "Página de propuesta académica + notas de prensa relacionadas", "Consultas por nivel"),
)
SIGNALS = ((82, 23, 9), (56, 17, 7))
SESSION = "_am_preview_only_grant"
DISPLAY_LABEL = "_am_preview_display_label"
INVITATIONS = Path(__file__).with_name("am_hub_demo_invitation.json")
DEFAULT_LABEL = "Demo para redes educativas"


def access_config():
    """Allow local environment values or deployment secrets. Never any default access."""
    digest = os.getenv("AM_READONLY_DEMO_SHA256", "")
    expires = os.getenv("AM_READONLY_DEMO_EXPIRES", "")
    if not digest or not expires:
        try:
            values = st.secrets.get("readonly_demo", {})
            digest = digest or values.get("key_sha256", "")
            expires = expires or values.get("expires_utc", "")
        except FileNotFoundError:
            pass
    if not digest and not expires and INVITATIONS.is_file():
        try:
            invite = json.loads(INVITATIONS.read_text(encoding="utf-8"))
            digest, expires = invite.get("key_sha256", ""), invite.get("expires_utc", "")
        except (OSError, ValueError, AttributeError):
            pass
    return str(digest), str(expires)


def active(digest, expires, now=None):
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        return False
    try:
        dt = datetime.fromisoformat(expires.replace("Z", "+00:00"))
        return dt.tzinfo is not None and (now or datetime.now(timezone.utc)) < dt
    except ValueError:
        return False


def proof(code):
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def grant_for(digest, expires):
    return (digest, expires)


def invite_label(code):
    try:
        prefix, label, nonce = code.split(".", 2)
        if prefix == "am1" and len(nonce) >= 40:
            name = base64.urlsafe_b64decode(label + "=" * (-len(label) % 4)).decode("utf-8")
            if 1 <= len(name) <= 52 and all(c.isalnum() or c in " &.-" for c in name):
                return name
    except (ValueError, UnicodeError):
        pass
    return DEFAULT_LABEL


def guard():
    digest, expires = access_config()
    if not active(digest, expires):
        st.session_state.pop(SESSION, None)
        st.session_state.pop(DISPLAY_LABEL, None)
        st.info("La demostración de solo lectura no está habilitada o venció.")
        return False
    expected = grant_for(digest, expires)
    if st.session_state.get(SESSION) == expected:
        if st.sidebar.button("Salir de la demo", key="_demo_logout"):
            st.session_state.pop(SESSION, None)
            st.session_state.pop(DISPLAY_LABEL, None)
            st.rerun()
        return True
    with st.form("_demo_login", clear_on_submit=True):
        code = st.text_input("Clave temporal de invitado", type="password", max_chars=128)
        submitted = st.form_submit_button("Entrar a la demo")
    if submitted:
        if hmac.compare_digest(digest, proof(code)):
            st.session_state[SESSION] = expected
            st.session_state[DISPLAY_LABEL] = invite_label(code)
            st.rerun()
        else:
            st.error("Clave incorrecta o vencida.")
    return False


def selected_rows(rows, school):
    return tuple(r for r in rows if school == "Toda la red" or SCHOOLS[r[0]] == school)


def report_data(school):
    grouped = {}
    for i, day, channel, fmt, title, state in selected_rows(PIECES, school):
        row = grouped.setdefault((channel, fmt), dict(canal=channel, formato=fmt, planificado=0, publicado=0, pendiente=0))
        row["planificado"] += 1
        row["publicado"] += state == "Publicado"
        row["pendiente"] += state != "Publicado"
    applicable = (0, 1) if school == "Toda la red" else (SCHOOLS.index(school),)
    counts = tuple(sum(SIGNALS[i][n] for i in applicable) for n in range(3))
    notes = ("DEMO · Datos ficticios, sin información de clientes reales.\n"
             f"Alcance de la muestra: {school}. "
             f"{counts[0]} consultas, {counts[1]} visitas agendadas y {counts[2]} solicitudes en datos sintéticos de admisiones.\n"
             "Próximo paso propuesto: convertir preguntas frecuentes de familias en mejoras web, contenidos y piezas medibles.")
    return {"version": "Demo", "notes": notes, "manual": [], "auto": {
        "calendar": list(grouped.values()), "historical_calendar": {}, "pieces": [], "campaigns": [],
        "milestones": [], "recordings": [], "shoots": [], "metrics": [], "previous": [], "missing": [],
    }}


def report_bytes(school, label=DEFAULT_LABEL):
    return render_pdf(label + " | Demostración con datos ficticios", PERIOD, report_data(school), client_view=True)


def calendar(school):
    st.subheader("Calendario de contenido")
    st.caption("Marzo 2027 · Agenda de ejemplo")
    time = st.radio("Vista", ("Mes", "1–7 mar", "8–14 mar", "15–21 mar"), horizontal=True, key="_demo_week")
    windows = {"Mes": (1, 31), "1–7 mar": (1, 7), "8–14 mar": (8, 14), "15–21 mar": (15, 21)}
    lo, hi = windows[time]
    rows = [row for row in selected_rows(PIECES, school) if lo <= row[1] <= hi]
    if not rows:
        st.info("No hay piezas de ejemplo en este tramo.")
    for i, day, channel, fmt, title, state in rows:
        with st.container(border=True):
            card_meta(channel, state, title=title)
            st.caption(f"{day:02d}/03/2027 · {SCHOOLS[i]} · {fmt}")


def tracking(school):
    st.subheader("Seguimiento")
    st.caption("Mismas tarjetas del espacio editorial de AM Hub, sin acciones de edición ni aprobación.")
    states = ("Todas", "En curso", "En revisión", "Autorizado", "Pendiente")
    status = st.radio("Estado", states, horizontal=True, key="_demo_state")
    scope = "_demo_readonly"
    selection = st.session_state.get("track_detail_" + scope)
    if selection:
        st.button("Volver al seguimiento", key="_demo_track_back", on_click=st.session_state.pop,
                  args=("track_detail_" + scope, None))
    visible = [(n, row) for n, row in enumerate(TRACKS)
               if (school == "Toda la red" or SCHOOLS[row[0]] == school)
               and (status == "Todas" or row[3] == status)]
    if not visible:
        st.info("No hay tarjetas de ejemplo para estos filtros.")
    for n, (i, day, title, state, progress, step) in visible:
        ident = f"sample-{n}"
        row = dict(id=ident, revision=1, owner="Equipo AM", request_text="", received=False,
                   responsible="demo-team", state=state, title=title, due=f"2027-03-{day:02d}", progress=progress,
                   updated="2027-03-01T12:00:00", step=step, resources=(), answers=())
        tracking_card(None, scope, row, False, {"demo-team": ("Equipo de proyecto", "AM Consultora")}, readonly=True)


def intelligence(school):
    st.subheader("Inteligencia de mercado")
    st.caption("Ejemplos simulados: no son conclusiones de mercado ni mediciones reales.")
    st.markdown("**Entorno: de la señal a una acción**")
    target = st.selectbox("Nivel educativo", ("Todos", "Jardín", "Primaria", "Secundaria"), key="_demo_level")
    for i, segment, audience, question, action, kpi in selected_rows(INSIGHTS, school):
        if target != "Todos" and not segment.startswith(target):
            continue
        with st.container(border=True):
            st.markdown(f"**{segment} · {question}**")
            st.caption(audience)
            st.write(f"Acción propuesta: {action}.")
            st.write(f"Medir: {kpi}.")
    st.markdown("**Visibilidad en búsquedas y asistentes de IA**")
    st.write("Prueba futura: repetir consultas por zona y nivel, registrar fecha, buscador o asistente y fuentes citadas; comparar si aparecen la red, cada colegio y la prensa institucional.")
    st.markdown("**Datos internos y de proveedores**")
    st.dataframe([dict(zip(("Origen", "Tipo", "Qué aporta", "Estado"), row)) for row in SOURCES],
                 hide_index=True, use_container_width=True)
    st.caption("Para empezar: importar archivos con período, colegio, proveedor y fuente. Automatizar por API solo cuando esté claro qué datos aportan y haya autorización.")
    data = report_data(school)
    st.write(data["notes"].splitlines()[1])


def reports(school):
    st.subheader("Reportería")
    st.caption("La descarga se genera en la sesión con el filtro actual. No publica ni guarda datos.")
    st.dataframe(report_data(school)["auto"]["calendar"], hide_index=True, use_container_width=True)
    import base64
    from streamlit.components.v1 import html
    if st.button("Generar PDF de ejemplo", key="_demo_pdf") and guard_download():
        payload = base64.b64encode(report_bytes(school, st.session_state.get(DISPLAY_LABEL, DEFAULT_LABEL))).decode("ascii")
        html(f'<a download="am-hub-demo-educacion-2027-03.pdf" href="data:application/pdf;base64,{payload}">Descargar PDF de ejemplo</a>', height=38)


def guard_download():
    digest, expires = access_config()
    return active(digest, expires) and st.session_state.get(SESSION) == grant_for(digest, expires)


def render():
    st.markdown("""<style>
      .am-ed-chip{display:inline-block;padding:.16rem .58rem;border-radius:999px;font-weight:650}
      .am-ed-meta{display:flex;gap:.55rem;flex-wrap:wrap;color:#33465d}
      .am-ed-title{font-size:1.18rem!important}
    </style>""", unsafe_allow_html=True)
    st.caption("AM HUB / ESPACIO DEMOSTRATIVO")
    allowed = guard()
    st.title(st.session_state.get(DISPLAY_LABEL, DEFAULT_LABEL) if allowed else DEFAULT_LABEL)
    st.info("Vista de invitado · Solo lectura · Datos ficticios. No está conectada a cuentas reales.")
    if not allowed:
        return
    school = st.selectbox("Ver datos de", ("Toda la red",) + SCHOOLS, key="_demo_school")
    tab = st.radio("Sección", ("Inicio", "Calendario", "Seguimiento", "Inteligencia", "Reportes"),
                   horizontal=True, key="_demo_section")
    if tab == "Inicio":
        st.subheader("De una pregunta de las familias a una decisión")
        st.write("Detectar qué buscan las familias por zona y nivel, convertirlo en una pieza o mejora web, seguir su avance y medir las consultas que genera.")
        st.markdown("**Ejemplo:** horarios y adaptación en jardín → guía para familias → seguimiento editorial → visitas agendadas.")
        st.caption("Recorrido recomendado: Inteligencia → Calendario → Seguimiento → Reportes.")
    else:
        {"Calendario": calendar, "Seguimiento": tracking, "Inteligencia": intelligence, "Reportes": reports}[tab](school)


if __name__ == "__main__":
    st.set_page_config(page_title="AM Hub | Demo educación", layout="wide")
    render()
