from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from streamlit.testing.v1 import AppTest

from am_hub_editorial import Access, Conflict, Editorial, META, TZ, planned_piece
from am_hub_editorial_changes_closure import register
from am_hub_editorial_publication_source import source
from test_editorial_weekly_ui import APP, shown


@pytest.mark.parametrize("state", ["Borrador", "Enviado", "Aprobado", "Aprobada con cambios", "Programado"])
def test_reschedule_keeps_version_state_approval_and_file(state):
    engine = create_engine("sqlite://")
    META.create_all(engine)
    staff = Editorial(engine, Access("Admin QA", "staff", ("QA",)), "QA")
    staff.calendar_admin_check = lambda: True
    client = Editorial(engine, Access("Cliente QA", "cliente", ("QA",)), "QA")
    # Scheduling requires a future date; keep this fixture independent of the run date.
    day = (datetime.now(TZ) + timedelta(days=2)).replace(hour=11, minute=0, second=0, microsecond=0)
    payload = b"\x89PNG\r\n\x1a\nfixture"
    args = planned_piece("Pieza QA", day, "Instagram", "Story", "Copy", "https://canva.link/qa")
    ident = staff.save_piece(args, media=("qa.png", "image/png", payload))
    if state != "Borrador":
        staff.transition([(ident, 1)], "Enviado")
    if state in ("Aprobado", "Programado"):
        client.transition([(ident, 2)], "Aprobado")
    if state == "Programado":
        staff.transition([(ident, 3)], "Programado")
    if state == "Aprobada con cambios":
        register(staff, ident, 2, 1, reason="Cambios aplicados QA", confirmed=True)
    old = staff.pieces()[0]
    staff.save_piece(old, ident, old["revision"])
    assert staff.pieces() == [old]
    moved = (day + timedelta(days=5, minutes=35)).isoformat(timespec="minutes")
    staff.save_piece(dict(old, scheduled=moved), ident, old["revision"])
    current = staff.pieces()[0]
    assert current["revision"] == old["revision"] + 1
    assert current["versions"] == [dict(old["versions"][0], scheduled=moved)]
    assert current["state"] == state and current["history"][:-1] == old["history"]
    event = current["history"][-1]
    assert (event["version"], event["actor"], event["scheduled_before"], event["scheduled_after"]) == (
        1, "Admin QA", old["scheduled"], moved)
    assert event["at"]
    if old["approved"]:
        assert source(staff, ident, current["revision"], 1)["payload"] == payload
    if state == "Borrador":
        assert not client.pieces()
    else:
        visible = client.pieces()[0]
        assert visible["scheduled"] == moved and visible["review_open"] == (state == "Enviado")
        assert visible["history"][-1] == event
    with pytest.raises(Conflict):
        staff.save_piece(old, ident, old["revision"])
    staff.save_piece(dict(current, scheduled=old["scheduled"], copy="Copy modificado"), ident, current["revision"])
    changed = staff.pieces()[0]
    assert changed["number"] == 2 and changed["state"] == "Borrador" and not changed["approved"]


@pytest.mark.parametrize("week_board", [True, False])
def test_marketing_calendar_entry_renders_staff_controls(week_board):
    import streamlit as st
    st.cache_resource.clear()
    script = APP.replace("    return client", """    p = next(p for p in staff.pieces() if p['title'] == 'Saludo semanal')
    client.transition([(p['id'], p['revision'])], 'Aprobado')
    return staff""").replace("calendar_view(fixture(), client_section='Calendario')",
                              f"calendar_view(fixture(), marketing=True, staff_weekly={week_board}, client_section='Calendario')")
    app = AppTest.from_string(script).run(timeout=15)
    def markup():
        return "\n".join(el.value for el in app.markdown)
    assert not app.exception
    assert ('am-board-day" role="heading"' in markup()) == week_board
    assert shown(app, "Nueva pieza")
    if week_board:
        app.selectbox(key="editorial_week_pick_Cuenta Piloto QA_True_False_marketing_2026-12-01").set_value("2026-12-21").run()
        assert "Borrador privado" in markup() and "am-board-network-" in markup()
        detail = next(b for b in shown(app, "Ver detalle") if b.proto.help == "Saludo semanal")
        detail.click().run()
        shown(app, "Editar")[0].click().run()
        next(field for field in app.date_input if field.label == "Fecha prevista").set_value(date(2026, 12, 22))
        shown(app, "Guardar cambios")[0].click().run()
        assert not app.exception and not app.error
        assert "Aprobado" in markup() and "v1" in markup()
        assert "21/12/2026 15:00 → 22/12/2026 15:00" in markup()
        assert shown(app, "Marcar programación interna")
    st.cache_resource.clear()
