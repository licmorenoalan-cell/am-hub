"""Isolated, in-memory editorial demo (no production configuration or imports)."""
from datetime import datetime, time, timedelta
from hashlib import sha256
from hmac import compare_digest

import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from am_hub_editorial import Access, Editorial, META, TZ, now, planned_piece, week_start
from am_hub_editorial_ui import calendar_view, report_view

st.set_page_config(page_title="AM Hub · Piloto editorial", layout="wide")
GATE = "88afbddf1d13fffc593283c8f8e53d257eb45df567fe3a09d0711c70009c98cd"
CLIENT = "Cuenta Demo Editorial"

if not st.session_state.get("pilot_access"):
    st.title("AM Hub · Piloto privado")
    with st.form("pilot_login", clear_on_submit=True):
        code = st.text_input("Código de vista previa", type="password", max_chars=80)
        if st.form_submit_button("Ingresar"):
            if compare_digest(sha256(code.strip().encode()).hexdigest(), GATE):
                st.session_state["pilot_access"] = True
                st.rerun()
            st.error("Código incorrecto.")
    st.stop()


def demo_engine():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    META.create_all(engine)
    staff = Editorial(engine, Access("Equipo demo", "staff", (CLIENT,)), CLIENT)
    day = week_start(now().date()) + timedelta(days=7)
    period = day.strftime("%Y-%m")
    staff.save_strategy(period, 0, dict(objective="Posicionar al estudio con contenido fácil de aplicar.",
                        audience="Dueños y equipos de pequeñas empresas", pillars="Guías, casos y preguntas frecuentes",
                        metrics="Guardados en Instagram y clics medidos en la web", owners="Equipo demo",
                        inputs="Validar guiones antes de grabar"), {day.isoformat(): {"Instagram": "Guías prácticas"}})
    staff.share_strategy(period, 1)
    for offset, title, channel, fmt in [(0, "Tres claves para ordenar el cierre", "Instagram", "Carrusel"),
                                        (2, "Qué revisar antes de preparar un informe", "LinkedIn", "Feed")]:
        stamp = datetime.combine(day + timedelta(days=offset), time(11), TZ)
        fields = planned_piece(title, stamp, channel, fmt,
                               "Un ejemplo de copy para revisar en el portal.\n\nContenido ficticio.")
        if stamp.strftime("%Y-%m") == period:
            fields["strategy"] = period
        ident = staff.save_piece(fields)
        staff.transition([(ident, 1)], "Enviado")
    start = datetime.combine(day + timedelta(days=1), time(10), TZ)
    shoot = staff.save_shoot(0, dict(title="Grabación de entrevistas", start=start.isoformat(),
                            end=(start+timedelta(hours=3)).isoformat(), mode="Presencial",
                            owner="Equipo demo", state="Confirmada", agenda="Dos entrevistas y tomas de apoyo."))
    staff.share_shoot(shoot, 1)
    return engine


if "pilot_engine" not in st.session_state:
    st.session_state["pilot_engine"] = demo_engine()
st.sidebar.title("AM Hub · Piloto")
st.sidebar.caption("Datos ficticios. Los cambios solo viven en esta sesión.")
role = st.sidebar.radio("Vista", ("Cliente", "Equipo"))
menu = st.sidebar.radio("Menú", ("Calendario", "Aprobaciones", "Reportes") if role == "Cliente"
                        else ("Contenidos", "Reportes"))
repo = Editorial(st.session_state["pilot_engine"],
                 Access("Alan · demo", "cliente" if role == "Cliente" else "staff", (CLIENT,)), CLIENT)
if menu == "Reportes":
    report_view(repo, lambda _: dict(legacy=[], campaigns=[], milestones=[], recordings=[], previous=[]))
else:
    calendar_view(repo, review_only=menu == "Aprobaciones")
