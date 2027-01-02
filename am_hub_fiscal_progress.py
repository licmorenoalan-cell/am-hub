"""Read-only administrative fiscal queue, with no inferred evidence or execution."""
from collections import Counter, defaultdict
import json
import re
from datetime import date, datetime, timezone

from am_hub_fiscal_card_schedule import CLOSED
from am_hub_fiscal_stage_key import MONTH, canonical_route_period, stage_card_key, stage_observations
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_upcoming import normalized_name
from am_hub_tax_calendar import PREFIX, is_fiscal

STATES = {"a priorizar": "A priorizar", "pendiente": "Sin iniciar", "sin iniciar": "Sin iniciar",
          "en curso": "En curso", "en revisión": "En revisión", "pausada": "Pausada",
          **{state: state.capitalize() for state in CLOSED}}
EVIDENCE = {key: "No verificado" for key in (
    "Adquisición", "Preliquidación revisada", "DDJJ/acuse", "VEP", "Pago", "Borrador de aviso")}
UNBOUND = "Sin vínculo verificable con evidencia del ejecutor; requiere adquisición/revisión autorizada."


def _strict_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate metadata key")
        result[key] = value
    return result


def explicit(row):
    raw = row.get("id_externo")
    if not isinstance(raw, str) or not raw.startswith(PREFIX):
        return None
    try:
        m = json.loads(raw[len(PREFIX):], object_pairs_hook=_strict_pairs)
    except (ValueError, TypeError):
        return None
    if not isinstance(m, dict):
        return None
    route = tuple(m.get(k) for k in ("impuesto", "obligacion", "jurisdiccion"))
    period = m.get("periodo")
    return (route, period, m) if canonical_route_period(route, period) else None


def _client_label(name):
    # Only the authorized existing client display name; never raw task fields,
    # taxpayer identifiers or private evidence. Numeric identifiers are redacted.
    return re.sub(r"(?<!\d)(?:\d{2}-\d{8}-\d|\d{7,})(?!\d)", "[identificador]", name)


def _identity_reasons(name, client_names, profiles, cards):
    reasons = []
    if client_names[normalized_name(name)] != 1:
        reasons.append("Ficha de cliente ambigua.")
    own = [p for p in profiles if normalized_name(p.get("cliente")) == normalized_name(name)]
    if len(own) != 1 or own[0].get("cliente") != name or not own[0].get("id"):
        reasons.append("Ficha fiscal ausente o ambigua.")
        return reasons, None, None
    try:
        cuit = validate_cuit(own[0].get("cuit"))
        if cuit[:2] not in {"20", "23", "24", "27", "30", "33", "34"}:
            raise ValueError
    except ValueError:
        reasons.append("Identidad fiscal inválida.")
        return reasons, None, None
    if any(p is not own[0] and (p.get("id") == own[0]["id"] or
           str(p.get("cuit") or "").strip().replace("-", "") == cuit) for p in profiles):
        reasons.append("Identidad fiscal duplicada.")
    if any(row.get("cliente") != name and normalized_name(row.get("cliente")) == normalized_name(name)
           and is_fiscal(row) for row in cards):
        reasons.append("Alias fiscal ambiguo.")
    return reasons, cuit, own[0]["id"]


def _registered_due(row):
    due = row.get("fecha_limite")
    try:
        return date.fromisoformat(due).isoformat() if isinstance(due, str) and re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", due) else "No registrado"
    except ValueError:
        return "No registrado"


def _build_board(snapshot, *, role, allowed, event_reader=None, now=None):
    """Exact existing rows only; private server callback sees derived V1 keys.

    Full inventory validates aliases and duplicate IDs outside scope; no key,
    CUIT, event hash or private evidence is returned to the UI. Legacy events
    are never interpreted. Without a verified feed, stages stay unverified.
    """
    if role != "admin_general":
        raise PermissionError("Tablero reservado a administración general.")
    clients = tuple(snapshot["clients"])
    profiles = tuple(snapshot["profiles"])
    cards = tuple(snapshot["tasks"])
    names = {r["cliente"] for r in clients if isinstance(r.get("cliente"), str)
             and r["cliente"] in allowed and normalized_name(r.get("estado")) in {"activo", "activa"}}
    client_names = Counter(normalized_name(r.get("cliente")) for r in clients)
    card_ids = Counter(r.get("id") for r in cards if isinstance(r.get("id"), str))
    groups = defaultdict(list)
    holds = defaultdict(Counter)
    unresolved = set()

    def register_hold(name, route, period, reason, items):
        # No identity inference: group only exact, explicitly structured route
        # and period, and count actual administrative states/dates. Unknown
        # metadata is never attributed to a tax or month. No title, description,
        # document, CUIT, profile ID, card ID or other raw field is exposed.
        key = (name, route, period, reason)
        for row in items:
            state = STATES.get(normalized_name(row.get("estado")), "No reconocido")
            holds[key][(state, _registered_due(row))] += 1
    for row in cards:
        name = row.get("cliente")
        if name not in names or not is_fiscal(row):
            continue
        identity = explicit(row)
        if not identity:
            unresolved.add(name)
            register_hold(name, ("Sin impuesto verificable", "Sin verificar", "Sin verificar"),
                          "Sin período verificable", "Metadatos fiscales incompletos o no admitidos.", [row])
            continue
        route, period, m = identity
        groups[(name, route, period)].append((row, m))
    rows = []
    bindings = {}
    contexts = []
    for (name, route, period), items in sorted(groups.items()):
        base = {"Cliente": _client_label(name), "Período": period, "Impuesto": route[0],
                "Obligación": route[1], "Jurisdicción": route[2]}
        reasons, cuit, profile_id = _identity_reasons(name, client_names, profiles, cards)
        if len(items) != 1:
            reasons.append("Más de una tarjeta para esta obligación y período.")
        row, meta = items[0]
        ident = row.get("id")
        if not isinstance(ident, str) or not ident or card_ids[ident] != 1:
            reasons.append("Referencia de tarjeta ausente o duplicada.")
        state = normalized_name(row.get("estado"))
        if state not in STATES:
            reasons.append("Estado administrativo no reconocido.")
        if cuit and (meta.get("terminacion") is not None and str(meta["terminacion"]) != cuit[-1]):
            reasons.append("Identidad fiscal contradictoria.")
        if cuit and route[0] in {"AUTONOMOS", "MONOTRIBUTO", "GANANCIAS"} and cuit[:2] not in {"20", "23", "24", "27"}:
            reasons.append("Ruta de persona humana incompatible con ficha.")
        if reasons:
            register_hold(name, route, period, " ".join(reasons), (item for item, _ in items))
            continue
        due = _registered_due(row)
        blocker = UNBOUND
        if name in unresolved:
            blocker += " Hay otras tarjetas sin identidad fiscal verificable; revisar posible duplicidad."
        rows.append(dict(base, **{"Estado tarjeta": STATES[state], "Vencimiento registrado (no validado)": due, **EVIDENCE,
                                 "Última observación": "No verificado", "Observación operadora": "No registrada", "Bloqueo / próximo paso": blocker}))
        contexts.append((name, route, period, row, meta, cuit, profile_id, name in unresolved, rows[-1]))
        # Unknown metadata on another card can conceal a duplicate. Do not
        # derive any evidence key for such an account, even for exact rows.
        if name not in unresolved:
            try:
                key = stage_card_key(profile_id, ident, *route, period)
            except (TypeError, ValueError):
                rows[-1]["Bloqueo / próximo paso"] = "Referencia de etapa no canónica; requiere revisión."
            else:
                bindings[key] = (rows[-1], period)
    # Callback is server-side only, not a parameter from UI or snapshot. The
    # existing ledger flag is checked by the existing read gate at the store.
    if event_reader is not None and bindings:
        events = event_reader(tuple(bindings))
        if events is not None:
            now = datetime.now(timezone.utc) if now is None else now
            grouped = defaultdict(list)
            for event in events:
                if isinstance(event, dict) and isinstance(event.get("obligation"), str) and event["obligation"] in bindings:
                    grouped[event["obligation"]].append(event)
            for key, (row, period) in bindings.items():
                observed, reason = stage_observations(grouped[key],key=key,period=period,now=now)
                row.update(observed)
                if reason:
                    row["Bloqueo / próximo paso"] = reason
                elif observed:
                    row["Bloqueo / próximo paso"] = "Observación documental registrada; faltan conciliación y revisión completa."

    return rows, [
        {"Cliente": _client_label(name), "Período": period, "Impuesto": route[0], "Obligación": route[1],
         "Jurisdicción": route[2], "Motivo": reason, "Tarjetas": sum(counts.values()),
         "Estado tarjeta / vencimiento registrado (no validado)": "; ".join(
             f"{state} · {due} ({count})" for (state, due), count in sorted(counts.items())),
         "Estado plan": "HOLD", "Vencimiento oficial": "No verificado", **EVIDENCE}
        for (name, route, period, reason), counts in sorted(holds.items())
    ], contexts


def build_board(snapshot, *, role, allowed, event_reader=None, now=None):
    """Public display only: never return private identifiers or metadata."""
    rows, holds, _ = _build_board(snapshot, role=role, allowed=allowed, event_reader=event_reader, now=now)
    return rows, holds


def select_period(rows, holds, period):
    """No moving historical evidence into the selected period.

    A prior monthly open card without a current verified card is only an
    administrative alert. It is not a generated successor, filing or debt.
    """
    # Streamlit can transiently return None during a widget rerun. This pure
    # projection never guesses a period (the UI chooses its explicit default).
    if not isinstance(period, str) or not re.fullmatch(r"20[0-9]{2}(?:-(?:0[1-9]|1[0-2]|H[12]))?", period):
        return [], [], []
    selected = [r for r in rows if r["Período"] == period]
    blocked = [r for r in holds if r["Período"] in {period, "Sin período verificable"}]
    previous = []
    if MONTH.fullmatch(period):
        d = date.fromisoformat(period + "-01")
        prev = f"{d.year - (d.month == 1):04d}-{(d.month - 2) % 12 + 1:02d}"
        fields = ("Cliente", "Impuesto", "Obligación", "Jurisdicción")
        current = {tuple(r[k] for k in fields) for r in selected}
        for r in rows:
            if (r["Período"] == prev and r["Obligación"] in {"MENSUAL", "CM03"}
                    and normalized_name(r["Estado tarjeta"]) not in CLOSED
                    and tuple(r[k] for k in fields) not in current):
                previous.append({**{k: r[k] for k in fields}, "Período anterior": prev,
                                 "Estado tarjeta anterior": r["Estado tarjeta"],
                                 "Revisión": "No se verificó tarjeta única para el período seleccionado."})
    return selected, blocked, previous


def verified_stage_card_key(snapshot, *, role, allowed, client, profile_id, card_id,
                            tax, obligation, jurisdiction, period):
    """Private exact-scope resolver shared by a future authorized reader.

    It verifies the same full-inventory constraints as the board. The caller
    still needs a separate live-operation grant; this is not an authorization.
    Do not call with client-supplied identity or partial inventory.
    """
    if role != "admin_general" or client not in allowed:
        raise PermissionError("Alcance de etapa no autorizado.")
    expected = stage_card_key(profile_id,card_id,tax,obligation,jurisdiction,period)
    verified = []
    def capture(keys):
        verified.extend(keys)
        return None
    build_board(snapshot,role=role,allowed={client},event_reader=capture)
    if verified.count(expected) != 1:
        raise ValueError("No se verificó una vinculación de etapa única y exacta.")
    return expected
