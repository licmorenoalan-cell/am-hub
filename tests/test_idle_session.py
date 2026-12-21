from pathlib import Path

from streamlit.proto.WidgetStates_pb2 import WidgetStates
from streamlit.testing.v1 import AppTest

from am_hub_idle_session import EXPIRED, IDLE_SECONDS, LAST, _guard


def test_idle_deadline_slides_only_on_activity():
    state = {"auth": True, LAST: 0}
    assert IDLE_SECONDS == 600
    assert _guard(state, 590, {"kind": "expired"})
    assert state[LAST] == 0
    assert _guard(state, 595, {"kind": "activity", "age": 5})
    assert state[LAST] == 590
    assert _guard(state, 1189)
    assert not _guard(state, 1190, {"kind": "activity", "age": 0})
    assert state == {EXPIRED: True}


def test_remember_me_policy_is_unchanged():
    state = {"auth": True, "auth_persistent": True, LAST: 0, "auth_cookie_exp": 3000}
    assert _guard(state, 1500)
    assert state["auth_cookie_exp"] == 3000


def test_app_login_activity_expiration_and_logout(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("AM_HUB_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("AM_HUB_DATA_DIR", str(tmp_path))
    monkeypatch.chdir(Path(__file__).resolve().parents[1])
    # Do not allow this test to fall back to any locally saved production URL.
    import streamlit as st
    monkeypatch.setattr(st, "secrets", {})
    (tmp_path / "usuarios.csv").write_text(
        "username,password,role,name,cliente,activo,idioma\n"
        "demo,OnlyTest123,admin_general,Demo,,Si,es\n", encoding="utf-8"
    )
    app = AppTest.from_file("app.py", default_timeout=25)
    app.run()

    def login():
        app.text_input(key="login_username").set_value("demo")
        app.text_input(key="login_password").set_value("OnlyTest123")
        app.button(key="login_button").click().run()
        assert not app.exception
        assert app.session_state["username"] == "demo"

    login()
    last = app.session_state[LAST]
    app._run()  # No replay of stale login widgets seen before st.rerun().
    assert app.session_state[LAST] == last
    app.session_state[LAST] = last - IDLE_SECONDS
    app._run()
    assert app.session_state[EXPIRED]
    assert not app.session_state["auth"]
    assert any("inactividad" in item.value for item in app.info)
    login()
    app._run()
    logout = next(button for button in app.sidebar.button if button.label == "Cerrar sesión")
    app._run(widget_state=WidgetStates(widgets=[logout.click()._widget_state]))
    assert not app.session_state["auth"]
    assert app.text_input(key="login_username") is not None


def test_expired_widget_callback_does_not_run():
    test = AppTest.from_string("""
import streamlit as st
import time
from am_hub_idle_session import LAST, render
if 'auth' not in st.session_state and '_am_idle_expired' not in st.session_state:
    st.session_state.auth = True
    st.session_state[LAST] = time.monotonic()
render(st.session_state)
if st.session_state.get('auth'):
    st.button('Guardar', on_click=lambda: st.session_state.update(wrote=True))
""").run()
    test.session_state[LAST] -= IDLE_SECONDS
    test.button[0].click().run()
    assert "wrote" not in test.session_state
    assert test.session_state[EXPIRED]
