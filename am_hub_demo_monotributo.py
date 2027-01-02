"""Public example-only Monotributo simulator. No production dependencies or auth."""
from __future__ import annotations

import html
import hmac
import time
from pathlib import Path

import streamlit as st
from streamlit.components.v1 import html as component_html

MODE = "_am_mono_demo_mode"
GRANT = "_am_mono_demo_grant"
VERSION = "mono-2027-01-v3"
SESSION_SECONDS = 45 * 60
# Intentionally public examples, never privileged credentials. The account is
# not provisioned in production. The retired invalid-domain identifier remains
# reserved; the simpler alias may independently belong to a real user.
RETIRED_USERNAME = "monotributo-demo@am-hub.invalid"
EXAMPLE_USERNAME = "monotributo"
EXAMPLE_PASSWORD = "demo2027"
SOURCE = Path(__file__).with_suffix(".html")


def example_matches(username: str, password: str) -> bool:
    """Exact public sample match; no account lookup."""
    return hmac.compare_digest(username.encode("utf-8"), EXAMPLE_USERNAME.encode("utf-8")) and hmac.compare_digest(
        password.encode("utf-8"), EXAMPLE_PASSWORD.encode("utf-8")
    )


def reset():
    """Clear all prior auth, navigation or example state; stay in this simulator."""
    st.session_state.clear()
    st.session_state[MODE] = True


def valid_grant(grant, now: float) -> bool:
    return (
        isinstance(grant, tuple) and len(grant) == 3 and grant[0] == VERSION
        and type(grant[1]) in (int, float) and type(grant[2]) in (int, float)
        and grant[1] <= now < grant[2]
        and grant[2] - grant[1] == SESSION_SECONDS
    )


def enter() -> bool:
    if not st.session_state.get(MODE) or any(
        key in st.session_state for key in ("auth", "logged_in", "role", "username", "cliente")
    ):
        reset()
    now = time.monotonic()
    if valid_grant(st.session_state.get(GRANT), now):
        return True
    if GRANT in st.session_state:
        reset()
        st.info("La sesión de muestra venció. Volvé a ingresar.")
    st.title("AM Hub · Demo Monotributo")
    st.caption("Acceso público de ejemplo · Datos ficticios · Solo lectura")
    st.info("Ingresá únicamente las credenciales de demostración proporcionadas por AM Consultora. Nunca uses tu clave fiscal o credenciales reales.")
    with st.form("mono_demo_login", clear_on_submit=True):
        username = st.text_input("Usuario demo", max_chars=80)
        password = st.text_input("Clave demo", type="password", max_chars=80)
        submitted = st.form_submit_button("Ver la demo")
    if submitted:
        if example_matches(username, password):
            reset()
            now = time.monotonic()
            st.session_state[GRANT] = (VERSION, now, now + SESSION_SECONDS)
            st.rerun()
        else:
            st.error("Usuario o clave de demostración incorrectos.")
    return False


def iframe_html(source: str) -> str:
    """Static inner document, opaque sandbox origin, no top navigation or forms."""
    return (
        '<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<style>html,body{margin:0;width:100%;height:100%;overflow:hidden}'
        'iframe{width:100%;height:100%;display:block;border:0}</style>'
        '<iframe title="Demostración ficticia AM Hub Monotributo" '
        'sandbox="allow-scripts" referrerpolicy="no-referrer" '
        'allow="camera \'none\'; microphone \'none\'; geolocation \'none\'; payment \'none\'" '
        'srcdoc="' + html.escape(source, quote=True) + '"></iframe>'
    )


def render():
    if not enter():
        return
    st.caption("AM Hub · Simulación comercial independiente · Sólo datos ficticios.")
    st.button("Salir de la demo", on_click=reset)
    # Only this checked-in static HTML; no user data, query parameters, files,
    # credentials or remote URLs are interpolated. Nested sandbox is opaque.
    component_html(iframe_html(SOURCE.read_text(encoding="utf-8")), height=820, scrolling=False)
