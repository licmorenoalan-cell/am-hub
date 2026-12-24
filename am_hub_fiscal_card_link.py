"""Resolve one documented card in an existing admin session. Not a grant."""
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re

from am_hub_fiscal_onboarding import TAX_OPTIONS, reconcile_documented_coverage, validate_cuit
from am_hub_fiscal_operator_scope import Grant, SESSION, card_revision, end_login
from am_hub_tax_calendar import metadata


LABEL = "Vincular tarjeta fiscal existente"
REGIMES = {label: route for label, route in TAX_OPTIONS.items()
           if route[0] in {"IIBB", "IVA", "MONOTRIBUTO"}}


def enabled(state):
    return (os.getenv("AMHUB_FISCAL_CARD_LINK") == "1"
            and state.get("logged_in") is True and state.get("auth") is True
            and state.get("role") == "admin_general" and bool(state.get("username")))


def commitment(actor, scope, nonce, start, end):
    body = ["amhub-card-read-v1", actor, list(scope), nonce, start, end]
    return sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _approved_permit():
    value = os.getenv("AMHUB_FISCAL_CARD_READ_COMMITMENT", "")
    found = re.fullmatch(r"([a-f0-9]{64}):([0-9]{10}):([0-9]{10})", value)
    if not found:
        raise PermissionError
    digest, start, end = found.groups()
    start, end = int(start), int(end)
    now = datetime.now(timezone.utc).timestamp()
    if not 0 < end - start <= 900 or not start <= now < end:
        raise PermissionError
    return digest, start, end


def login_required(state):
    if not enabled(state):
        return False
    try:
        _approved_permit()
    except PermissionError:
        return False
    return True


def lookup(state, cuit, regime, period, obligation, *, active_admin, read, nonce=""):
    if not enabled(state):
        raise PermissionError
    if regime not in REGIMES or REGIMES[regime][1] != obligation:
        raise ValueError
    if not re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])", period or ""):
        raise ValueError
    cuit = validate_cuit(cuit)
    actor = state["username"]
    tax, obligation, jurisdiction = REGIMES[regime]
    scope = (cuit, tax, obligation, jurisdiction, period)
    digest, start, end = _approved_permit()
    if not re.fullmatch("[a-f0-9]{64}", nonce) or not compare_digest(
        digest, commitment(actor, scope, nonce, start, end)
    ):
        raise PermissionError
    login = state.get(SESSION)
    if not login or login[0] != actor or not active_admin(actor):
        raise PermissionError
    _, session, permits = login
    # Registry permit IDs are globally unique, even after consumption.
    # The digest is already opaque; no raw fiscal identifiers are persisted.
    grant = Grant(digest, "fiscal-card-read-v1", "operator-confirmed", digest)
    try:
        permits.issue(actor, session, grant)
        permits.consume(actor, session, grant)
    except Exception:
        end_login(state, "rejected")
        raise
    # One lookup per fresh password login. Close before accessing inventory,
    # even if the query times out or returns no match.
    state.pop(SESSION, None)
    if not enabled(state) or _approved_permit() != (digest, start, end) or not active_admin(actor):
        raise PermissionError
    result = read(cuit, regime, period)
    if (not enabled(state) or state["username"] != actor
            or _approved_permit() != (digest, start, end) or not active_admin(actor)):
        raise PermissionError
    return result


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
    try:
        _approved_permit()
    except PermissionError:
        st.info("No hay una autorización de lectura vigente.")
        return
    st.caption("Una consulta por ingreso reciente con contraseña. No exporta datos ni autoriza un trámite.")
    login = st.session_state.get(SESSION)
    if not login or login[0] != st.session_state.get("username"):
        st.info("Volvé a ingresar con contraseña. Si no aparece el permiso, el registro seguro no está disponible.")
        return
    with st.form("fiscal_exact_card_link", clear_on_submit=True):
        cuit = st.text_input("CUIT documentado", type="password", max_chars=13)
        regime = st.selectbox("Régimen", tuple(REGIMES), index=None)
        period = st.text_input("Período fiscal (AAAA-MM)", max_chars=7)
        obligation = st.selectbox("Obligación", ("CM03", "MENSUAL"), index=None)
        nonce = st.text_input("Código privado de esta consulta", type="password", max_chars=64)
        confirmed = st.checkbox("Autorizo una sola consulta de lectura para este alcance exacto.")
        submitted = st.form_submit_button("Consultar coincidencia exacta")
    if submitted and confirmed:
        try:
            st.json(lookup(st.session_state, cuit, regime, period, obligation,
                           active_admin=active_admin, read=read, nonce=nonce))
        except (ValueError, PermissionError):
            st.warning("Consulta no autorizada o alcance inválido.")
        except Exception:
            # No SQL exception, bound CUIT or profile details in UI or logs.
            st.warning("No se pudo comprobar la coincidencia.")
