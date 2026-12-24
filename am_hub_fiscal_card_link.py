"""Resolve one documented card in an existing admin session. Not a grant."""
import os
import re

from am_hub_fiscal_onboarding import TAX_OPTIONS, reconcile_documented_coverage, validate_cuit
from am_hub_fiscal_operator_scope import card_revision
from am_hub_tax_calendar import metadata


LABEL = "Vincular tarjeta fiscal existente"
REGIMES = {label: route for label, route in TAX_OPTIONS.items()
           if route[0] in {"IIBB", "IVA", "MONOTRIBUTO"}}


def enabled(state):
    return (os.getenv("AMHUB_FISCAL_CARD_LINK") == "1"
            and state.get("logged_in") is True and state.get("auth") is True
            and state.get("role") == "admin_general" and bool(state.get("username")))


def lookup(state, cuit, regime, period, obligation, *, active_admin, read):
    if not enabled(state):
        raise PermissionError
    if regime not in REGIMES or REGIMES[regime][1] != obligation:
        raise ValueError
    if not re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])", period or ""):
        raise ValueError
    cuit = validate_cuit(cuit)
    if not active_admin(state["username"]):
        raise PermissionError
    return read(cuit, regime, period)


def resolve(cuit, regime, period, *, clients, profiles, cards):
    """The server supplies a bounded, consistent inventory projection."""
    exact = []
    for row in profiles:
        try:
            matches = validate_cuit(row.get("cuit")) == cuit
        except ValueError:
            matches = False
        if matches:
            exact.append(row)
    if len(exact) != 1 or not exact[0].get("cliente"):
        return {"estado": "ambigua" if len(exact) > 1 else "sin_coincidencia"}
    name = exact[0]["cliente"]
    check = reconcile_documented_coverage(name, cuit, regime, period,
                                          clients=clients, profiles=profiles, tasks=cards)["estado"]
    if check not in {"cobertura_identificada", "tarjeta_historica"}:
        return {"estado": "ambigua" if check in {"identidad_duplicada", "tarjeta_ambigua"}
                else "sin_coincidencia"}
    keys = ("impuesto", "obligacion", "jurisdiccion", "periodo")
    selected, = (row for row in cards if row.get("cliente") == name
                 and tuple(metadata(row).get(k) for k in keys) == (*REGIMES[regime], period))
    if (str(selected.get("recurrente") or "").strip().casefold() not in {"sí", "si", "true", "1"}
            or not selected.get("serie_id")):
        return {"estado": "sin_coincidencia"}
    if check == "tarjeta_historica" and str(selected["estado"]).strip().casefold() not in {
        "finalizada", "finalizado", "completada", "completado"
    }:
        return {"estado": "sin_coincidencia"}
    return {"estado": "historica" if check == "tarjeta_historica" else "unica",
            "id": selected["id"], "revision": card_revision(selected)}


def render(st, *, active_admin, read):
    if not enabled(st.session_state):
        return
    st.caption("Solo lectura. No exporta datos ni autoriza una ejecución fiscal.")
    with st.form("fiscal_exact_card_link", clear_on_submit=True):
        cuit = st.text_input("CUIT documentado", type="password", max_chars=13)
        regime = st.selectbox("Régimen", tuple(REGIMES), index=None)
        period = st.text_input("Período fiscal (AAAA-MM)", max_chars=7)
        obligation = st.selectbox("Obligación", ("CM03", "MENSUAL"), index=None)
        submitted = st.form_submit_button("Consultar coincidencia exacta")
    if submitted:
        try:
            st.json(lookup(st.session_state, cuit, regime, period, obligation,
                           active_admin=active_admin, read=read))
        except (ValueError, PermissionError):
            st.warning("Consulta no autorizada o alcance inválido.")
        except Exception:
            # No SQL exception, bound CUIT or profile details in UI or logs.
            st.warning("No se pudo comprobar la coincidencia.")
