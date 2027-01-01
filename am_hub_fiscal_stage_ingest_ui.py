"""Private Streamlit confirmation of a narrow operator observation."""
from datetime import datetime, timezone
from am_hub_fiscal_operator_scope import SESSION, end_login
from am_hub_fiscal_progress import _client_label
from am_hub_fiscal_stage_ingest import STATES, SESSION_KEY, enabled, candidate, issue, commit


def render(st, *, load, active_admin, append):
    state = st.session_state
    if not enabled() or state.get("role") != "admin_general":
        return
    if state.pop("_fiscal_stage_ingest_completed", False):
        st.success("Observación operadora registrada; no acredita ninguna etapa documental.")
    with st.expander("Registrar observación operadora · una tarjeta"):
        st.caption("No acredita consulta, descarga, liquidación, DDJJ, VEP, pago ni borrador. "
                   "Solo registra un bloqueo observado por el operador.")
        if not state.get(SESSION):
            st.info("Ingresá de nuevo con contraseña para una autorización de un solo uso.")
            return
        try:
            snapshot = load()
            allowed = {r["cliente"] for r in snapshot["clients"] if isinstance(r.get("cliente"),str)}
            selected = candidate(snapshot, role=state.get("role"), allowed=allowed,
                                 now=datetime.now(timezone.utc))
            if not selected:
                st.warning("No se verificó una única tarjeta habilitada para esta revisión.")
                return
            client, _, _, route, period = selected
            st.caption(f"{_client_label(client)} · {' · '.join(route)} · {period}")
            intent = state.get(SESSION_KEY)
            if intent is None:
                with st.form("fiscal_stage_ingest_issue"):
                    stage = st.selectbox("Observación realmente comprobada ahora", tuple(STATES),
                                         format_func=STATES.__getitem__, index=None)
                    checked = st.checkbox("Confirmo que observé este bloqueo en esta cuenta y período; no afirmo evidencia descargada.")
                    submit = st.form_submit_button("Habilitar registro único (hasta 3 minutos)")
                if submit and checked:
                    issue(state, snapshot=snapshot, allowed=allowed, stage=stage,
                          active_admin=active_admin, now=datetime.now(timezone.utc))
                    st.rerun()
                return
            st.caption(f"{STATES[intent.stage]} · {intent.observed.isoformat(timespec='seconds')}")
            if st.button("Cancelar permiso de registro",key="fiscal_stage_ingest_revoke"):
                end_login(state)
                st.info("Permiso cancelado.")
                return
            with st.form("fiscal_stage_ingest_commit"):
                confirm = st.checkbox("Autorizo registrar únicamente la observación operadora indicada.")
                submit = st.form_submit_button("Registrar observación")
            if submit and confirm:
                fresh = load()
                allowed = {r["cliente"] for r in fresh["clients"] if isinstance(r.get("cliente"),str)}
                if not commit(state, snapshot=fresh, allowed=allowed, active_admin=active_admin,
                              append=append, now=datetime.now(timezone.utc)):
                    raise PermissionError()
                state["_fiscal_stage_ingest_completed"] = True
                st.rerun()
        except Exception:
            end_login(state, "rejected")
            st.warning("No se confirmó el registro. Permiso cerrado; revisar antes de emitir otro. No reintentar automáticamente.")
