"""Read-only acquisition/preparation agenda. No live queue, lease or fiscal action."""
from datetime import datetime, date, timedelta
from hashlib import sha256
import json
from collections import Counter
from dataclasses import dataclass

from am_hub_fiscal_card_schedule import ROUTE, CLOSED, TZ
from am_hub_fiscal_progress import _build_board, EVIDENCE
from am_hub_fiscal_stage_key import stage_card_key
from am_hub_fiscal_upcoming import normalized_name
from am_hub_tax_calendar import encode_metadata, load_calendar, resolve

LABEL = "Agenda de preparación por vencimiento"


@dataclass(frozen=True)
class Capability:
    source: str
    available: str
    next_step: str
    lead_days: int
    needs_closed_month: bool = False


# Scope is deliberately narrower than a portal API. Documentary readers do
# not authenticate the supplied evidence or run the portal; none is unattended.
CAPABILITIES = {
    ("IVA", "MENSUAL", "NACIONAL"): Capability(
        "ARCA · Mis Comprobantes / IVA Simple / SCT",
        "Captura supervisada y revisión local de originales; sin lector autónomo",
        "Adquirir ventas/compras del mes cerrado, revisar conceptos, deducciones y SCT", 10, True),
    ("IIBB", "CM03", "COMARB"): Capability(
        "SIFERE · DDJJ/Consultas, deducciones por jurisdicción",
        "Contrastes históricos y XML de ensayo; sin adquisición actual autónoma",
        "Adquirir bases por jurisdicción, coeficientes vigentes y R/P; comprobar régimen", 10, True),
    ("IIBB", "MENSUAL", "BUENOS AIRES"): Capability(
        "ARBA · DDJJ Web / cuenta corriente",
        "Preparación local con ZIP R/P/B revisado; lector portal no integrado",
        "Adquirir base por actividad, inscripción/alícuotas y deducciones del período", 10, True),
    ("IIBB", "MENSUAL", "CABA"): Capability(
        "AGIP · e-SICOL",
        "Control documental histórico; layout actual y lector portal no certificados",
        "Obtener base por actividad, alícuotas y retenciones/percepciones actuales", 10, True),
    ("AUTONOMOS", "MENSUAL", "NACIONAL"): Capability(
        "ARCA · CCMA / SETI",
        "Ensayo documental de cuota/VEP; lector Autónomos no integrado",
        "Consultar aporte, capital/interés e imputación; verificar VEP existente por separado", 3),
    ("MONOTRIBUTO", "MENSUAL", "NACIONAL"): Capability(
        "ARCA · CCMA / SETI",
        "Preselección documental supervisada; sin lector autónomo ni emisión VEP",
        "Consultar cuota y componentes, imputación, deuda anterior separada y VEP existente", 3),
    ("GANANCIAS", "ANTICIPO_PH", "NACIONAL"): Capability(
        "ARCA · Sistema de Cuentas Tributarias",
        "Calendario y ensayo; lector de anticipo exacto pendiente",
        "Verificar año, número de anticipo, importe e imputación; VEP aparte", 3),
}


def _digest(*items):
    return sha256(json.dumps(items, ensure_ascii=False, sort_keys=True, default=str,
                             separators=(",", ":")).encode()).hexdigest()


def _regime_ok(profile, route):
    tax, obligation, juris = route
    expected = ({"condicion_iva": "Responsable inscripto"} if tax == "IVA" else
                {"condicion_iva": "Monotributo"} if tax == "MONOTRIBUTO" else
                {"iibb_regimen": "Convenio Multilateral" if obligation in {"CM03", "CM05"} else "Local",
                 "iibb_jurisdiccion": juris} if tax == "IIBB" else {})
    # Existing profile import/fixtures use these full local authority labels
    # (see constancia parser and tax calendar regression). They describe the
    # same local jurisdictions, not a different tax regime. Do not infer from
    # prefixes, substrings, a CM sede, or an absent/unrecognized field.
    local_labels = {"CABA": "AGIP - CABA", "BUENOS AIRES": "ARBA - Buenos Aires"}
    for key, value in expected.items():
        actual = normalized_name(profile.get(key))
        accepted = {normalized_name(value)}
        if key == "iibb_jurisdiccion" and obligation == "MENSUAL" and juris in local_labels:
            accepted.add(normalized_name(local_labels[juris]))
        if actual not in accepted:
            return False
    return True


def build_acquisition_plan(snapshot, *, role, allowed, now, calendar=None, event_reader=None):
    """Build deterministic private planning rows from same validated inventory.

    `plan_id`/`revision` are server-side correlations, not approval, a claim,
    secret, write instruction or scheduler job. UI receives only display rows.
    A late/disabled/unavailable stage feed is never proof of missing work.
    """
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("El corte requiere zona horaria.")
    if role != "admin_general":
        raise PermissionError("Agenda solo para administración general.")
    today = now.astimezone(TZ).date()
    catalog = load_calendar() if calendar is None else calendar
    def scoped_operator_observations(keys):
        # Defense in depth: this preview accepts only the already scoped
        # operator HOLD contract. Never credit positive fiscal evidence from a
        # future/generic callback or expose observations of multiple cards.
        events = event_reader(keys) if event_reader is not None else None
        if events is None:
            return None
        if not isinstance(events, (list, tuple)):
            return None
        if (any(not isinstance(r, dict) or r.get("obligation") not in keys
                or r.get("source") != "authorized_operator" or r.get("operation") != "read"
                or r.get("state") not in {"revision_requerida", "sesion_pausada"}
                or r.get("evidence") != "" for r in events)
                or len({r.get("obligation") for r in events}) > 1):
            return None
        return events

    _, holds, contexts = _build_board(snapshot, role=role, allowed=allowed,
                                      event_reader=scoped_operator_observations, now=now)
    profiles = {p["id"]: p for p in snapshot["profiles"] if isinstance(p.get("id"), (str, int))}
    cards = list(snapshot["tasks"])
    series_count = Counter((r.get("serie_id"), r.get("cliente")) for r in cards
                           if isinstance(r.get("serie_id"), str) and r.get("serie_id"))
    plans = []
    for name, route, period, card, meta, cuit, profile_id, unresolved, stage in contexts:
        profile = profiles.get(profile_id, {})
        cap = CAPABILITIES.get(route)
        state = normalized_name(card.get("estado"))
        base = {k: stage[k] for k in ("Cliente", "Impuesto", "Obligación", "Jurisdicción", "Período", "Estado tarjeta", *EVIDENCE,
                                     "Última observación", "Observación operadora")}
        base.update({"Vencimiento oficial": "No verificado", "Fuente oficial": "No verificada",
                     "Inicio sugerido de preparación": "No definido", "Ventana": "Sin validar",
                     "Capacidad": cap.available if cap else "Ruta fuera de las siete preparaciones recurrentes",
                     "Fuentes de adquisición": cap.source if cap else "Por revisar",
                     "Estado plan": "HOLD", "Próximo paso": "Revisar identidad y alcance", "Ejecución": "No programada"})
        reason = None
        if unresolved:
            reason = "Revisar otras tarjetas fiscales sin identidad verificable; posible duplicidad."
        elif not profile or not isinstance(profile_id, str):
            reason = "Identificador de ficha no canónico."
        elif "inconsistente" in stage["Bloqueo / próximo paso"]:
            reason = "Conciliar observaciones de etapa contradictorias."
        elif stage["Bloqueo / próximo paso"].startswith(("Sesión pausada", "Excepción observada", "Reintento registrado")):
            reason = "Resolver la pausa, excepción o reintento observado antes de adquirir fuentes."
        elif not _regime_ok(profile, route):
            reason = "Conciliar régimen y jurisdicción vigentes de la ficha."
        elif meta.get("modo_fecha") or (meta.get("terminacion") is not None and str(meta["terminacion"]) != cuit[-1]):
            reason = "Reconciliar fecha preventiva o terminación de CUIT contradictoria."
        elif not cap:
            reason = "Confirmar alcance/adapter de esta obligación anual o especial; no programar por rutina."
        elif state in CLOSED:
            reason = "Tarjeta cerrada administrativamente; no implica presentación, pago ni aviso. No ejecutar."
            base["Estado plan"] = "Histórico"
        elif state == "pausada":
            reason = "Tarjeta pausada; confirmar reanudación antes de planificar."
        else:
            series = card.get("serie_id")
            if (not isinstance(series, str) or not series or series.strip()!=series
                    or any(other_series==series and other_name!=name for other_series, other_name in series_count)):
                reason = "Identidad de serie recurrente ausente o compartida con otra cuenta."
            elif card.get("recurrente") != "Sí" or card.get("frecuencia") != "Mensual" or str(card.get("intervalo")) not in ({"2", "2.0"} if route[1] == "ANTICIPO_PH" else {"1", "1.0"}):
                reason = "Recurrencia no confirmada para este alcance."
        try:
            # Re-run legal resolver even for held rows, but only if identity,
            # regime and preventive/date context permit. No fallback dates.
            official = (resolve({"id_externo": encode_metadata(dict(meta, terminacion=int(cuit[-1])))}, calendar=catalog)
                        if _regime_ok(profile, route) and not meta.get("modo_fecha") and
                           (meta.get("terminacion") is None or str(meta["terminacion"])==cuit[-1]) else None)
            exact_due = (date.fromisoformat(official["fecha"]) if official and
                         official["contexto"].get("estado") == "verificado" else None)
            source = official["contexto"].get("fuente") if exact_due else None
            if exact_due and isinstance(source, str) and source.startswith("https://"):
                base["Vencimiento oficial"] = exact_due.isoformat()
                base["Fuente oficial"] = source
            else:
                exact_due = None
        except (ValueError, TypeError, KeyError, OverflowError):
            exact_due = None
        if not reason and not exact_due:
            reason = "No hay una única fecha oficial vigente para esta obligación."
        if not reason and (card.get("fecha_limite") != exact_due.isoformat()
                           or meta.get("estado") != "verificado" or meta.get("fuente") != source):
            reason = "Tarjeta o fuente de vencimiento desactualizada; conciliar sin cambiarla automáticamente."
        if cap and exact_due:
            start = exact_due - timedelta(days=cap.lead_days)
            month_unclosed = cap.needs_closed_month and period >= today.strftime("%Y-%m")
            if cap.needs_closed_month:
                year, month = map(int, period.split("-"))
                following = date(year + (month==12), 1 if month==12 else month+1, 1)
                # Prepare from close, not wait for due; never before close.
                start = following
            base["Inicio sugerido de preparación"] = start.isoformat()
            base["Ventana"] = ("Vencida" if today > exact_due else "Vence hoy" if today == exact_due else
                               "Fuera de ventana" if today < start else "Próxima · en ventana")
            if not reason and month_unclosed:
                reason = "Esperar cierre real del mes; no usar captura provisional como definitiva."
            if not reason:
                if stage["DDJJ/acuse"] != "No verificado" or stage["Pago"] != "No verificado" or stage["VEP"] != "No verificado":
                    reason = "Conciliar evidencias observadas antes de repetir adquisición o trámite; no inferir pago ni aviso."
                elif stage["Observación operadora"] != "No registrada":
                    reason = "Resolver observación operadora; no acredita consulta, adquisición ni trámite."
                elif stage["Adquisición"] != "No verificado":
                    reason = "Completar y revisar originales del período; adquisición parcial no es preliquidación."
                elif base["Ventana"] == "Vencida":
                    # An overdue administrative card is not proof that the
                    # obligation was unfiled/unpaid. Before any new acquisition
                    # or repeated step, verify the current official status.
                    reason = ("Vencimiento transcurrido: verificar presentación si corresponde, "
                              "cargo/saldo, imputación vigente y posibles prórrogas con permiso de consulta. "
                              "No repetir ni iniciar trámites automáticamente.")
                elif base["Ventana"] == "Fuera de ventana":
                    base["Estado plan"] = "Esperar ventana"
                    reason = "Esperar inicio sugerido; no hay tarea de ejecución programada."
                else:
                    base["Estado plan"] = "Requiere adquisición supervisada"
                    reason = cap.next_step + ". Obtener permiso exacto antes de abrir fuentes."
        base["Próximo paso"] = reason or "Revisión autorizada requerida."
        try:
            exact_stage = stage_card_key(profile_id, card["id"], *route, period)
        except (ValueError, TypeError, KeyError):
            base["Estado plan"] = "HOLD"
            base["Próximo paso"] = "Identificador de etapa no canónico."
            exact_stage = None
        # Never produce identifiers for ambiguous collateral inventory. Hashes
        # stay private; no CUIT, card ID or private evidence in display fields.
        ident = _digest("AMHUB_ACQUISITION_OBLIGATION_V1", profile_id, *route, period) if exact_stage and not unresolved else None
        revision = (_digest("AMHUB_ACQUISITION_PLAN_V1", ident, exact_stage, meta,
                            card.get("fecha_limite"), card.get("estado"), card.get("serie_id"),
                            profile.get("condicion_iva"), profile.get("iibb_regimen"), profile.get("iibb_jurisdiccion"),
                            base["Vencimiento oficial"], base["Fuente oficial"]) if ident else None)
        plans.append({"id": ident, "revision": revision, "display": base})
    plans.sort(key=lambda p: (p["display"]["Vencimiento oficial"] == "No verificado",
                              p["display"]["Vencimiento oficial"], p["display"]["Impuesto"],
                              p["display"]["Cliente"], p["display"]["Período"]))
    return {"mode": "preview_only", "as_of_art": today.isoformat(), "plans": plans, "identity_holds": holds}
