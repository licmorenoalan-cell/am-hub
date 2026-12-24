"""A server-side idle deadline for non-persistent AM Hub sessions."""

import time
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from streamlit.runtime.scriptrunner import get_script_run_ctx

IDLE_SECONDS = 600
LAST = "_am_idle_last"
PULSE = "_am_idle_pulse"
EXPIRED = "_am_idle_expired"


def _guard(state, now, pulse=None):
    def get(key):
        return state[key] if key in state else None

    if not (get("auth") or get("logged_in")) or get("auth_persistent"):
        return True
    last = get(LAST)
    if last is None or now - last >= IDLE_SECONDS:
        # The fiscal grant lives outside widget state; invalidate it before
        # clearing the authenticated session, not just on explicit logout.
        from am_hub_fiscal_operator_scope import end_login
        end_login(state)
        state.clear()
        state[EXPIRED] = True
        return False
    if isinstance(pulse, dict) and pulse.get("kind") == "activity":
        age = pulse.get("age")
        if type(age) in (float, int) and 0 <= age <= 60:
            state[LAST] = max(last, now - age)
    return True


def install_guard():
    # Streamlit 1.40.2 executes widget callbacks BEFORE running app.py; an
    # app-level check alone would let a stale submit execute before logout.
    # This adapter wraps only this session, after widget state is loaded.
    ctx = get_script_run_ctx()
    if not ctx:
        return
    state = ctx.session_state._state
    if getattr(state, "_am_idle_guard_installed", False):
        return
    callbacks = state._call_callbacks

    def guarded_callbacks():
        pulse_id = state._get_widget_id(PULSE)
        pulse = state[PULSE] if PULSE in state and state._widget_changed(pulse_id) else None
        if _guard(state, time.monotonic(), pulse):
            callbacks()

    state._call_callbacks = guarded_callbacks
    state._am_idle_guard_installed = True


@st.fragment
def _activity_monitor():
    state = st.session_state
    if not state.get("auth") or not _guard(state, time.monotonic()):
        st.rerun()
    remaining = max(0.0, IDLE_SECONDS - (time.monotonic() - state[LAST]))
    activity = components.declare_component(
        "am_hub_idle_activity", path=str(Path(__file__).parent / "components" / "idle_session")
    )
    activity(remaining=remaining, key=PULSE, default=None)


def render(state):
    """Check requests without widget callbacks too, then arm the browser."""
    install_guard()
    now = time.monotonic()
    if not _guard(state, now):
        return False
    if state.get("auth") and not state.get("auth_persistent"):
        _activity_monitor()
    return True
