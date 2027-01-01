"""Independent admin-only preview and per-card confirmation."""
import os
from am_hub_fiscal_rollover import LABEL, FLAG, read_preview, apply_one


def render(st,engine,active_admin):
    state=st.session_state
    actor=state.get("username")
    if (state.get("role")!="admin_general" or state.get("logged_in") is not True or
            state.get("auth") is not True):
        return
    try:
        if not active_admin(actor):
            return
    except Exception:
        st.warning("No se pudo verificar la sesión administrativa. No se realizaron cambios.")
        return
    st.subheader(LABEL)
    st.caption("Solo crea una tarjeta Pendiente del último mes cerrado. La tarjeta anterior queda intacta, aunque no se haya presentado o pagado. No realiza liquidaciones ni trámites.")
    try:
        proposals=read_preview(engine,role=state["role"])
    except Exception:
        st.warning("Inventario no disponible. No se realizaron cambios.")
        return
    st.dataframe([{"Cliente / obligación":p.label,"Período":p.target,
                   "Vencimiento oficial":p.due,"Fuente":p.source,
                   "Estado":p.status,"Motivo":p.reason} for p in proposals],hide_index=True,use_container_width=True)
    if not proposals:
        st.caption("No hay candidatos verificables. Esto no demuestra ausencia de obligaciones.")
    if os.getenv(FLAG)!="1":
        st.info("Creación deshabilitada. Vista previa únicamente.")
        return
    ready=[p for p in proposals if p.status=="Lista"]
    if not ready:
        return
    # Each form is bound to the exact revision. An inventory change removes
    # the previous widget key, so stale confirmation cannot silently retarget.
    for p in ready:
        with st.expander(f"{p.label} · {p.target} · {p.due}"):
            with st.form("rollover_"+p.revision):
                approved=st.checkbox("Confirmo crear únicamente esta tarjeta Pendiente, sin finalizar la anterior.")
                submitted=st.form_submit_button("Crear esta tarjeta")
            if submitted and approved:
                try:
                    created=apply_one(engine,role=state["role"],actor=actor,approved=True,
                                     card=p.card,revision=p.revision,active_admin=active_admin)
                except Exception:
                    st.warning("No se guardó. Revisá el inventario y repetí la confirmación.")
                else:
                    st.success("Tarjeta creada." if created else "La tarjeta ya existe; no se duplicó.")
                    st.rerun()
