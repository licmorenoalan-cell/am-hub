"""One existing blank master-profile fact, no onboarding/card/authority change."""
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import json

from sqlalchemy import text
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_onboarding_access import _patterns, _match
from am_hub_fiscal_stage_key import ART

VALUE = "Responsable inscripto"
ERROR = "No se pudo verificar la ficha, alcance o evidencia actual. No se hicieron cambios."


class FactHold(ValueError):
    pass


@dataclass(frozen=True)
class Evidence:
    """Operator attestation of a current official inscription, not authentication."""
    owner: str
    valid_from: date
    valid_to: date
    observed: date
    reference: str
    attested: bool


@dataclass(frozen=True)
class Preview:
    fingerprint: str
    actor: str
    client: str
    evidence_digest: str


def _require(ok):
    if not ok:
        raise FactHold(ERROR)


def _authority(state, active_admin, allowed, client):
    actor = state.get("username")
    _require(state.get("role") == "admin_general" and state.get("auth") is True
             and state.get("logged_in") is True and isinstance(actor, str) and bool(actor)
             and isinstance(client, str) and client in allowed and client.strip() == client
             and active_admin(actor) is True)
    return actor


def _evidence(evidence, now):
    _require(type(evidence) is Evidence and isinstance(now, datetime) and now.utcoffset() is not None)
    today = now.astimezone(ART).date()
    _require(all(type(v) is date for v in (evidence.valid_from, evidence.valid_to, evidence.observed))
             and evidence.observed == today and evidence.valid_from <= today <= evidence.valid_to
             and evidence.attested is True and isinstance(evidence.reference, str)
             and 8 <= len(evidence.reference.strip()) <= 160
             and all(c.isprintable() for c in evidence.reference))
    owner = validate_cuit(evidence.owner)
    digest = sha256(json.dumps([owner, evidence.valid_from.isoformat(), evidence.valid_to.isoformat(),
                                 evidence.observed.isoformat(), evidence.reference.strip(), VALUE],
                                separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    return owner, digest


def _exact(conn, client, owner):
    params = dict(_patterns([client]), client=client, owner=owner)
    # Only aggregate alias and duplicate identity checks outside exact account.
    for table in ("clientes", "fiscal_clientes"):
        _require(not conn.execute(text(
            f'SELECT EXISTS(SELECT 1 FROM public."{table}" WHERE '
            f'cliente IS DISTINCT FROM :client AND {_match("cliente")})'), params).scalar_one())
    masters = list(conn.execute(text(
        'SELECT estado FROM public.clientes WHERE cliente=:client LIMIT 2'), params).mappings())
    profiles = list(conn.execute(text(
        'SELECT id,cuit,condicion_iva,to_jsonb(p)::text AS revision FROM public.fiscal_clientes p '
        'WHERE cliente=:client LIMIT 2'), params).mappings())
    _require(len(masters) == len(profiles) == 1
             and str(masters[0]["estado"]).strip().casefold() in ("activo", "activa"))
    p = profiles[0]
    _require(isinstance(p["id"], str) and bool(p["id"]) and validate_cuit(p["cuit"]) == owner
             and (p["condicion_iva"] is None or isinstance(p["condicion_iva"], str) and not p["condicion_iva"].strip()))
    _require(not conn.execute(text(
        "SELECT EXISTS(SELECT 1 FROM public.fiscal_clientes WHERE cliente IS DISTINCT FROM :client "
        "AND (id=:id OR regexp_replace(coalesce(cuit::text,''),'[^0-9]','','g')=:owner))"),
        dict(params, id=p["id"])).scalar_one())
    fingerprint = sha256(p["revision"].encode()).hexdigest()
    return p["id"], p["revision"], fingerprint


def preview(engine, *, state, active_admin, allowed, client, evidence, now):
    try:
        actor = _authority(state, active_admin, allowed, client)
        owner, digest = _evidence(evidence, now)
        _require(engine.dialect.name == "postgresql")
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = 15000"))
            conn.execute(text("SET LOCAL row_security = off"))
            _, _, fingerprint = _exact(conn, client, owner)
        _require(_authority(state, active_admin, allowed, client) == actor)
        return Preview(fingerprint, actor, client, digest)
    except Exception:
        raise FactHold(ERROR) from None


def apply(engine, *, state, active_admin, allowed, client, evidence, now, reviewed, confirmed):
    try:
        _require(confirmed is True and type(reviewed) is Preview and engine.dialect.name == "postgresql")
        actor = _authority(state, active_admin, allowed, client)
        owner, digest = _evidence(evidence, now)
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL lock_timeout = 5000"))
            conn.execute(text("SET LOCAL statement_timeout = 15000"))
            conn.execute(text("SET LOCAL row_security = off"))
            # Protect against new competing aliases/profiles as well as row edits.
            conn.execute(text('LOCK TABLE public.clientes, public.fiscal_clientes IN SHARE ROW EXCLUSIVE MODE'))
            key, revision, fingerprint = _exact(conn, client, owner)
            _require(reviewed == Preview(fingerprint, actor, client, digest)
                     and _authority(state, active_admin, allowed, client) == actor)
            result = conn.execute(text(
                'UPDATE public.fiscal_clientes p SET condicion_iva=:value '
                'WHERE id=:id AND cliente=:client AND to_jsonb(p)::text=:revision '
                'RETURNING condicion_iva'), {"value":VALUE,"id":key,"client":client,"revision":revision})
            _require(result.scalar_one() == VALUE)
            # Postflight inside the same transaction. No implicit default or
            # trigger may alter any other profile field (including NULLs).
            _require(conn.execute(text(
                "SELECT condicion_iva=:value AND (to_jsonb(p)-'condicion_iva')="
                "(CAST(:revision AS jsonb)-'condicion_iva') FROM public.fiscal_clientes p "
                "WHERE id=:id AND cliente=:client"),
                {"value":VALUE,"id":key,"client":client,"revision":revision}).scalar_one() is True)
        return True
    except Exception:
        raise FactHold(ERROR) from None
