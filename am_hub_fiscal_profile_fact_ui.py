"""Admin-only isolated fact correction, operator attestation; no document upload."""
from datetime import datetime
from am_hub_fiscal_stage_key import ART
from am_hub_fiscal_profile_fact import Evidence, FactHold, preview, apply, VALUE

_KEY = "_fiscal_profile_fact_review"


def render(st, engine, *, client, allowed, active_admin):
    state = st.session_state
    actor = state.get("username")
    try:
        if (state.get("role") != "admin_general" or state.get("auth") is not True
                or state.get("logged_in") is not True or not actor
                or client not in allowed or active_admin(actor) is not True):
            return
    except Exception:
        return
    if state.pop("_fiscal_profile_fact_saved", False):
        st.success("Condición IVA completada. No se modificaron otros campos ni tarjetas.")
    with st.expander("Completar condición IVA verificada (solo ficha existente)"):
        st.caption("Solo completa una condición vacía como Responsable inscripto. No cambia otros datos, tarjetas ni permisos. La constancia debe ser actual y verificada por el operador; no se carga ni almacena el documento.")
        now = datetime.now(ART)
        owner = st.text_input("CUIT verificado en constancia ARCA", key="profile_fact_owner")
        start = st.date_input("Vigencia desde", value=now.date(), key="profile_fact_start")
        end = st.date_input("Vigencia hasta", value=now.date(), key="profile_fact_end")
        reference = st.text_input("Referencia de consulta oficial (sin datos personales)", max_chars=160, key="profile_fact_reference")
        attest = st.checkbox("Comprobé hoy en ARCA el titular exacto, constancia vigente e inscripción IVA activa (Responsable inscripto).", key="profile_fact_attest")
        evidence = Evidence(owner, start, end, now.date(), reference, attest)
        if st.button("Revisar solo condición IVA", key="profile_fact_preview"):
            state.pop(_KEY,None)
            try:
                state[_KEY]=preview(engine,state=state,active_admin=active_admin,allowed=allowed,client=client,evidence=evidence,now=now)
            except FactHold:
                st.warning("No se pudo preparar el cambio. Revisá identidad, ficha vacía y evidencia.")
        reviewed=state.get(_KEY)
        if reviewed is not None and reviewed.client==client and reviewed.actor==actor:
            st.caption(f"Cambio propuesto: únicamente Condición IVA → {VALUE}. Evidencia declarada por el operador; no acredita una liquidación.")
            confirm=st.checkbox("Confirmo completar únicamente ese campo.", key="profile_fact_confirm")
            if st.button("Aplicar solo condición IVA", key="profile_fact_apply", disabled=not confirm):
                state.pop(_KEY,None)
                try:
                    apply(engine,state=state,active_admin=active_admin,allowed=allowed,client=client,evidence=evidence,now=now,reviewed=reviewed,confirmed=confirm)
                    state["_fiscal_profile_fact_saved"] = True
                    st.rerun()
                except FactHold:
                    st.warning("La revisión venció, cambió la ficha o falta evidencia. No se hicieron cambios.")
