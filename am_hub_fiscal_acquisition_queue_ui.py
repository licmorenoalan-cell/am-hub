"""Read-only due-date agenda; exact scoped stage evidence stays server-side."""
from datetime import datetime
from am_hub_fiscal_acquisition_queue import LABEL, build_acquisition_plan
from am_hub_fiscal_card_schedule import CLOSED
from am_hub_fiscal_progress_ui import _safe_selectbox
from am_hub_fiscal_stage_key import ART
from am_hub_fiscal_status_reader import read_scoped_hold
from am_hub_fiscal_status import live_enabled
from am_hub_fiscal_upcoming_store import snapshot_acquisition


def render(st, engine, *, ledger_engine_factory=None):
    if st.session_state.get("role") != "admin_general":
        return
    st.subheader(LABEL)
    st.caption("Vista previa de una obligación por cliente, impuesto, jurisdicción y período. La fecha sugerida no es un horario instalado: ningún trámite, borrador, pago ni presentación se ejecuta desde aquí.")
    try:
        snapshot = snapshot_acquisition(engine)
        allowed = {r["cliente"] for r in snapshot["clients"] if isinstance(r.get("cliente"), str)}
        unavailable = []
        def events(keys):
            result = read_scoped_hold(ledger_engine_factory, keys, role=st.session_state.get("role"))
            if result is None and live_enabled():
                unavailable.append(True)
            return result
        result = build_acquisition_plan(snapshot, role="admin_general", allowed=allowed,
                                        now=datetime.now(ART), event_reader=events)
    except Exception:
        st.warning("Inventario o fechas fiscales no disponibles. No se realizó ningún trámite ni cambio.")
        return
    if unavailable or not live_enabled():
        st.info("Registro de etapas deshabilitado o no disponible: la ausencia de observaciones no significa que no haya documentos o trámites previos.")
    else:
        st.info("Lectura limitada a bloqueos declarados del piloto de una tarjeta; las demás tarjetas y toda evidencia documental siguen sin verificar.")
    rows = [p["display"] for p in result["plans"]]
    periods = sorted({r["Período"] for r in rows} | {r["Período"] for r in result["identity_holds"]}, reverse=True)
    period = _safe_selectbox(st, "Período", [""] + periods, "", "fiscal_preparation_period", format_func=lambda x: x or "Todos")
    rows = [r for r in rows if not period or r["Período"] == period]
    tax = _safe_selectbox(st, "Impuesto", [""] + sorted({r["Impuesto"] for r in rows}), "", "fiscal_preparation_tax", format_func=lambda x: x or "Todos")
    rows = [r for r in rows if not tax or r["Impuesto"] == tax]
    options = [""] + sorted({r["Cliente"] for r in rows})
    client = _safe_selectbox(st, "Cliente", options, "", "fiscal_preparation_client", format_func=lambda x: x or "Todos")
    rows = [r for r in rows if not client or r["Cliente"] == client]
    state = _safe_selectbox(st, "Estado del plan", ["Activas / bloqueadas", ""]+sorted({r["Estado plan"] for r in rows}), "Activas / bloqueadas", "fiscal_preparation_state", format_func=lambda x: x or "Todos")
    if state == "Activas / bloqueadas":
        rows = [r for r in rows if r["Estado tarjeta"].casefold() not in CLOSED]
    elif state:
        rows = [r for r in rows if r["Estado plan"] == state]
    st.markdown(f"**Obligaciones en esta selección · {len(rows)}**")
    if rows:
        # Decision-critical fields first; technical stage evidence remains separate.
        leading = ("Vencimiento oficial", "Cliente", "Impuesto", "Obligación", "Jurisdicción", "Período", "Ventana", "Estado plan", "Próximo paso", "Capacidad", "Inicio sugerido de preparación", "Ejecución")
        ordered = [{**{k:r[k] for k in leading}, **{k:v for k,v in r.items() if k not in leading}} for r in rows]
        st.dataframe(ordered, hide_index=True, use_container_width=True)
    else:
        st.caption("Sin filas en esta selección; no prueba ausencia de obligaciones.")
    # Unstructured/duplicate obligations have no trustworthy tax filter. Show
    # separately and do not discard unknowns when applying the display filters.
    holds = [h for h in result["identity_holds"] if not period or h["Período"] in {period, "Sin período verificable"}]
    st.markdown(f"**Bloqueos de identidad o alcance · {len(holds)}**")
    if holds:
        st.dataframe(holds, hide_index=True, use_container_width=True)
    st.caption("La agenda es una proyección de las tarjetas existentes. Si falta la tarjeta del mes cerrado, usar la vista independiente 'Preparar tarjetas del mes cerrado'; no se crea automáticamente desde esta agenda.")
