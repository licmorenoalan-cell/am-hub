"""Supervised, one-card HOLD observations. No native receipt trust or portal access.

The browser chooses a stage from a fixed list. All fiscal identity, time,
grant creation and binding are server-side. Only an operator attestation is
recorded; a local receipt never becomes verified reader evidence in this path.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os

from sqlalchemy import text
from am_hub_fiscal_operator_pg import _digest, new_id
from am_hub_fiscal_operator_scope import SESSION, GRANT, end_login
from am_hub_fiscal_progress import explicit, verified_stage_card_key
from am_hub_fiscal_status import live_enabled
from am_hub_fiscal_stage_key import HEX, ART
from am_hub_fiscal_managed_acl import MANAGED_BOOTSTRAP_EDGE_REJECT, MANAGED_INACCESSIBLE_EXTENSION_SELECT

PURPOSE = "stage-ingest-v1"
SOURCE = "authorized_operator"
STATES = {"revision_requerida": "Revisión documental requerida",
          "sesion_pausada": "Sesión fiscal pausada"}
SESSION_KEY = "_fiscal_stage_ingest_intent"
MAX_AGE = timedelta(minutes=3)


def enabled():
    return (os.getenv("AMHUB_FISCAL_STAGE_INGEST") == "1" and live_enabled()
            and bool(HEX.fullmatch(os.getenv("AMHUB_FISCAL_STAGE_INGEST_KEY", ""))))


def _hash(*values):
    return sha256(json.dumps(values, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":")).encode()).hexdigest()


def _utc(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Reloj inválido.")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _row(key, observed, stage):
    if not HEX.fullmatch(key) or stage not in STATES:
        raise ValueError("Observación no admitida.")
    row = dict(obligation=key, observed=_utc(observed), operation="read",
               state=stage, evidence="", source=SOURCE)
    row["event_id"] = sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
    return row


def _resolve(snapshot, *, role, allowed, client, profile_id, card_id, route, period):
    # Exact, full inventory only. No partial inventory or UI-derived key.
    key = verified_stage_card_key(snapshot, role=role, allowed=allowed,
        client=client, profile_id=profile_id, card_id=card_id,
        tax=route[0], obligation=route[1], jurisdiction=route[2], period=period)
    account, = (dict(r) for r in snapshot["clients"] if r.get("cliente") == client)
    profile, = (dict(r) for r in snapshot["profiles"] if r.get("id") == profile_id)
    card, = (dict(r) for r in snapshot["tasks"] if r.get("id") == card_id)
    return key, _hash(card), _hash(account, profile)


def candidate(snapshot, *, role, allowed, now):
    """A single explicitly configured private key, never shown in the UI."""
    if not enabled() or role != "admin_general" or now.utcoffset() is None:
        return None
    return resolve_configured_scope(snapshot, role=role, allowed=allowed, now=now,
                                    expected=os.environ["AMHUB_FISCAL_STAGE_INGEST_KEY"])


def resolve_configured_scope(snapshot, *, role, allowed, now, expected):
    """Pure existing one-card scope validation; no permission, grant or writer."""
    if (role != "admin_general" or now.utcoffset() is None
            or not isinstance(expected, str) or not HEX.fullmatch(expected)):
        return None
    # Identify the exact scope from existing server inventory, then revalidate
    # the complete inventory. No UI identifiers or caller-created keys.
    from am_hub_fiscal_stage_key import stage_card_key
    found = []
    for card in snapshot["tasks"]:
        ident = explicit(card)
        client = card.get("cliente")
        if not ident or client not in allowed:
            continue
        route, period, _ = ident
        if route != ("IVA", "MENSUAL", "NACIONAL") or period >= now.astimezone(ART).strftime("%Y-%m"):
            continue
        for profile in snapshot["profiles"]:
            if profile.get("cliente") != client:
                continue
            try:
                key = stage_card_key(profile.get("id"), card.get("id"), *route, period)
            except (ValueError, TypeError):
                continue
            if key == expected:
                found.append((client, profile["id"], card["id"], route, period))
    if len(found) != 1:
        return None
    client, profile_id, card_id, route, period = found[0]
    try:
        _resolve(snapshot, role=role, allowed=allowed, client=client,
                 profile_id=profile_id, card_id=card_id, route=route, period=period)
    except (ValueError, PermissionError, TypeError):
        return None
    return found[0]


@dataclass(frozen=True)
class _Intent:
    permit: str
    actor: str
    key: str
    scope: tuple
    revision: str
    account: str
    observed: datetime
    stage: str


def _binding(session, intent):
    # All fields restricted ASCII. SQL verifies the same purpose-separated
    # binding before consuming the registry lease in the append transaction.
    event = _row(intent.key, intent.observed, intent.stage)
    body = "|".join((PURPOSE, _digest("login-v1", session), intent.key,
                     event["observed"], intent.stage, event["event_id"],
                     intent.revision, intent.account))
    return sha256(body.encode()).hexdigest()


def _login(state, active_admin):
    actor = state.get("username")
    login = state.get(SESSION)
    if (not enabled() or state.get("auth") is not True or state.get("logged_in") is not True
            or state.get("role") != "admin_general" or not actor
            or not login or login[0] != actor or not active_admin(actor)
            or state.get(GRANT)):
        raise PermissionError("Permiso de observación no disponible.")
    return login


def issue(state, *, snapshot, allowed, stage, active_admin, now):
    actor, session, registry = _login(state, active_admin)
    if stage not in STATES or state.get(SESSION_KEY):
        raise PermissionError("Observación no admitida o permiso existente.")
    selected = candidate(snapshot, role=state["role"], allowed=allowed, now=now)
    if selected is None:
        raise PermissionError("No hay tarjeta única habilitada.")
    client, profile_id, card_id, route, period = selected
    key, revision, account = _resolve(snapshot, role=state["role"], allowed=allowed,
        client=client, profile_id=profile_id, card_id=card_id, route=route, period=period)
    intent = _Intent(new_id(), actor, key, selected, revision, account, now, stage)
    # New dedicated binding using the existing database registry. No ordinary
    # fiscal_status.Grant; no reuse of export or read-link commitment.
    registry.issue_stage(actor, session, intent.permit, _binding(session, intent))
    state[SESSION_KEY] = intent


def commit(state, *, snapshot, allowed, active_admin, append, now):
    """One explicit confirmation. Uncertain result closes session; no retry."""
    actor, session, registry = _login(state, active_admin)
    intent = state.get(SESSION_KEY)
    try:
        if (type(intent) is not _Intent or intent.actor != actor
                or now.utcoffset() is None or not timedelta(0) <= now - intent.observed < MAX_AGE
                or candidate(snapshot, role=state["role"], allowed=allowed, now=now) != intent.scope):
            raise PermissionError("Permiso vencido o no coincide.")
        client, profile_id, card_id, route, period = intent.scope
        key, revision, account = _resolve(snapshot, role=state["role"], allowed=allowed,
            client=client, profile_id=profile_id, card_id=card_id, route=route, period=period)
        if (key, revision, account) != (intent.key, intent.revision, intent.account):
            raise PermissionError("La tarjeta o cuenta cambió.")
        # append uses separate least-privilege DB identity; it atomically
        # checks/consumes the same registry lease and inserts a single event.
        return append(actor, session, intent, _binding(session, intent))
    finally:
        state.pop(SESSION_KEY, None)
        end_login(state)


def append_hold(engine, actor, session, intent, binding):
    """Only the dedicated stage function; no direct INSERT, no generic role."""
    if not enabled() or engine.dialect.name != "postgresql":
        raise PermissionError("Registro no habilitado.")
    row = _row(intent.key, intent.observed, intent.stage)
    with engine.begin() as db:
        safe = db.execute(text(f"""
          SELECT NOT (current_setting('is_superuser')='on'
             OR (SELECT rolbypassrls FROM pg_catalog.pg_roles WHERE rolname=current_user)
             OR has_schema_privilege(current_user,'fiscal_stage_private','CREATE')
             OR EXISTS (SELECT FROM pg_catalog.pg_class c
                  JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                  WHERE n.nspname NOT IN ('pg_catalog','information_schema')
                    AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp%'
                    AND c.relkind IN ('r','p','v','m','f')
                    AND (((has_table_privilege(current_user,c.oid,'SELECT')
                          OR has_any_column_privilege(current_user,c.oid,'SELECT'))
                          AND ({MANAGED_INACCESSIBLE_EXTENSION_SELECT}
                            AND current_user=session_user
                            AND EXISTS(SELECT FROM pg_roles r WHERE r.rolname=current_user AND r.rolcanlogin
                              AND NOT(r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication)
                              AND NOT EXISTS(SELECT FROM pg_auth_members m WHERE {MANAGED_BOOTSTRAP_EDGE_REJECT})) IS NOT TRUE)
                         OR has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                         OR has_any_column_privilege(current_user,c.oid,'INSERT,UPDATE,REFERENCES')))
             OR has_table_privilege(current_user,'public.fiscal_worker_events',
                    'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
             OR has_any_column_privilege(current_user,'public.fiscal_worker_events',
                    'SELECT,INSERT,UPDATE,REFERENCES')
             OR has_table_privilege(current_user,(SELECT c.oid FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='fiscal_operator_private' AND c.relname='lease'),
                    'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
             OR has_any_column_privilege(current_user,(SELECT c.oid FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='fiscal_operator_private' AND c.relname='lease'),
                    'SELECT,INSERT,UPDATE,REFERENCES')
             OR EXISTS (SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='fiscal_operator_private' AND p.proname='transition' AND has_function_privilege(current_user,p.oid,'EXECUTE'))
             OR NOT has_function_privilege(current_user,
                    'fiscal_stage_private.append_hold(text,text,text,text,text,text,text,text,text,text)','EXECUTE')
             OR pg_has_role(current_user,(SELECT proowner FROM pg_catalog.pg_proc WHERE
                    oid='fiscal_stage_private.append_hold(text,text,text,text,text,text,text,text,text,text)'::regprocedure),'MEMBER'))
        """)).scalar_one()
        if not safe:
            raise PermissionError("El rol del registro no está acotado.")
        accepted = db.execute(text("""SELECT fiscal_stage_private.append_hold(
            :actor,:session,:permit,:binding,:key,:observed,:stage,:event_id,:revision,:account)
        """), dict(actor=_digest("actor-v1", actor), session=_digest("login-v1", session),
                    permit=intent.permit, binding=binding, key=row["obligation"],
                    observed=row["observed"], stage=row["state"], event_id=row["event_id"],
                    revision=intent.revision, account=intent.account)).scalar_one()
        if accepted is not True:
            raise PermissionError("El permiso no fue consumido.")
    return True
