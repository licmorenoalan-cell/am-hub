"""Admin-only read-only queue from actual shared task inventory."""
from datetime import datetime
from zoneinfo import ZoneInfo

from am_hub_fiscal_progress import build_board, select_period
from am_hub_fiscal_status_reader import read_scoped_hold
from am_hub_fiscal_status import live_enabled

LABEL = "Seguimiento fiscal por cliente y período"


def _safe_selectbox(st, label, options, default, key, **kwargs):
    # A rerun can briefly yield None or retain a choice no longer present
    # in the period-dependent list. Reset only this UI widget before it is
    # rendered, and validate its actual return value again.
    previous = st.session_state.get(key, default)
    if key in st.session_state and (not isinstance(previous, str) or previous not in options):
        st.session_state[key] = default
    chosen = st.selectbox(label, options, index=options.index(default), key=key, **kwargs)
    return chosen if isinstance(chosen, str) and chosen in options else default


def render(st, engine, *, active_admin=None, stage_append=None, ledger_engine_factory=None):
    if st.session_state.get("role") != "admin_general":
        return
    st.subheader(LABEL)
    st.caption("Inventario real de tarjetas: el estado administrativo no demuestra una liquidación, presentación, pago ni borrador. Solo lectura; no ejecuta trámites.")
    try:
        from am_hub_fiscal_upcoming_store import snapshot_upcoming
        snapshot = snapshot_upcoming(engine)
        # In the existing app, admin_general has visibility over all client
        # accounts. Use the same snapshot, not the cached client list or a
        # second (potentially inconsistent) read.
        allowed = {r["cliente"] for r in snapshot["clients"] if isinstance(r.get("cliente"), str)}
        ledger_unavailable = []
        def read_events(keys):
            result = read_scoped_hold(ledger_engine_factory, keys, role=st.session_state.get("role"))
            if result is None and live_enabled():
                ledger_unavailable.append(True)
            return result
        rows, holds = build_board(snapshot, role=st.session_state.get("role"), allowed=allowed,
                                  event_reader=read_events)
    except Exception:
        st.warning("No se pudo leer el inventario compartido de manera consistente. No se realizaron cambios.")
        return
    if ledger_unavailable:
        st.warning("El registro de observaciones no está disponible para lectura. No se afirma ausencia de evidencias.")
    if live_enabled():
        st.info("Solo se atribuyen observaciones autorizadas con clave de etapa exacta V1. Las observaciones declaradas por un operador se muestran aparte, no como evidencia. Los eventos históricos sin vínculo, simulaciones y etapas no verificadas no se interpretan. Una descarga no acredita una preliquidación completa.")
    else:
        st.info("El registro de observaciones está deshabilitado. Las etapas documentales siguen sin verificar; no se consultó el registro.")
    if active_admin and stage_append:
        from am_hub_fiscal_stage_ingest_ui import render as render_stage_ingest
        render_stage_ingest(st, load=lambda: snapshot_upcoming(engine), active_admin=active_admin, append=stage_append)
    today = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
    default = f"{today.year - (today.month == 1):04d}-{(today.month - 2) % 12 + 1:02d}"
    periods = sorted({r["Período"] for r in rows + holds if r["Período"] != "Sin período verificable"} | {default}, reverse=True)
    period = _safe_selectbox(st, "Período fiscal", periods, default, "fiscal_progress_period")
    selected, blocked, previous = select_period(rows, holds, period)
    names = sorted({r["Cliente"] for r in selected + blocked + previous})
    name = _safe_selectbox(st, "Cliente", [""] + names, "", "fiscal_progress_client",
                           format_func=lambda x: x or "Todos")
    for title, data in (("Tarjetas con identidad estructurada del período", selected), ("Bloqueos de identidad y alcance", blocked),
                        ("Tarjetas abiertas del período anterior sin tarjeta actual verificable", previous)):
        subset = [r for r in data if not name or r["Cliente"] == name]
        st.markdown(f"**{title} · {len(subset)}**")
        if subset:
            st.dataframe(subset, hide_index=True, use_container_width=True)
        else:
            st.caption("Sin filas verificables en esta selección; no implica ausencia de obligaciones ni presentación.")
