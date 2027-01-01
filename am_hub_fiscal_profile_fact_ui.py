"""Admin-only isolated fact correction, operator attestation; no document upload."""
from datetime import datetime
from am_hub_fiscal_stage_key import ART
from am_hub_fiscal_profile_fact import Evidence, FactHold, preview, apply, VALUE, _evidence

_KEY = "_fiscal_profile_fact_review"
_CONTEXT = "_fiscal_profile_fact_context"
_RESET = "_fiscal_profile_fact_reset"
_OUTCOME = "_fiscal_profile_fact_outcome"
_INPUTS = ("profile_fact_owner", "profile_fact_start", "profile_fact_end",
           "profile_fact_reference", "profile_fact_attest", "profile_fact_confirm")


def _clear(state, *, context=False):
    for key in (*_INPUTS, _KEY, _RESET, _OUTCOME, "_fiscal_profile_fact_saved"):
        state.pop(key, None)
    if context:
        state.pop(_CONTEXT, None)


def render(st, engine, *, client, allowed, active_admin, on_saved=None):
    state = st.session_state
    actor = state.get("username")
    try:
        authorized = (state.get("role") == "admin_general" and state.get("auth") is True
                      and state.get("logged_in") is True and bool(actor)
                      and client in allowed and active_admin(actor) is True)
    except Exception:
        authorized = False
    if not authorized:
        _clear(state, context=True)
        return
    current = (actor, client)
    if state.get(_CONTEXT) != current:
        # Before any widgets exist in this rerun, discard all previous
        # account/person input and confirmation, not just the review.
        _clear(state, context=True)
        state[_CONTEXT] = current
    if state.get(_RESET):
        result = state.get(_OUTCOME)
        _clear(state)
        if result == "saved":
            st.success("Condición IVA completada. No se modificaron otros campos ni tarjetas.")
        elif result == "held":
            st.warning("La revisión venció, cambió la ficha o falta evidencia. No se hicieron cambios.")
    with st.expander("Completar condición IVA verificada (solo ficha existente)"):
        st.caption("Solo completa una condición vacía como Responsable inscripto. No cambia otros datos, tarjetas ni permisos. La constancia debe ser actual y verificada por el operador; no se carga ni almacena el documento. La revisión es válida solo en el día de la consulta.")
        now = datetime.now(ART)
        owner = st.text_input("CUIT verificado en constancia ARCA", key="profile_fact_owner")
        start = st.date_input("Vigencia desde", value=now.date(), key="profile_fact_start")
        end = st.date_input("Vigencia hasta", value=now.date(), key="profile_fact_end")
        reference = st.text_input("Referencia de consulta oficial (sin datos personales)", max_chars=160, key="profile_fact_reference")
        attest = st.checkbox("Comprobé hoy en ARCA el titular exacto, constancia vigente e inscripción IVA activa (Responsable inscripto).", key="profile_fact_attest")
        evidence = Evidence(owner, start, end, now.date(), reference, attest)
        if st.button("Revisar solo condición IVA", key="profile_fact_preview"):
            state.pop(_KEY,None)
            state.pop("profile_fact_confirm",None)
            try:
                state[_KEY]=preview(engine,state=state,active_admin=active_admin,allowed=allowed,client=client,evidence=evidence,now=now)
            except FactHold:
                st.warning("No se pudo preparar el cambio. Revisá identidad, ficha vacía y evidencia.")
        reviewed=state.get(_KEY)
        if reviewed is not None:
            try:
                _,digest=_evidence(evidence,now)
                match=(reviewed.client==client and reviewed.actor==actor and reviewed.evidence_digest==digest)
            except Exception:
                match=False
            if not match:
                # Inputs, owner, actor, client or date changed after review.
                state.pop(_KEY,None)
                state.pop("profile_fact_confirm",None)
                reviewed=None
        if reviewed is not None:
            st.caption(f"Cambio propuesto: únicamente Condición IVA → {VALUE}. Evidencia declarada por el operador; no acredita una liquidación.")
            confirm=st.checkbox("Confirmo completar únicamente ese campo.", key="profile_fact_confirm")
            if st.button("Aplicar solo condición IVA", key="profile_fact_apply", disabled=not confirm):
                state.pop(_KEY,None)
                try:
                    apply(engine,state=state,active_admin=active_admin,allowed=allowed,client=client,evidence=evidence,now=now,reviewed=reviewed,confirmed=confirm)
                    state[_OUTCOME] = "saved"
                except FactHold:
                    state[_OUTCOME] = "held"
                if state[_OUTCOME] == "saved" and on_saved is not None:
                    try:
                        on_saved()
                    except Exception:
                        # The committed fact remains saved; the master view
                        # reads its selected row directly on the rerun.
                        pass
                # Clearing instantiated widget keys is forbidden by Streamlit;
                # discard them before widgets are rebuilt in the next rerun.
                state[_RESET] = True
                st.rerun()
