"""Local Streamlit app test for the actual client calendar entry point."""
from streamlit.testing.v1 import AppTest
import pytest
import streamlit as st

@pytest.fixture(autouse=True)
def isolated_resource_cache():
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()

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


@pytest.mark.parametrize("decision", ["Autorizar", "Pedir cambios"])
def test_client_week_calendar_reviews_and_detail(monkeypatch, decision):
    monkeypatch.setenv('AM_HUB_EDITORIAL_WEEKLY_CLIENTS', 'Cuenta Piloto QA')
    app = AppTest.from_string(APP).run(timeout=15)
    assert not app.exception
    def markdown():
        return "\n".join(el.value for el in app.markdown)
    assert 'Calendario semanal' in markdown()
    assert all(f'am-board-day" role="heading" aria-level="3" aria-label="{day}' in markdown()
               for day in ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'])
    assert 'Saludo semanal' in markdown() and 'Post profesional' in markdown()
    assert 'Listo para autorizar' in markdown()
    assert 'Borrador privado' not in markdown()
    assert not shown(app, "Aprobaciones")
    assert 'href=' not in markdown()
    app.session_state['editorial_filter_values_Cuenta Piloto QA_False_False'] = {'net':['Instagram'], 'format':[], 'state':[]}
    app.run()
    shown(app, "Ver detalle")[0].click().run()
    assert not app.exception
    assert 'aspect-ratio:' not in markdown()  # No empty media placeholder.
    assert app.get('link_button')[0].label == 'Abrir copia editable en Canva'
    week = app.session_state['editorial_week_value_Cuenta Piloto QA_False_False']
    filters = dict(app.session_state['editorial_filter_values_Cuenta Piloto QA_False_False'])
    if decision == 'Pedir cambios':
        shown(app, decision)[0].click().run()
        assert app.error and shown(app, 'Volver a la agenda')
        assert not app.success
        app.text_area[0].set_value('Ajustar el texto')
    shown(app, decision)[0].click().run()
    assert not shown(app, 'Volver a la agenda') and app.success
    assert ('Autorizado' if decision == 'Autorizar' else 'Cambios solicitados') in markdown()
    assert app.session_state['editorial_week_value_Cuenta Piloto QA_False_False'] == week
    assert app.session_state['editorial_filter_values_Cuenta Piloto QA_False_False'] == filters
    assert 'Borrador privado' not in markdown()
    assert ('class="am-board-review-status am-board-authorized"' in markdown()) == (decision == 'Autorizar')
    assert not app.exception


def test_cancelled_and_foreign_pieces_absent_and_old_review_route_unified(monkeypatch):
    monkeypatch.setenv('AM_HUB_EDITORIAL_WEEKLY_CLIENTS', 'Cuenta Piloto QA')
    script = APP.replace('    return client', "    cancelled = staff.save_piece(planned_piece('Cancelada QA', day, 'Instagram', 'Feed', '', ''))\n    staff.transition([(cancelled,1)], 'Enviado')\n    staff.transition([(cancelled,2)], 'Cancelado')\n    other = Editorial(engine, Access('Other','staff',('Other',)), 'Other')\n    foreign = other.save_piece(planned_piece('Otra cuenta secreta', day, 'Instagram', 'Feed', '', ''))\n    other.transition([(foreign,1)], 'Enviado')\n    return client").replace("client_section='Calendario'", "review_only=True")
    app = AppTest.from_string(script).run(timeout=15)
    text = "\n".join(el.value for el in app.markdown)
    assert not app.exception
    assert 'Saludo semanal' in text
    assert all(secret not in text for secret in ('Cancelada QA', 'Otra cuenta secreta', 'Borrador privado'))
    assert len(shown(app, 'Ver detalle')) == 2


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


def test_no_file_or_link_and_closed_review_cannot_act(monkeypatch):
    monkeypatch.setenv('AM_HUB_EDITORIAL_WEEKLY_CLIENTS', 'Cuenta Piloto QA')
    script = APP.replace("'https://canva.link/saludo'", "''").replace("'https://canva.link/profesional'", "''")
    app = AppTest.from_string(script).run(timeout=15)
    shown(app, 'Ver detalle')[0].click().run()
    assert not app.exception and not app.get('link_button')
    assert not any('aspect-ratio:' in m.value for m in app.markdown)
    shown(app, 'Autorizar')[0].click().run()
    assert not shown(app, 'Autorizar') and not shown(app, 'Pedir cambios')


def test_board_chip_mapping_and_escaping():
    from am_hub_editorial_workspace_requests import board_piece_html
    for state, label in [('Enviado','Listo para autorizar'), ('Aprobado','Autorizado'),
                         ('Cambios solicitados','Cambios solicitados'), ('Programado','Programado'),
                         ('Publicado','Publicado'), ('Revisión cerrada','Revisión cerrada')]:
        markup, external = board_piece_html(dict(title='<script>QA</script>', channel='Instagram',
            format='Feed', scheduled='2026-12-21T10:00', state=state, url='https://canva.link/test', approved=True))
        assert label in markup and '&lt;script&gt;' in markup
        if state == "Enviado":
            assert "am-board-sent" in markup
        assert '<script>' not in markup and '<a ' not in markup and not external


def test_calendar_failure_keeps_detail_comment_and_week(monkeypatch):
    monkeypatch.setenv('AM_HUB_EDITORIAL_WEEKLY_CLIENTS','Cuenta Piloto QA')
    script=APP.replace('    return client', "    from sqlalchemy.exc import SQLAlchemyError\n    def fail(*args,**kwargs): raise SQLAlchemyError('synthetic failure')\n    client.transition=fail\n    return client")
    app=AppTest.from_string(script).run(timeout=15)
    before={k:app.session_state[k] for k in ('editorial_week_value_Cuenta Piloto QA_False_False',)}
    shown(app,'Ver detalle')[0].click().run()
    app.text_area[0].set_value('Comentario conservado')
    for action in ('Pedir cambios','Autorizar'):
        shown(app,action)[0].click().run()
        assert app.error and not app.success and shown(app,'Volver a la agenda')
        assert app.text_area[0].value=='Comentario conservado'
        assert all(app.session_state[k]==v for k,v in before.items())


def test_approval_origin_keeps_existing_detail(monkeypatch):
    monkeypatch.setenv('AM_HUB_EDITORIAL_WEEKLY_CLIENTS','Cuenta Piloto QA')
    app=AppTest.from_string(APP.replace("client_section='Calendario'",'review_only=True')).run(timeout=15)
    shown(app,'Ver detalle')[0].click().run()
    shown(app,'Autorizar')[0].click().run()
    assert shown(app,'Volver a la agenda') and not app.success


def test_board_draft_color_class_is_distinct_from_sent():
    from am_hub_editorial_workspace_requests import board_piece_html
    p=dict(title="QA",channel="Web",format="Novedad",scheduled="2026-12-21T10:00",
           state="Borrador")
    draft,_=board_piece_html(p,staff=True)
    sent,_=board_piece_html(dict(p,state="Enviado"),staff=True)
    assert "am-board-draft" in draft and "am-board-sent" not in draft
    assert "am-board-sent" in sent and "am-board-draft" not in sent
