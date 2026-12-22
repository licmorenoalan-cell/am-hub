"""One schedulable IVA tick, scoped to a current AM Hub card and reviewed evidence."""
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Protocol

from am_hub_fiscal_card_schedule import plan, preview_existing_scope
from am_hub_fiscal_dispatch import Queue
from am_hub_fiscal_draft_pipeline import Scope, Evidence
from am_hub_fiscal_worker import SuspendedInput


@dataclass(frozen=True)
class Grant:
    scope: Scope
    account_name: str
    card_id: str
    expires: datetime
    review: str
    may_create_draft: bool = False
    agenda_revision: int = 1


@dataclass(frozen=True)
class Snapshot:
    clients: tuple
    profiles: tuple
    cards: tuple


@dataclass(frozen=True)
class Package:
    proof: Evidence
    fields: dict
    documents: dict
    existing_id: str = ""
    delivery: str = "unknown"  # sent, draft, reviewed_absent; never default to absent


class PortalRead(Protocol):
    """Read exact IVA scope; block on login, unexpected UI, missing proof or uncertainty.

    No submission methods, credential arguments, browser session export, or inferred payment.
    A permitted portal implementation must independently verify the identity and period,
    retrieve the DDJJ/acuse and, where applicable, retrieve current balance and VEP.
    """
    def read(self, scope: Scope, now: datetime) -> Package: ...


def tick(queue: Queue, grant: Grant, load: Callable[[Grant], Snapshot], reader: PortalRead,
         mailbox, now: datetime, scheduled: datetime, *, fixture=False):
    if any(v.utcoffset() is None for v in (now,scheduled,grant.expires)):
        raise ValueError("El horario y el permiso necesitan zona horaria.")
    if now > grant.expires:
        return "Bloqueado: permiso vencido"
    if now < scheduled:
        return "Programado"
    scope=grant.scope
    if (scope.tax, scope.jurisdiction) != ("IVA", "NACIONAL"):
        return "Bloqueado: esta ejecución solo admite IVA nacional"
    try:
        snapshot=load(grant)
        if fixture:
            if not scope.cuit.startswith("00") or not scope.profile_id.startswith("DEMO-"):
                return "Bloqueado: identidad no ficticia"
            rows,_=plan(scope.profile_id,scope.profile_id,(grant.card_id,),
                        snapshot.clients,snapshot.profiles,snapshot.cards,_fixture=True)
            if not any(r.get("id")==scope.profile_id and r.get("cuit")==scope.cuit
                       and r.get("cliente")==grant.account_name for r in snapshot.profiles):
                return "Bloqueado: no coincide la ficha"
        else:
            rows,_=preview_existing_scope(scope.profile_id,grant.account_name,scope.cuit,(grant.card_id,),
                                           snapshot.clients,snapshot.profiles,snapshot.cards)
        if len(rows)!=1 or (rows[0]["key"].tax,rows[0]["key"].jurisdiction,rows[0]["key"].period)!=(
                "IVA","NACIONAL",scope.period):
            return "Bloqueado: tarjeta no elegible para esta obligación"
        if reader is None:
            return "Bloqueado: falta conector fiscal autorizado"
        pack=reader.read(scope,now)
        if (pack.proof.scope!=scope or not pack.proof.accepted or pack.proof.due!=rows[0]["due"]
                or queue._binding(scope,pack.proof,pack.fields)!=grant.review):
            return "Bloqueado: falta conciliar evidencia o aprobar su revisión"
        if pack.delivery=="sent":
            return "Aviso ya enviado · no duplicar"
        if pack.delivery=="draft":
            if not pack.existing_id:
                return "Revisión humana: falta ID del borrador"
        elif pack.delivery!="reviewed_absent" or not grant.may_create_draft or pack.existing_id:
            return "Revisión humana: verificar Borradores y Enviados"
        queue.stage(scope,pack.proof,pack.fields,pack.documents,scheduled)
        return queue.tick(scope,pack.proof,pack.fields,mailbox,now,approved=grant.review,
                          existing_id=pack.existing_id or None,
                          absence_reviewed=pack.delivery=="reviewed_absent",
                          agenda_revision=grant.agenda_revision)
    except (ValueError,SuspendedInput):
        return "Revisión humana: no se pudo verificar alcance o evidencia"
