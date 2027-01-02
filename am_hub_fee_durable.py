"""Review-only trusted-server admission for future private fee ledger.

No ledger connection, UI mutation, scheduler, secret or issuer. The current
authenticated app may resolve exact party identity only via its existing
read-only master scope. Intent creation requires explicit reviewed inputs;
separate NOLOGIN roles and one-use database permits must be commissioned later.
"""
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
import os
import re
import secrets

from sqlalchemy import text
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_onboarding_access import _patterns,_match
from am_hub_fee_planner import Terms,InvoiceCheck,_month,_job,_amount,_reference
from am_hub_fee_ipc import OfficialIPC,URL

HEX=re.compile(r"[a-f0-9]{64}")
ID=re.compile(r"[A-Za-z0-9_-]{1,128}")
PREFIXES={"20","23","24","27","30","33","34"}

@dataclass(frozen=True)
class Scope:
    issuer: str
    receiver: str
    issuer_profile: str
    receiver_profile: str
    issuer_cuit: str
    receiver_cuit: str
    label_hash: str
    key: str

@dataclass(frozen=True)
class Intent:
    token: str
    actor: str
    purpose: str
    payload: dict

class DurableHold(ValueError):
    pass

def _require(x):
    if not x:raise DurableHold("Alcance o revisión de honorarios no verificable.")

def _digest(*values):
    return sha256(json.dumps(values,ensure_ascii=False,sort_keys=True,separators=(",",":"),default=str).encode()).hexdigest()

def _key(ip,rp,ic,rc):
    return sha256(("AMHUB_OWN_FEE_SCOPE_V1|"+ "|".join((ip,rp,ic,rc))).encode()).hexdigest()

def _party_id(v):
    return isinstance(v,str) and bool(ID.fullmatch(v))

def _hex(v):
    return isinstance(v,str) and bool(HEX.fullmatch(v))

def _authority(state,active_admin,allowed,issuer,receiver):
    actor=state.get("username")
    _require(state.get("role")=="admin_general" and state.get("auth") is True
      and state.get("logged_in") is True and isinstance(actor,str) and bool(actor)
      and issuer!=receiver and issuer in allowed and receiver in allowed
      and active_admin(actor) is True)
    return _digest("AMHUB_OWN_FEE_ACTOR_V1",actor)

def resolve_parties(engine,*,state,active_admin,allowed,issuer,receiver,issuer_profile,receiver_profile):
    """Exact active master identities only, no broad profile data or fallback."""
    try:
        actor=_authority(state,active_admin,allowed,issuer,receiver)
        _require(engine.dialect.name=="postgresql" and _party_id(issuer_profile) and _party_id(receiver_profile) and issuer_profile!=receiver_profile)
        values=[]
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = 15000"));conn.execute(text("SET LOCAL row_security = off"))
            for name,pid in ((issuer,issuer_profile),(receiver,receiver_profile)):
                _require(isinstance(name,str) and name.strip()==name)
                args=dict(_patterns([name]),name=name,pid=pid)
                for table in ("clientes","fiscal_clientes"):
                    _require(not conn.execute(text(f'SELECT EXISTS(SELECT 1 FROM public."{table}" WHERE cliente IS DISTINCT FROM :name AND {_match("cliente")})'),args).scalar_one())
                owners=list(conn.execute(text("SELECT estado FROM public.clientes WHERE cliente=:name LIMIT 2"),args).mappings())
                profiles=list(conn.execute(text("SELECT id,cuit FROM public.fiscal_clientes WHERE cliente=:name LIMIT 2"),args).mappings())
                _require(len(owners)==len(profiles)==1 and str(owners[0]["estado"]).strip().casefold() in ("activo","activa")
                         and profiles[0]["id"]==pid)
                cuit=validate_cuit(profiles[0]["cuit"]);_require(cuit[:2] in PREFIXES)
                _require(not conn.execute(text("SELECT EXISTS(SELECT 1 FROM public.fiscal_clientes WHERE cliente IS DISTINCT FROM :name AND (id=:pid OR regexp_replace(coalesce(cuit::text,''),'[^0-9]','','g')=:owner))"),dict(args,owner=cuit)).scalar_one())
                values.append(cuit)
        _require(values[0]!=values[1] and actor==_authority(state,active_admin,allowed,issuer,receiver))
        return Scope(issuer,receiver,issuer_profile,receiver_profile,*values,_digest("AMHUB_OWN_FEE_CLIENT_V1",receiver),
                     _key(issuer_profile,receiver_profile,*values))
    except Exception:raise DurableHold("Identidad de emisor/receptor no verificable.") from None

def deployment_enabled():
    # Future deployment must provide an independently approved scoped connector.
    # No generic application-engine fallback or access to credentials here.
    return os.getenv("AMHUB_OWN_FEE_LEDGER")=="1"

def require_commissioned_connector():
    # This review increment intentionally exposes no executable DB gateway.
    # A switch alone cannot commission a role, permit issuer, or legal action.
    raise DurableHold("Registro durable sin conexión técnica comisionada.")

def _intent(scope,purpose,payload,*,state,active_admin,allowed,confirmed):
    _require(type(scope) is Scope and confirmed is True)
    actor=_authority(state,active_admin,allowed,scope.issuer,scope.receiver)
    _require(scope.key==_key(scope.issuer_profile,scope.receiver_profile,scope.issuer_cuit,scope.receiver_cuit))
    return Intent(secrets.token_hex(32),actor,purpose,dict(scope_key=scope.key,**payload))

def agreement_intent(scope,terms,*,expected_revision,evidence_hash,state,active_admin,allowed,confirmed):
    _require(type(terms) is Terms and terms.client==scope.receiver and terms.verified is True
             and type(terms.active) is bool and type(terms.full_first_month) is bool and _reference(terms.reference)
             and _hex(evidence_hash) and type(expected_revision) is int and 0<=expected_revision<10**8)
    _amount(terms.base_amount);_month(terms.billing_from);_month(terms.base_month)
    if terms.billing_to:_month(terms.billing_to)
    payload=dict(expected_revision=expected_revision,issuer_profile=scope.issuer_profile,
      receiver_profile=scope.receiver_profile,issuer_cuit=scope.issuer_cuit,receiver_cuit=scope.receiver_cuit,
      client_label_hash=scope.label_hash,billing_from=terms.billing_from,billing_to=terms.billing_to,base_month=terms.base_month,
      base_amount=terms.base_amount,currency=terms.currency,adjustment=terms.adjustment,first_adjustment=terms.first_adjustment,
      lag_months=terms.lag_months,rounding=terms.rounding,active=terms.active,full_first_month=terms.full_first_month,evidence_hash=evidence_hash)
    return _intent(scope,"agreement",payload,state=state,active_admin=active_admin,allowed=allowed,confirmed=confirmed)

def _review(scope,plan,period):
    _month(period)
    _require(isinstance(plan,dict) and plan.get("execution") is False)
    matches=[x for x in plan.get("rows",[]) if x.get("Cliente")==scope.receiver and x.get("Mes servicio")==period]
    key=_job(scope.receiver,period)
    _require(len(matches)==1 and matches[0].get("Estado")=="Lista para revisión"
             and plan.get("keys",()).count(key)==1 and _hex(plan.get("revisions",{}).get(key)))
    return matches[0],plan["revisions"][key]

def _reservation_payload(scope,plan,check,ipc,*,period,agreement_revision,today,account_clear):
    row,revision=_review(scope,plan,period)
    _require(type(today) is date and type(check) is InvoiceCheck and check.client==scope.receiver and check.period==period
             and check.status=="NO_EMITIDA" and check.observed==today and not check.proof and _reference(check.reference)
             and account_clear is True and type(agreement_revision) is int and agreement_revision>=1)
    amount=row.get("Honorario previsto");_amount(amount)
    months=row.get("IPC períodos","").split(", ") if row.get("IPC períodos") else []
    entries=[]
    for month in months:
        m=[x for x in ipc if type(x) is OfficialIPC and x.period==month]
        _require(len(m)==1 and URL.fullmatch(m[0].source) and _hex(m[0].digest) and m[0].published<=today)
        entries.append((m[0].period,m[0].source,m[0].digest,str(m[0].percent),m[0].published.isoformat()))
    ipchash=_digest("AMHUB_OWN_FEE_IPC_V1",entries) if entries else ""
    return dict(agreement_revision=agreement_revision,period=period,preview_revision=revision,
        amount=amount,currency=row["Moneda"],check_state="declared_no_invoice",check_date=today.isoformat(),
        check_hash=_digest("AMHUB_OWN_FEE_CHECK_V1",check.client,check.period,check.status,check.observed,check.reference),
        account_clear=True,ipc_hash=ipchash)

def reservation_intent(scope,plan,check,ipc,*,period,agreement_revision,today,account_clear,state,active_admin,allowed,confirmed):
    payload=_reservation_payload(scope,plan,check,ipc,period=period,agreement_revision=agreement_revision,today=today,account_clear=account_clear)
    return _intent(scope,"reserve",payload,state=state,active_admin=active_admin,allowed=allowed,confirmed=confirmed)

def revalidation_intent(scope,plan,check,ipc,*,period,agreement_revision,expected_version,today,account_clear,state,active_admin,allowed,confirmed):
    _require(type(expected_version) is int and expected_version>=1)
    payload=_reservation_payload(scope,plan,check,ipc,period=period,agreement_revision=agreement_revision,today=today,account_clear=account_clear)
    return _intent(scope,"revalidate",dict(payload,expected_version=expected_version),
                   state=state,active_admin=active_admin,allowed=allowed,confirmed=confirmed)

def approval_intent(scope,plan,check,*,period,agreement_revision,expected_version,today,account_clear,state,active_admin,allowed,confirmed):
    _,revision=_review(scope,plan,period)
    _require(type(agreement_revision) is int and agreement_revision>=1 and type(expected_version) is int and expected_version>=1)
    _require(type(today) is date and type(check) is InvoiceCheck and check.client==scope.receiver and check.period==period
             and check.status=="NO_EMITIDA" and check.observed==today and not check.proof and _reference(check.reference)
             and account_clear is True)
    return _intent(scope,"approve",dict(agreement_revision=agreement_revision,period=period,preview_revision=revision,expected_version=expected_version,
        check_date=today.isoformat(),check_hash=_digest("AMHUB_OWN_FEE_CHECK_V1",check.client,check.period,check.status,check.observed,check.reference),account_clear=True),
                   state=state,active_admin=active_admin,allowed=allowed,confirmed=confirmed)

def hold_intent(scope,*,period,expected_version,check_state,check_hash,today,state,active_admin,allowed,confirmed):
    _month(period);_require(type(expected_version) is int and expected_version>=1 and type(today) is date
                           and check_state in ("declared_original","declared_nc","uncertain") and _hex(check_hash))
    return _intent(scope,"hold",dict(period=period,expected_version=expected_version,check_state=check_state,check_hash=check_hash,check_date=today.isoformat()),
                   state=state,active_admin=active_admin,allowed=allowed,confirmed=confirmed)

def read_intent(scope,*,period=None,state,active_admin,allowed,confirmed):
    if period is not None:_month(period)
    return _intent(scope,"read_period" if period is not None else "read_agreement",{} if period is None else {"period":period},
                   state=state,active_admin=active_admin,allowed=allowed,confirmed=confirmed)
