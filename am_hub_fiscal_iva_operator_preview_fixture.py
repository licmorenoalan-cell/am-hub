"""Review-bound operator IVA preview contract (synthetic only).

No UI, vendor, database, persistence, authentication issuance or real-source
verifier. A future restricted server-side provider must supply the current
scope and independently captured source evidence; none exists in this module.
Never instantiate a provider from upload/form data or treat a hash as issuer proof.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol
import re

from am_hub_fiscal_card_schedule import TZ, plan
from am_hub_fiscal_operator_scope import card_revision
from am_hub_fiscal_scope_export import matches_scope, pin_for, unique_in_scope
from am_hub_fiscal_supervised_agenda import agenda_revision
from am_hub_fiscal_iva_input_fixture import estimate_fixture, fixture_pin


@dataclass(frozen=True)
class ReviewedScope:
    """Server-derived authorization/snapshot, not a user form or bearer token."""
    actor: str
    role: str
    authenticated: bool
    allowed: tuple
    client: str
    profile: str
    card: str
    cuit: str
    period: str
    card_pin: str
    card_rev: str
    agenda_rev: str
    issued_at: datetime
    expires_at: datetime
    source_review_rev: str
    clients: tuple
    profiles: tuple
    cards: tuple


@dataclass(frozen=True)
class ReviewedInput:
    manifest: dict
    control: dict
    balances: dict
    # Distinct captured official-source review records (not the six TXT hashes),
    # e.g. source owner/period and independent prior balance/adjustment scope.
    source_proofs: dict

    def revision(self):
        return fixture_pin(dict(manifest=self.manifest,control=self.control,
                                balances=self.balances,source_proofs=self.source_proofs))


class RestrictedPreviewReader(Protocol):
    """Future in-process trusted provider; never a client-supplied object.

    `read_current` derives active authenticated admin, allowlist, exact account,
    card/profile and complete duplicate-checked scope from a single consistent
    read-only snapshot, plus trusted authoritative reviewed sources. `now` is
    server time, not a date from the upload. No upload values enter this call.
    """
    def read_current(self) -> tuple[ReviewedScope, ReviewedInput]: ...
    def now(self) -> datetime: ...


PROOFS = {"ledger_owner_period", "deductions_owner_period", "independent_totals",
          "previous_technical_balance", "previous_free_balance_and_uses",
          "current_adjustments_and_payment_coverage"}


def _require(condition):
    if not condition:
        raise ValueError("Vista previa retenida: alcance o evidencia no verificables.")


def _utc(value):
    return type(value) is datetime and value.tzinfo is not None and value.utcoffset()==timedelta(0)


def _check_scope(scope, reviewed, now, calendar):
    _require(type(scope) is ReviewedScope and type(reviewed) is ReviewedInput)
    _require(scope.authenticated is True and scope.role=="admin_general" and bool(scope.actor)
             and all(type(v) is str and v.startswith("DEMO-") for v in
                     (scope.actor,scope.client,scope.profile,scope.card))
             and type(scope.allowed) is tuple and scope.client in scope.allowed
             and all(type(v) is str and v.startswith("DEMO-") for v in scope.allowed)
             and _utc(now) and _utc(scope.issued_at) and _utc(scope.expires_at)
             and scope.issued_at<=now<scope.expires_at
             and timedelta(0)<scope.expires_at-scope.issued_at<=timedelta(minutes=3))
    _require(len(scope.clients)==1 and scope.clients[0].get("cliente")==scope.client
             and len(scope.profiles)==1 and scope.profiles[0].get("id")==scope.profile
             and scope.profiles[0].get("cliente")==scope.client
             and scope.profiles[0].get("cuit")==scope.cuit)
    selected=unique_in_scope(scope.cards,scope.client,scope.period,scope.card)
    _require(sum(row.get("id")==scope.card for row in scope.cards)==1
             and matches_scope(selected,scope.client,scope.period)
             and pin_for(selected)==scope.card_pin and card_revision(selected)==scope.card_rev
             and str(selected.get("estado", "")).strip().casefold()=="pendiente")
    projected,blocked=plan(scope.profile,scope.profile,[scope.card],
                            [dict(scope.clients[0],id=scope.profile)],scope.profiles,scope.cards,
                            calendar=calendar,_fixture=True)
    _require(not blocked and len(projected)==1)
    item=projected[0]
    _require((item["key"].tax,item["key"].jurisdiction,item["key"].period)==("IVA","NACIONAL",scope.period)
             and selected.get("fecha_limite")==item["due"].isoformat()
             and scope.agenda_rev==agenda_revision(dict(card=scope.card,tax="IVA",jurisdiction="NACIONAL",
                 period=scope.period,legal_due=item["due"].isoformat(),legal_source=item["source"])))
    _require(scope.source_review_rev==reviewed.revision())
    m=reviewed.manifest
    _require(m.get("cuit")==scope.cuit and m.get("period")==scope.period and m.get("profile")==scope.profile)
    proofs=reviewed.source_proofs
    _require(type(proofs) is dict and set(proofs)==PROOFS)
    # Proof schema here is synthetic, not an issuer authentication scheme.
    hashes=[]
    for role,proof in proofs.items():
        _require(type(proof) is dict and set(proof)=={"source","cuit","period","observed_on","sha256"}
                 and proof["source"]=="DEMO_REVIEW_"+role and proof["cuit"]==scope.cuit
                 and proof["period"]==scope.period and proof["observed_on"]==now.astimezone(TZ).date().isoformat()
                 and type(proof["sha256"]) is str and re.fullmatch("[0-9a-f]{64}",proof["sha256"]))
        hashes.append(proof["sha256"])
    _require(len(set(hashes))==len(hashes) and not set(hashes)&{
        value["sha256"] for value in m["files"].values()})


def preview_calculation_fixture(reader: RestrictedPreviewReader, files, *, calendar=None):
    """No input-controlled scope, no files stored, no raw data in output.

    Deliberately synthetic, even if a caller constructs a mock reader. Never
    invoke in production or convert real uploaded data into 00-prefixed data.
    """
    try:
        scope,reviewed=deepcopy(reader.read_current())
        now=reader.now()
        _check_scope(scope,reviewed,now,calendar)
        _require(type(files) is dict)
        result=estimate_fixture(dict(files),reviewed.manifest,reviewed.control,reviewed.balances,
                                observed_on=now.astimezone(TZ).date())
        # An interrupted or changed scope/source review invalidates the result.
        final,final_reviewed=deepcopy(reader.read_current())
        finish=reader.now()
        _require(_utc(finish) and finish>=now)
        _check_scope(final,final_reviewed,finish,calendar)
        _require(final==scope and final_reviewed.revision()==scope.source_review_rev)
        return result
    except Exception:
        # Neither exception strings nor a concatenated input record may leak.
        return {"mode":"HOLD", "reason":"Alcance, archivos o controles sin verificar.",
                "presentacion_allowed":False,"import_allowed":False,"vep_allowed":False,
                "draft_allowed":False,"payment_allowed":False,"external_actions":0}


def preview_operator_calculation(*args, **kwargs):
    """Real entry point is deliberately closed until a restricted source adapter exists."""
    return {"mode":"HOLD", "reason":"Falta lector restringido de fuentes oficiales y alcance vigente.",
            "presentacion_allowed":False,"import_allowed":False,"vep_allowed":False,
            "draft_allowed":False,"payment_allowed":False,"external_actions":0}
