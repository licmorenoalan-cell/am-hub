"""Admin-only optional HOLD observation; not a ledger reader or fiscal executor."""
import hashlib
import json
import os
import re
from datetime import datetime, timezone

from am_hub_fiscal_progress import _client_label
from am_hub_fiscal_stage_key import ART
from am_hub_fiscal_stage_ingest import _resolve, resolve_configured_scope
from am_hub_fiscal_acquisition_queue import build_acquisition_plan, _digest

LABEL="Observaciones locales firmadas · pendientes de revisión"
HOLD="Observación local no verificada o no disponible. No acredita adquisición, presentación, pago ni trámite."
STATES={"revision_requerida":"Revisión documental requerida","sesion_pausada":"Sesión fiscal pausada"}

def enabled():
    # Independent proposed view-only switch, not set on installation.
    return os.getenv("AMHUB_FISCAL_MAILBOX_VIEW")=="1"

def resolve_current(snapshot, *, role, allowed, selected_client, selected_period, now, key,
                    official_events=None, official_available=True):
    if role!="admin_general" or not official_available or now.utcoffset() is None:
        return None
    if not isinstance(key,str) or not re.fullmatch(r"[a-f0-9]{64}",key):
        return None
    selected=resolve_configured_scope(snapshot,role=role,allowed=allowed,now=now,expected=key)
    if selected is None:
        return None
    name,profile_id,card_id,route,period=selected
    if period!=selected_period or (selected_client and _client_label(name)!=selected_client):
        return None
    stage,card_revision,account_revision=_resolve(snapshot,role=role,allowed=allowed,client=name,
        profile_id=profile_id,card_id=card_id,route=route,period=period)
    plan_id=_digest("AMHUB_ACQUISITION_OBLIGATION_V1",profile_id,*route,period)
    plans=build_acquisition_plan(snapshot,role=role,allowed=allowed,now=now,
        event_reader=(lambda _keys:official_events) if official_events is not None else None)["plans"]
    current=[p for p in plans if p["id"]==plan_id]
    if len(current)!=1 or current[0]["display"]["Estado plan"]!="Requiere adquisición supervisada":return None
    rev=hashlib.sha256(json.dumps(["AMHUB-MAILBOX-REVISION-V1",card_revision,account_revision,current[0]["revision"]],
        ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    return stage,rev,now.astimezone(ART).date().isoformat(),_client_label(name)

def render(st, snapshot, *, active_admin, allowed, selected_client, selected_period, now,
           official_events=None, official_available=True, revalidate=None):
    # Disabled/non-admin never read keys, import optional crypto or use transport.
    role=st.session_state.get("role")
    if role!="admin_general" or not enabled() or not active_admin:return
    try:
        if st.session_state.get("auth") is not True or st.session_state.get("logged_in") is not True:
            return
        username=st.session_state.get("username")
        if not username or not active_admin(username):return
    except Exception:return
    st.markdown("**"+LABEL+"**")
    st.caption("Solo lectura de una observación local declarada. No es el registro fiscal ni prueba de trámite.")
    try:
        scope=resolve_current(snapshot,role=role,allowed=allowed,selected_client=selected_client,
            selected_period=selected_period,now=now,key=os.getenv("AMHUB_FISCAL_MAILBOX_STAGE_KEY"),
            official_events=official_events,official_available=official_available)
        if scope is None:
            st.caption(HOLD);return
        stage,rev,window,name=scope
        from am_hub_signed_observation_reader import read_current
        from am_hub_signed_observation_config import read_keys
        keys=read_keys(os.environ)
        row=read_current(role=role,scope=stage,revision=rev,window=window,enabled=True,**keys)
        # No cache or optimistic status. Only bounded local observations rendered.
        if row is None or row.get("state") not in STATES or not revalidate:
            st.caption(HOLD);return
        # Recheck the active administrator and exact shared inventory after
        # the private read, so a concurrent card/profile edit cannot display
        # obsolete scope. No cached response or relaxed ledger fallback.
        if (st.session_state.get("role")!="admin_general" or st.session_state.get("username")!=username
                or st.session_state.get("auth") is not True or st.session_state.get("logged_in") is not True
                or not active_admin(username)):
            st.caption(HOLD);return
        latest,latest_allowed,latest_events,latest_available=revalidate(stage)
        if resolve_current(latest,role=role,allowed=latest_allowed,selected_client=selected_client,
            selected_period=selected_period,now=datetime.now(ART),key=stage,
            official_events=latest_events,official_available=latest_available)!=scope:
            st.caption(HOLD);return
        observed=datetime.fromtimestamp(row["observed"],timezone.utc).astimezone(ART)
        status="Histórica · pendiente revisión" if row.get("stale") else "Pendiente revisión"
        st.caption(f"{name} · {selected_period} · {status}")
        st.caption(STATES[row["state"]]+" · "+observed.strftime("%d/%m/%Y %H:%M ART"))
    except Exception:
        st.caption(HOLD)
