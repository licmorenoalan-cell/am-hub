"""Focused regression: calendar opens one authorized piece, returns to fresh agenda."""
import pytest
from streamlit.testing.v1 import AppTest
from test_editorial_weekly_ui import APP, shown

@pytest.mark.parametrize("staff_view", [False, True])
def test_calendar_open_avoids_full_piece_list_and_return_refreshes(staff_view, monkeypatch):
    monkeypatch.setenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS", "Cuenta Piloto QA")
    script=APP
    if staff_view:
        script=script.replace("    return client", "    return staff")
    script=script.replace("        calendar_view(fixture(), client_section='Calendario')", """        repo=fixture()
        with patch.object(repo, '_list', wraps=repo._list) as list_calls:
            calendar_view(repo, client_section='Calendario', marketing=STAFF, staff_weekly=STAFF)
        st.session_state['listed_kinds'] = [call.args[0] for call in list_calls.call_args_list]
""".replace("STAFF", "True" if staff_view else "False"))
    app=AppTest.from_string(script).run(timeout=20)
    assert not app.exception
    assert "piece" in app.session_state["listed_kinds"]
    if staff_view:
        app.selectbox(key="editorial_week_pick_Cuenta Piloto QA_True_False_marketing_2026-12-01").set_value("2026-12-21").run(timeout=20)
    next(b for b in shown(app,"Ver detalle") if b.proto.help=="Saludo semanal").click().run(timeout=20)
    assert not app.exception
    assert "piece" not in app.session_state["listed_kinds"]
    assert "shoot" not in app.session_state["listed_kinds"]
    assert "strategy" not in app.session_state["listed_kinds"]
    assert app.get("link_button")[0].label=="Abrir copia editable en Canva"
    shown(app,"Volver a la agenda")[0].click().run(timeout=20)
    assert not app.exception
    assert "piece" in app.session_state["listed_kinds"]
    assert shown(app,"Ver detalle")
