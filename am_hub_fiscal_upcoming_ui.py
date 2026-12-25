"""Admin-only projection; dedicated read-only snapshot before onboarding bootstrap."""
from am_hub_fiscal_card_schedule import CLOSED
from am_hub_fiscal_upcoming import diagnose_upcoming_inventory, normalized_name, project_upcoming, state_of
from am_hub_tax_calendar import is_fiscal, metadata

DISPLAY = ("impuesto", "obligacion", "jurisdiccion", "periodo_origen", "periodo",
           "estado_administrativo_origen", "estado", "fecha_limite", "fuente",
           "motivo_fecha", "motivo", "presentacion", "pago", "aviso")


def render_upcoming_from_store(st, engine):
    if st.session_state.get("role") != "admin_general":
        return
    from am_hub_fiscal_upcoming_store import snapshot_upcoming
    try:
        snapshot = snapshot_upcoming(engine)
    except Exception:
        st.warning("No se pudo leer el inventario fiscal de forma consistente. No se realizaron cambios.")
        return
    render_upcoming_preview(st, snapshot)


def render_upcoming_preview(st, snapshot):
    if st.session_state.get("role") != "admin_general":
        return
    st.caption("Proyección: no crea ni finaliza tarjetas. No consulta organismos. "
               "Presentación, pago y aviso no se deducen del estado administrativo.")
    clients, profiles, cards = (snapshot[k] for k in ("clients", "profiles", "tasks"))
    names = sorted({r["cliente"] for r in clients if r.get("cliente")
                    and str(r.get("estado", "")).casefold() in {"activo", "activa"}})
    name = st.selectbox("Cliente para proyectar", [""] + names, key="fiscal_upcoming_client")
    if not name:
        return
    selected = [r for r in clients if r.get("cliente") == name]
    matching = [p for p in profiles if p.get("cliente") == name]
    same_name = lambda row: normalized_name(row.get("cliente")) == normalized_name(name)
    if (len(selected) != 1 or len(matching) != 1 or not matching[0].get("id")
            or sum(same_name(row) for row in clients) != 1
            or sum(same_name(row) for row in profiles) != 1):
        st.warning("La cuenta o ficha no es única. No se puede proyectar.")
        return
    profile = matching[0]
    own = [r for r in cards if r.get("cliente") == name]
    with st.expander("Diagnóstico de bloqueadores fiscales (solo lectura)"):
        st.caption("Distingue referencia de tarjeta e integridad fiscal; solo cuenta seleccionada. "
                   "Fecha registrada y ocurrencia orientan la búsqueda; no son prueba oficial ni permiten inferir período. No acredita presentación ni pago y no permite excluir ni corregir tarjetas.")
        diagnostics = diagnose_upcoming_inventory(name, cards, inventory_complete=True)
        if diagnostics:
            priorities = {"Bloqueo global de la cuenta": 0,
                          "Revisión de ruta o serie; no bloqueo global por esta fila": 1}
            ordered = sorted(diagnostics, key=lambda row: priorities.get(row["alcance"], 2))
            st.caption(f"Bloqueos globales: {sum(row['alcance'] == 'Bloqueo global de la cuenta' for row in ordered)}. "
                       f"Otras filas a revisar: {sum(row['alcance'] != 'Bloqueo global de la cuenta' for row in ordered)}.")
            st.dataframe(ordered, hide_index=True, use_container_width=True,
                         column_order=("alcance", "categoria", "estado", "fecha_registrada_no_oficial",
                                       "ocurrencia_registrada", "integridad_fiscal", "motivo_fiscal",
                                       "tarjeta", "referencia_formato", "referencia_unicidad", "motivo_referencia",
                                       "impuesto", "campo_impuesto", "campo_obligacion", "campo_jurisdiccion",
                                       "campo_periodo", "campo_serie", "campo_ocurrencia"))
        else:
            st.info("No se encontraron faltantes estructurales de identidad; la proyección mantiene sus demás controles.")
    eligible = [r for r in own if r.get("id") and is_fiscal(r)
                and str(r.get("recurrente", "")).strip().casefold() in {"sí", "si", "true", "1"}
                and state_of(r) not in CLOSED]
    if not eligible:
        st.info("No hay orígenes fiscales recurrentes abiertos para seleccionar.")
        return
    if len({r["id"] for r in eligible}) != len(eligible):
        st.warning("Hay IDs de tarjetas repetidos. Revisá el inventario.")
        return
    labels = {}
    for row in eligible:
        m = metadata(row)
        labels[row["id"]] = " · ".join(str(v) for v in
            (m.get("impuesto") or "Identidad pendiente", m.get("obligacion") or "—",
             m.get("jurisdiccion") or "—", m.get("periodo") or "Sin período", row.get("estado"),
             row["id"]))
    keys = st.multiselect("Tarjetas de origen abiertas", list(labels), format_func=labels.get,
                          key="fiscal_upcoming_origins")
    if not keys:
        return
    # Preserve all names and states in the read-only inventory so alias/ID
    # collisions cannot be hidden by the UI selection. Output remains scoped.
    try:
        rows, blocked = project_upcoming(profile["id"], profile["id"], keys,
            [dict(r, id=profile["id"]) if r is selected[0] else r for r in clients],
            profiles, cards, inventory_complete=True)
    except ValueError:
        st.warning("No se pudo verificar de forma única la cuenta, ficha y selección.")
        return
    if rows:
        st.dataframe([{k: r.get(k, "") for k in DISPLAY} for r in rows],
                     hide_index=True, use_container_width=True)
    for key, reason in blocked.items():
        st.warning(f"{labels.get(key, 'Origen no verificado')}: {reason}")
