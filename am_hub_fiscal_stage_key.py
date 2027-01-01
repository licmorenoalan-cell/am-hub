"""Versioned private card-stage correlation, not an authorization or publisher."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, text
from am_hub_fiscal_card_schedule import ROUTE
from am_hub_fiscal_status import ENABLED_OPS, STATE_RULES, live_enabled

VERSION = "AMHUB_STAGE_CARD_V1"
MONTH = re.compile(r"20[0-9]{2}-(0[1-9]|1[0-2])\Z")
ROUTES = set(ROUTE) | {("IIBB", "CM05", "COMARB"),
                       ("MONOTRIBUTO", "RECATEGORIZACION", "NACIONAL")}
HEX = re.compile(r"[0-9a-f]{64}\Z")
ART = ZoneInfo("America/Argentina/Buenos_Aires")


def canonical_route_period(route, period):
    if not isinstance(route, tuple) or len(route) != 3 or not all(isinstance(x, str) for x in (*route, period)) or route not in ROUTES:
        return False
    return (bool(re.fullmatch(r"20[0-9]{2}", period)) if route[1] == "CM05" else
            bool(re.fullmatch(r"20[0-9]{2}-(?:H[12]|0[1-9]|1[0-2])", period)) if route[1] == "RECATEGORIZACION" else
            bool(MONTH.fullmatch(period)))


def _exact_identifier(value):
    return (isinstance(value, str) and 1 <= len(value) <= 256 and value.strip() == value
            and all(ch.isprintable() for ch in value))


def stage_card_key(profile_id, card_id, tax, obligation, jurisdiction, period):
    """Caller must first bind the exact unique private active client/profile/card.

    No normalization, CUIT, legacy lookup, permission or event publication.
    """
    if (not _exact_identifier(profile_id) or not _exact_identifier(card_id)
            or not canonical_route_period((tax, obligation, jurisdiction), period)):
        raise ValueError("Identidad de etapa no canónica.")
    return sha256(json.dumps([VERSION, profile_id, card_id, tax, obligation, jurisdiction, period],
                             ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def read_stage_events(engine, keys, *, role):
    """Private reader, only already enabled existing ledger and exact V1 keys.

    Caller supplies keys derived from a validated full inventory, not UI input.
    Read-only PostgreSQL transaction; no query at all for disabled/other roles.
    None means disabled or unavailable, not evidence of absence.
    """
    if role != "admin_general" or not live_enabled():
        return None
    keys = tuple(dict.fromkeys(keys))
    if not keys:
        return []
    if any(not isinstance(k, str) or not HEX.fullmatch(k) for k in keys):
        raise ValueError("Claves de etapa inválidas.")
    if engine is None or engine.dialect.name != "postgresql":
        return None
    # Batch IN to keep parameter count bounded, never scan the full event table.
    query = text("""SELECT event_id, obligation, observed, operation, state, evidence, source
        FROM fiscal_worker_events WHERE source IN :sources AND obligation IN :keys""").bindparams(bindparam("keys", expanding=True), bindparam("sources", expanding=True))
    rows = []
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = 15000"))
            for start in range(0, len(keys), 300):
                rows.extend(dict(r) for r in conn.execute(query, {"sources": ("authorized_reader", "authorized_operator"), "keys": keys[start:start+300]}).mappings())
    except Exception:
        # Missing ledger, grant, connection or timeout: fail closed, do not
        # bootstrap, expose database exceptions or infer an empty result.
        return None
    return rows


def _period_start(period):
    year = int(period[:4]); month = (1 if period.endswith("-H1") else 7 if period.endswith("-H2")
                                     else int(period[5:7]) if MONTH.fullmatch(period) else 1)
    return datetime(year, month, 1, tzinfo=ART)


def _validated(event, key, period, now):
    fields = {"event_id", "obligation", "observed", "operation", "state", "evidence", "source"}
    if not isinstance(event, dict) or set(event) != fields or not all(isinstance(v, str) for v in event.values()):
        return None
    if event["source"] not in {"authorized_reader", "authorized_operator"} or event["obligation"] != key:
        return None
    if event["source"] == "authorized_operator" and (event["state"] not in {"revision_requerida","sesion_pausada"} or event["operation"] != "read" or event["evidence"]):
        return None
    rule = STATE_RULES.get(event["state"])
    if (not rule or event["operation"] not in ENABLED_OPS or rule[0] != event["operation"]
            or (not HEX.fullmatch(event["evidence"]) if rule[1] else bool(event["evidence"]))):
        return None
    try:
        recorded = datetime.fromisoformat(event["observed"])
        if recorded.utcoffset() is None or recorded > now or recorded < _period_start(period):
            return None
        # Existing ledger publisher's exact stable serialization.
        payload = {k: event[k] for k in fields if k != "event_id"}
        if sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest() != event["event_id"]:
            return None
        if recorded.astimezone(timezone.utc).isoformat(timespec="microseconds") != event["observed"]:
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    return recorded


def stage_observations(events, *, key, period, now):
    """Bounded display labels for valid V1 read/download events only.

    Generic acquisition is partial evidence, never a closed input set. Acuse,
    VEP and payment are separately observed documents, not newly executed tasks.
    Invalid/duplicate conflicting latest timestamps do not become evidence.
    """
    if now.utcoffset() is None or not HEX.fullmatch(key):
        raise ValueError("Reloj o clave de etapa inválidos.")
    groups = {"flow": [], "operator": [], "Adquisición": [], "DDJJ/acuse": [], "VEP": [], "Pago": []}
    targets = {"evidencia_descargada":"Adquisición", "acuse_verificado":"DDJJ/acuse",
               "vep_verificado":"VEP", "pago_verificado":"Pago"}
    seen = set(); invalid = False
    for event in events:
        if not isinstance(event, dict) or event.get("obligation") != key or event.get("source") not in {"authorized_reader", "authorized_operator"}:
            continue
        when = _validated(event,key,period,now)
        if when is None:
            invalid = True
            continue
        if event["event_id"] in seen:
            continue
        seen.add(event["event_id"])
        target = "operator" if event["source"] == "authorized_operator" else targets.get(event["state"], "flow")
        groups[target].append((when,event["state"],event["event_id"]))
    latest = {}; conflict = False
    for target, values in groups.items():
        if not values: continue
        moment = max(v[0] for v in values)
        tied = [v for v in values if v[0] == moment]
        if len(tied) != 1:
            conflict = True
            continue
        latest[target] = tied[0]
    if invalid or conflict:
        # Never display a selectively trusted subset if the exact key itself
        # has an inconsistent event. Requires documented private review.
        return {}, "Registro de etapa inconsistente; requiere revisión autorizada."
    output = {}
    for target, label in {"Adquisición":"Evidencia descargada (parcial, observar alcance)",
                          "DDJJ/acuse":"Acuse verificado (observado)", "VEP":"VEP verificado (observado)",
                          "Pago":"Pago verificado (observado)"}.items():
        if target in latest: output[target] = label
    if "operator" in latest:
        when, attestation, _ = latest["operator"]
        label = {"revision_requerida":"Revisión requerida (declarada por operador)",
                 "sesion_pausada":"Sesión pausada (declarada por operador)"}[attestation]
        output["Observación operadora"] = label + " · " + when.astimezone(ART).strftime("%d/%m/%Y %H:%M ART")
    if any(k != "operator" for k in latest):
        output["Última observación"] = max(v[0] for k,v in latest.items() if k!="operator").astimezone(ART).strftime("%d/%m/%Y %H:%M ART")
    state = latest.get("flow", (None,None,None))[1]
    blocker = {"sesion_pausada":"Sesión pausada; requiere acceso autorizado.",
               "reintento_programado":"Reintento registrado; no confirma ejecución.",
               "revision_requerida":"Excepción observada; revisión requerida.",
               "lectura_recuperada":"Lectura recuperada; faltan fuentes/revisión documental completas."}.get(state)
    if "operator" in latest:
        operator_note = "Observación operadora; no acredita consulta ni descarga."
        blocker = f"{blocker} {operator_note}" if blocker else operator_note
    return output, blocker
