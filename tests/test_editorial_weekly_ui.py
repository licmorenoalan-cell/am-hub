"""Local Streamlit app test for the actual client calendar entry point."""
from streamlit.testing.v1 import AppTest

APP = """
import streamlit as st
from sqlalchemy import create_engine
from am_hub_editorial import Access, Editorial, META, planned_piece, now, week_start
from am_hub_editorial_workspace_tracking import calendar_view
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
FIXED = datetime(2026, 12, 20, 15, tzinfo=ZoneInfo("America/Argentina/Buenos_Aires"))

@st.cache_resource
def fixture():
    engine = create_engine('sqlite://', connect_args={'check_same_thread':False},
        poolclass=__import__('sqlalchemy').pool.StaticPool)
    META.create_all(engine)
    name = 'Cuenta Piloto QA'
    staff = Editorial(engine, Access('Staff','staff',(name,)), name)
    client = Editorial(engine, Access('Client','cliente',(name,)), name)
    day = FIXED + timedelta(days=1)
    for title, channel, fmt, link in [
        ('Saludo semanal','Instagram','Story','https://canva.link/saludo'),
        ('Post profesional','LinkedIn','Placa','https://canva.link/profesional'),
    ]:
        ident = staff.save_piece(planned_piece(title, day, channel, fmt, 'copy', link))
        staff.transition([(ident,1)], 'Enviado')
    private = staff.save_piece(planned_piece('Borrador privado', day, 'Instagram', 'Feed', 'No visible', ''))
    assert private
    return client

def run_client():
    with patch('am_hub_editorial_workspace_requests.now', lambda: FIXED):
        calendar_view(fixture(), client_section='Calendario')
run_client()
"""

def shown(app, label):
    return [el for el in app.button if el.label == label]


def test_client_week_calendar_reviews_and_direct_link(monkeypatch):
    monkeypatch.setenv('AM_HUB_EDITORIAL_WEEKLY_CLIENTS', 'Cuenta Piloto QA')
    app = AppTest.from_string(APP).run(timeout=15)
    assert not app.exception
    def markdown():
        return "\n".join(el.value for el in app.markdown)
    assert 'Calendario semanal' in markdown()
    assert all(f'am-board-day" role="heading" aria-level="3" aria-label="{day}' in markdown()
               for day in ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'])
    assert 'Saludo semanal' not in markdown()
    assert 'Post profesional' not in markdown()
    assert 'Borrador privado' not in markdown()
    assert not shown(app, "Revisar pieza")
    shown(app, "Aprobaciones")[0].click().run()
    assert "Instagram · Historia" in markdown()
    assert "LinkedIn · Placa" in markdown()
    assert "Borrador privado" not in markdown()
    assert "Ver pieza aprobada</a>" not in markdown()
    shown(app, "Revisar pieza")[0].click().run()
    assert not app.exception
    shown(app, "Aprobar versión")[0].click().run()
    shown(app, "Volver a Aprobaciones")[0].click().run()
    shown(app, "Revisar pieza")[0].click().run()
    app.text_area[0].set_value("Ajustar el texto")
    shown(app, "Pedir cambios")[0].click().run()
    shown(app, "Volver a Aprobaciones")[0].click().run()
    assert not shown(app, "Revisar pieza")
    assert not app.exception
    shown(app, "Calendario")[0].click().run()
    assert not app.exception
    next(el for el in app.selectbox if el.label == "Semana").select("2026-12-21").run()
    assert markdown().count("Ver pieza aprobada</a>") == 1
    assert "En revisión" not in markdown()
    assert "Cambios solicitados" not in markdown()
    assert "Borrador privado" not in markdown()


def test_staff_batch_pilot_can_preview_and_create_drafts():
    app = AppTest.from_string(APP.replace("return client", "return staff").replace(
        "\nrun_client()\n", """
from am_hub_editorial_workspace_requests import batch_editor
if not st.session_state.get('done'):
    batch_editor(fixture(), 'sandbox', lambda: st.session_state.__setitem__('done', True))
"""
    )).run(timeout=15)
    assert not app.exception
    app.text_area[0].set_value("2026-12-23 | IG | Historia | Validación")
    shown(app, "Validar y previsualizar")[0].click().run()
    assert len(app.dataframe) == 1
    shown(app, "Crear 1 borrador")[0].click().run()
    assert not app.exception
    assert not app.error and app.session_state["done"] is True


def test_admin_can_toggle_inside_private_service_card(monkeypatch):
    monkeypatch.delenv('AM_HUB_EDITORIAL_WEEKLY_CLIENTS', raising=False)
    script = APP.replace("return client", "return staff").replace("\nrun_client()\n", """
from am_hub_editorial_workspace_requests import service_view
from am_hub_editorial_service_plan import service_card
repo = fixture()
repo.calendar_admin_check = lambda: True
service_view(repo, 'test', repo.pieces, FIXED.date(), service_card(repo), expanded=True,
             summary_activity='', allow_weekly_control=True)
""")
    app = AppTest.from_string(script).run(timeout=15)
    assert not app.exception
    app.checkbox[0].check()
    shown(app, "Activar vista semanal y carga múltiple")[0].click().run()
    assert not app.exception and not app.error
    assert shown(app, "Desactivar vista semanal y carga múltiple")
    app.checkbox[0].check()
    shown(app, "Desactivar vista semanal y carga múltiple")[0].click().run()
    assert shown(app, "Activar vista semanal y carga múltiple")
