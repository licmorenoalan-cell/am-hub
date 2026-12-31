"""Month selector prioritizes current/upcoming months, without changing reports."""
from datetime import date
import pytest
from streamlit.testing.v1 import AppTest
from am_hub_editorial_period import calendar_month_options, month_options
from test_editorial_weekly_ui import APP, shown

def test_calendar_month_order_retains_complete_range_and_archive():
    today=date(2026,12,31)
    exceptions=[date(2023,1,5), date(2029,2,2), date(2026,12,5)]
    current=date(2026,12,1)
    available=calendar_month_options(today,exceptions)
    assert available[0]==current
    assert available[1:3]==[date(2027,1,1),date(2027,2,1)]
    future=[month for month in available if month>current]
    past=[month for month in available if month<current]
    assert available==[current,*sorted(future),*sorted(past,reverse=True)]
    assert set(available)==set(month_options(today,exceptions))
    assert future[-1]==date(2029,2,1) and past[-1]==date(2023,1,1)
    assert month_options(today,exceptions)[0]==date(2029,2,1)  # reports unchanged

@pytest.mark.parametrize("staff_view",[True,False])
def test_calendar_month_dropdown_default_and_preserves_selection_on_open_back(staff_view, monkeypatch):
    monkeypatch.setenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS","Cuenta Piloto QA")
    script=APP.replace("    return client", """    from datetime import datetime
    jan=datetime(2027,1,2,11,tzinfo=ZoneInfo('America/Argentina/Buenos_Aires'))
    next_piece=staff.save_piece(planned_piece('Enero QA',jan,'Instagram','Feed','copy',''))
    staff.transition([(next_piece,1)],'Enviado')
    return WHO""".replace("WHO","staff" if staff_view else "client"))
    script=script.replace("calendar_view(fixture(), client_section='Calendario')",
        f"calendar_view(fixture(), marketing={staff_view}, staff_weekly={staff_view}, client_section='Calendario')")
    app=AppTest.from_string(script).run(timeout=20)
    scope=f"Cuenta Piloto QA_{staff_view}_False"+("_marketing" if staff_view else "")
    widget=f"editorial_month_pick_{scope}"
    picker=app.selectbox(key=widget)
    assert picker.value=="2026-12-01"
    assert picker.options[:3]==["Diciembre 2026","Enero 2027","Febrero 2027"]
    assert picker.options[12:15]==["Diciembre 2027","Noviembre 2026","Octubre 2026"]
    picker.set_value("2027-01-01").run(timeout=20)
    assert not app.exception
    assert app.selectbox(key=widget).value=="2027-01-01"
    assert app.session_state[f"editorial_month_value_{scope}"]==date(2027,1,1)
    assert shown(app,"Ver detalle")
    next(b for b in shown(app,"Ver detalle") if b.proto.help=="Enero QA").click().run(timeout=20)
    shown(app,"Volver a la agenda")[0].click().run(timeout=20)
    assert not app.exception
    assert app.selectbox(key=widget).value=="2027-01-01"
    app.selectbox(key=widget).set_value("2026-11-01").run(timeout=20)
    app.run(timeout=20)
    assert app.selectbox(key=widget).value=="2026-11-01"

def test_calendar_selection_survives_month_rollover(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    monkeypatch.setenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS","Cuenta Piloto QA")
    script=APP.replace("lambda: FIXED", "lambda: st.session_state.get('fixture_clock',FIXED)")
    app=AppTest.from_string(script).run(timeout=20)
    widget="editorial_month_pick_Cuenta Piloto QA_False_False"
    app.selectbox(key=widget).set_value("2027-01-01").run(timeout=20)
    app.session_state["fixture_clock"]=datetime(2027,2,1,12,tzinfo=ZoneInfo("America/Argentina/Buenos_Aires"))
    app.run(timeout=20)
    assert not app.exception
    assert app.selectbox(key=widget).options[0]=="Febrero 2027"
    assert app.selectbox(key=widget).value=="2027-01-01"
