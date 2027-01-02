"""Authenticated, exact-case encrypted control; no plaintext fallback."""
from datetime import datetime
from am_hub_fiscal_operational_cipher import control, STATES, configured_key, installation_preflight
from am_hub_fiscal_stage_key import ART

INTENT="_fiscal_operational_cipher_intent"


def render(st,engine,*,client,period,tax,plan):
    ss=st.session_state
    ss.pop("_fiscal_operational_control_intent",None)  # never resume plaintext intent
    if not (ss.get("role")=="admin_general" and ss.get("auth") is True
            and ss.get("logged_in") is True and ss.get("username")):
        ss.pop(INTENT,None)
        return
    try:
        root=configured_key(st)
    except Exception:
        ss.pop(INTENT,None)
        st.caption("Control operativo cifrado deshabilitado: falta configuración privada. No se almacenó nada.")
        return
    kwargs=dict(session=ss,root=root,client=client,period=period,tax=tax,
                plan_id=plan["id"],revision=plan["revision"])
    try:
        result,binding=control(engine,**kwargs,now=datetime.now(ART))
    except Exception:
        ss.pop(INTENT,None)
        if st.button("Verificar conexión del control cifrado (sin instalar)",key="fiscal_cipher_preflight"):
            try:
                candidate=installation_preflight(engine,session=ss,root=root)
            except Exception:
                st.warning("Conexión del control cifrado no verificable. No se instaló nada.")
            else:
                if candidate["schema_exists"]:
                    st.warning("Identidad, clave o almacenamiento no verificables. No reinstalar.")
                elif candidate["owner_matches"]:
                    st.info("Propietario coincide con consola autorizada; instalación cifrada pendiente.")
                else:
                    st.warning("Propietario no coincide con consola; no instalar.")
        return
    st.markdown("**Control operativo cifrado (no es evidencia fiscal)**")
    st.caption("Registro declarado por administración, no acredita consulta oficial, liquidación, presentación, VEP ni pago.")
    st.info(result["control"]+" · "+result["observado"] if result else "Sin control declarado vigente para esta identidad y revisión.")
    stage=st.selectbox("Observación del control",list(STATES),format_func=STATES.get,key="fiscal_cipher_state")
    context=(ss.get("username"),binding,stage)
    intent=ss.get(INTENT)
    if not intent or intent[0]!=context:
        ss.pop(INTENT,None)
        intent=None
    if st.button("Preparar registro cifrado",key="fiscal_cipher_preview"):
        ss[INTENT]=(context,datetime.now(ART))
        intent=ss[INTENT]
    if intent:
        st.caption("Confirmá solamente el control efectivamente realizado sobre esta tarjeta y período.")
        if st.button("Confirmar control operativo cifrado",key="fiscal_cipher_confirm"):
            ss.pop(INTENT,None)
            try:
                control(engine,**kwargs,now=datetime.now(ART),approved_state=stage,
                        confirmed=True,observed=intent[1],expected_binding=intent[0][1])
            except Exception:
                st.error("No se pudo confirmar. No repetir sin revisar primero.")
            else:
                st.success("Control operativo cifrado registrado; sin cambios fiscales.")
