"""Authenticated admin interface for a declared operational check."""
from datetime import datetime
from am_hub_fiscal_operational_control import control, STATES, installation_preflight
from am_hub_fiscal_stage_key import ART

INTENT="_fiscal_operational_control_intent"


def render(st,engine,*,client,period,tax,plan):
    ss=st.session_state
    if not (ss.get("role")=="admin_general" and ss.get("auth") is True
            and ss.get("logged_in") is True and ss.get("username")):
        ss.pop(INTENT,None)
        return
    kwargs=dict(session=ss,client=client,period=period,tax=tax,
                plan_id=plan["id"],revision=plan["revision"])
    try:
        result,binding=control(engine,**kwargs,now=datetime.now(ART))
    except Exception:
        ss.pop(INTENT,None)
        # No DDL fallback; verify only the existing server's exact owner metadata.
        if st.button("Verificar conexión del control operativo (sin instalar)",key="fiscal_operational_preflight"):
            try:
                candidate=installation_preflight(engine,session=ss)
            except Exception:
                st.warning("Conexión administrativa no verificable. No se instaló nada.")
            else:
                if candidate["schema_exists"]:
                    st.warning("Almacenamiento existente no verificable; no modificar ni reinstalar.")
                elif candidate["owner_matches"]:
                    st.info("Propietario coincide con consola autorizada; instalación privada aún pendiente de aprobación.")
                else:
                    st.warning("Propietario no coincide con consola; no instalar ni cambiar permisos.")
        return
    st.markdown("**Control operativo declarado (no es evidencia fiscal)**")
    st.caption("Estado de revisión registrado por administración. No acredita consulta oficial, liquidación, presentación, VEP ni pago.")
    st.info(result["control"]+" · "+result["observado"] if result else "Sin control declarado para esta identidad y revisión.")
    stage=st.selectbox("Observación del control",list(STATES),format_func=STATES.get,key="fiscal_operational_state")
    context=(ss.get("username"),binding,stage)
    intent=ss.get(INTENT)
    if not intent or intent[0]!=context:
        ss.pop(INTENT,None)
        intent=None
    if st.button("Preparar registro del control",key="fiscal_operational_preview"):
        ss[INTENT]=(context,datetime.now(ART))
        intent=ss[INTENT]
    if intent:
        st.caption("Confirmá solamente el control efectivamente realizado sobre esta tarjeta y período.")
        if st.button("Confirmar observación administrativa",key="fiscal_operational_confirm"):
            ss.pop(INTENT,None)
            try:
                control(engine,**kwargs,now=datetime.now(ART),approved_state=stage,
                        confirmed=True,observed=intent[1],expected_binding=intent[0][1])
            except Exception:
                st.error("No se pudo confirmar el registro. No repetir sin revisar primero el estado.")
            else:
                st.success("Control operativo registrado; no se modificó la obligación fiscal.")
