"""Cancelled pieces are archival, not calendar work; role/version boundaries stay intact."""
from datetime import date

import pytest
from sqlalchemy import create_engine
from streamlit.testing.v1 import AppTest

from am_hub_editorial import Access, Editorial, META, planned_piece, quota_rows
from am_hub_editorial_period import calendar_status_visible
from test_editorial_weekly_ui import APP, shown


@pytest.fixture(autouse=True)
def isolated_cache():
    import streamlit as st
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


CANCELLED_DATA = """
    gone = staff.save_piece(planned_piece('Cancelada compartida QA', day, 'Web', 'Novedad', 'c', ''))
    staff.transition([(gone,1)], 'Enviado')
    staff.transition([(gone,2)], 'Cancelado')
    unshared = staff.save_piece(planned_piece('Cancelada privada QA', day, 'Facebook', 'Feed', 'p', ''))
    staff.transition([(unshared,1)], 'Cancelado')
    old = staff.save_piece(planned_piece('Versión pública retirada QA', day, 'Instagram', 'Story', 'original', ''))
    staff.transition([(old,1)], 'Enviado')
    staff.save_piece(planned_piece('Reemplazo privado QA', day, 'Instagram', 'Story', 'nuevo copy secreto', ''), old, 2)
    staff.transition([(old,3)], 'Cancelado')
    adopted = staff.import_legacy(planned_piece('Copia retirada QA', day, 'LinkedIn', 'Feed', 'copia', ''), 'old-copy')
    staff.transition([(adopted,1)], 'Enviado')
    staff.transition([(adopted,2)], 'Cancelado')
    other = Editorial(engine, Access('Other','staff',('Other',)), 'Other')
    foreign = other.save_piece(planned_piece('Otra cuenta QA', day, 'Instagram', 'Story', '', ''))
    other.transition([(foreign,1)], 'Enviado')
    other.transition([(foreign,2)], 'Cancelado')
"""

LEGACY = """lambda: __import__('pandas').DataFrame([
    dict(id='old-copy', fecha='2026-12-21', canal='LinkedIn', formato='Feed',
         estado='Publicado', tema='Original no debe resurgir QA'),
    dict(id='legacy-cancel', fecha='2026-12-21', canal='Instagram', formato='Story',
         estado=' Anulado ', tema='Anulada anterior QA'),
    dict(id='legacy-undated', fecha='', canal='Instagram', formato='Story',
         estado='Cancelada', tema='Anulada sin fecha QA'),
    dict(id='legacy-active', fecha='2026-12-21', canal='Instagram', formato='Story',
         estado='Publicado', tema='Publicada anterior QA')
])"""


def test_cancel_aliases_only_visible_via_explicit_staff_filter():
    for cancelled in ("Cancelado", "Anulado", " CANCELADA ", "Anulada"):
        assert not calendar_status_visible(cancelled)
        assert not calendar_status_visible(cancelled, staff=True)
        assert calendar_status_visible(cancelled, staff=True, selected=["Cancelado"])
        assert not calendar_status_visible(cancelled, selected=["Cancelado"])
    assert calendar_status_visible("Aprobado")
    assert not calendar_status_visible("Revisión cerrada", cancelled=True)
    assert calendar_status_visible("Revisión cerrada")


@pytest.mark.parametrize("staff,board", [(True, True), (True, False), (False, True), (False, False)])
def test_calendar_hides_archived_cards_and_copied_legacy_rows(monkeypatch, staff, board):
    if board:
        monkeypatch.setenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS", "Cuenta Piloto QA")
    else:
        monkeypatch.delenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS", raising=False)
    script = APP.replace("    return client", CANCELLED_DATA + ("    return staff" if staff else "    return client"))
    mode = f"marketing={staff}, staff_weekly={board and staff},"
    script = script.replace("client_section='Calendario'", f"client_section='Calendario', {mode} legacy={LEGACY}")
    app = AppTest.from_string(script).run(timeout=15)
    scope = f"Cuenta Piloto QA_{staff}_False" + ("_marketing" if staff else "")
    # Staff horizontal defaults to a week; monthly paths allow Todo el mes.
    widget = f"editorial_week_pick_{scope}_2026-12-01"
    if board:
        app.selectbox(key=widget).set_value("2026-12-21").run()
    else:
        app.selectbox(key=widget).set_value("all").run()
    def markup():
        return "\n".join(m.value for m in app.markdown)
    assert not app.exception
    assert "Saludo semanal" in markup() and "Post profesional" in markup()
    for archived in ("Cancelada compartida QA", "Cancelada privada QA", "Versión pública retirada QA",
                     "Reemplazo privado QA", "Anulada anterior QA", "Anulada sin fecha QA",
                     "Original no debe resurgir QA", "Copia retirada QA", "Otra cuenta QA"):
        assert archived not in markup()
    app.session_state[f"editorial_filter_values_{scope}"] = {"net": [], "format": [], "state": ["Cancelado"]}
    app.run()
    assert not app.exception
    if staff:
        assert all(title in markup() for title in ("Cancelada compartida QA", "Cancelada privada QA",
                  "Reemplazo privado QA", "Copia retirada QA", "Anulada anterior QA", "Anulada sin fecha QA"))
        assert all(title not in markup() for title in ("Original no debe resurgir QA", "Otra cuenta QA", "Saludo semanal"))
    else:
        assert all(title not in markup() for title in ("Cancelada compartida QA", "Cancelada privada QA",
                  "Versión pública retirada QA", "Reemplazo privado QA", "Copia retirada QA", "Otra cuenta QA"))


def test_cancel_action_leaves_agenda_and_archive_still_has_history(monkeypatch):
    monkeypatch.setenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS", "Cuenta Piloto QA")
    script = APP.replace("    return client", "    return staff").replace(
        "client_section='Calendario'", "client_section='Calendario', marketing=True, staff_weekly=True")
    app = AppTest.from_string(script).run(timeout=15)
    scope = "Cuenta Piloto QA_True_False_marketing"
    app.selectbox(key=f"editorial_week_pick_{scope}_2026-12-01").set_value("2026-12-21").run()
    assert len(shown(app, "Ver detalle")) == 3
    shown(app, "Ver detalle")[0].click().run()
    assert shown(app, "Volver a la agenda")
    shown(app, "Anular pieza")[0].click().run()
    shown(app, "Confirmar cancelación")[0].click().run()
    assert not app.exception
    assert not shown(app, "Volver a la agenda") and len(shown(app, "Ver detalle")) == 2
    app.session_state[f"editorial_filter_values_{scope}"] = {"net": [], "format": [], "state": ["Cancelado"]}
    app.run()
    assert len(shown(app, "Ver detalle")) == 1
    shown(app, "Ver detalle")[0].click().run()
    assert not app.exception and not shown(app, "Anular pieza")
    assert any("Historial y versiones" == e.label for e in app.expander)
    assert any("Cancelado" in m.value for m in app.markdown)


def test_projection_does_not_change_archived_storage_history_or_counts():
    from datetime import datetime
    engine = create_engine("sqlite://")
    META.create_all(engine)
    staff = Editorial(engine, Access("s", "staff", ("qa",)), "qa")
    client = Editorial(engine, Access("c", "cliente", ("qa",)), "qa")
    day = datetime(2027, 1, 5, 10)
    ident = staff.save_piece(planned_piece("original", day, "Instagram", "Story", "copy", ""))
    staff.transition([(ident,1)], "Enviado")
    staff.save_piece(planned_piece("private replacement", day, "Instagram", "Story", "secret", ""), ident, 2)
    staff.transition([(ident,3)], "Cancelado")
    private = client.pieces()[0]
    projected = client.pieces(calendar_context=True)[0]
    assert private["title"] == projected["title"] == "original"
    assert private["state"] == projected["state"] == "Revisión cerrada"
    assert private["revision"] is None and projected["revision"] is None
    assert "calendar_cancelled" not in private and projected["calendar_cancelled"] is True
    assert projected["history"] == private["history"] and len(projected["versions"]) == 1
    assert "private replacement" not in repr(projected) and "secret" not in repr(projected)
    saved = staff.pieces()[0]
    assert saved["title"] == "private replacement" and saved["state"] == "Cancelado"
    assert any(e["action"] == "Cancelado" for e in saved["history"])
    assert quota_rows([saved],date(2027,1,1),date(2027,1,31),{}) == []


def test_legacy_customer_calendar_hides_archived_rows_and_counts():
    script = """
import ast
from pathlib import Path
import streamlit as st
import pandas as pd
def header(*args): pass
def status_badge(value): return value
def filter_cliente(df, name): return df[df['cliente']==name]
source = Path('app.py').read_text()
node = next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='render_calendario_legacy')
exec(compile(ast.Module(body=[node],type_ignores=[]),'legacy calendar','exec'))
df = pd.DataFrame([
    dict(cliente='QA',fecha='2026-12-21',canal='Instagram',formato='Post',tema='Histórico retirado',estado='Anulado'),
    dict(cliente='QA',fecha='2026-12-21',canal='Web',formato='Post',tema='Cancelada',estado='Cancelada'),
    dict(cliente='QA',fecha='2026-12-21',canal='Instagram',formato='Post',tema='Vigente',estado='Publicado'),
])
render_calendario_legacy('QA',df)
"""
    app = AppTest.from_string(script).run(timeout=15)
    assert not app.exception
    assert app.metric[0].value == "1"
    assert app.dataframe[0].value["tema"].tolist() == ["Vigente"]
    assert all("Anulado" not in v for v in app.selectbox[1].options)
