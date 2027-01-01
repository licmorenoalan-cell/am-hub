"""Explicit, separately confirmed administrative rollover of a closed month.

No filing or payment, no automatic scheduler, no completion of an old task.
The normal completion transaction remains unchanged.
"""
from __future__ import annotations
from dataclasses import dataclass

from datetime import date, datetime
from hashlib import sha256
import json
import os
from zoneinfo import ZoneInfo

from sqlalchemy import text

from am_hub_fiscal_progress import explicit, _identity_reasons, _client_label
from am_hub_fiscal_upcoming import MONTHLY, CLOSED, normalized_name, _positive_int, project_upcoming
from am_hub_tax_calendar import is_fiscal, load_calendar, metadata, shift_period
from am_hub_tasks import construir_siguiente_ocurrencia
from am_hub_onboarding_store import TASK_FIELDS
from collections import Counter

LABEL = "Preparar tarjetas del mes cerrado"
ART = ZoneInfo("America/Argentina/Buenos_Aires")
OPEN = {"a priorizar", "pendiente", "en curso", "en revisión"}
FLAG = "AMHUB_FISCAL_MONTH_ROLLOVER"


@dataclass(frozen=True)
class Proposal:
    # Private server-side row, not a browser parameter and never displayed.
    card: str
    revision: str
    label: str
    target: str
    due: str
    source: str
    status: str
    reason: str
    new: dict | None


def _today():
    return datetime.now(ART).date()


def closed_month(today):
    return shift_period(today.strftime("%Y-%m"), -1)


def _revision(client, profile, old, proposed, calendar):
    # Covers all fields used to create a row, plus exact profile and calendar.
    # Values remain private; never expose or log the preimage.
    return sha256(json.dumps([client, profile, old, proposed, calendar],
                            sort_keys=True, ensure_ascii=False, default=str,
                            separators=(",", ":")).encode()).hexdigest()


def propose(snapshot, *, role, allowed, today=None, calendar=None):
    if role != "admin_general":
        raise PermissionError("Solo administración general.")
    today = today or _today()
    target = closed_month(today)
    prior = shift_period(target, -1)
    calendar = load_calendar() if calendar is None else calendar
    clients, profiles, cards = (list(snapshot[k]) for k in ("clients","profiles","tasks"))
    names = Counter(normalized_name(c.get("cliente")) for c in clients)
    ids = Counter(r.get("id") for r in cards)
    result = []
    for old in cards:
        name, ident = old.get("cliente"), old.get("id")
        if (name not in allowed or normalized_name(old.get("estado")) in CLOSED
                or not is_fiscal(old)):
            continue
        parsed = explicit(old)
        # Unstructured cards can block a related route but are NOT counted as
        # missing monthly obligations. An unrelated calendar card is not a candidate.
        if not parsed or parsed[0] not in MONTHLY or parsed[1] != prior:
            continue
        route, _, meta = parsed
        label = f"{_client_label(name)} · {' / '.join(route)}"
        def add(status, reason="", due="", source="", new=None, revision=""):
            result.append(Proposal(ident,revision,label,target,due,source,status,reason,new))
        if normalized_name(old.get("estado")) not in OPEN:
            add("Bloqueada","Estado de origen no admitido o pausado."); continue
        if not isinstance(ident,str) or not ident or ids[ident] != 1:
            add("Bloqueada","Tarjeta de origen no única."); continue
        clients_exact = [c for c in clients if c.get("cliente")==name]
        if len(clients_exact)!=1 or normalized_name(clients_exact[0].get("estado")) not in {"activo","activa"}:
            add("Bloqueada","Cuenta no activa o ambigua."); continue
        problems,cuit,profile_id = _identity_reasons(name,names,profiles,cards)
        if problems:
            add("Bloqueada"," ".join(problems)); continue
        profile = next(p for p in profiles if p["id"]==profile_id)
        expected = ({"iibb_regimen": "Convenio Multilateral" if route[1]=="CM03" else "Local",
                     "iibb_jurisdiccion": route[2]} if route[0]=="IIBB" else
                    {"condicion_iva": "Responsable inscripto"} if route[0]=="IVA" else
                    {"condicion_iva": "Monotributo"} if route[0]=="MONOTRIBUTO" else {})
        if any(normalized_name(profile.get(k))!=normalized_name(v) for k,v in expected.items()):
            add("Bloqueada","Régimen fiscal de la ficha no confirmado o incompatible."); continue
        series = old.get("serie_id")
        if not isinstance(series,str) or not series.strip() or series.strip()!=series:
            add("Bloqueada","Serie explícita ausente."); continue
        if any(r.get("serie_id")==series and r.get("cliente")!=name for r in cards):
            add("Bloqueada","Serie compartida con otra cuenta."); continue
        if any(r.get("cliente")==name and is_fiscal(r) and explicit(r) is None for r in cards):
            add("Bloqueada","Otras tarjetas fiscales sin identidad verificable; revisar posible duplicidad."); continue
        if old.get("recurrente")!="Sí" or old.get("frecuencia")!="Mensual" or _positive_int(old.get("intervalo"))!=1:
            add("Bloqueada","Recurrencia mensual no explícita."); continue
        try:
            # Complete inventory, all previous and future cards, not just
            # open rows. Existing planner verifies series and route uniqueness.
            rows, blocked = project_upcoming(profile_id, profile_id, [ident],
                [dict(c,id=profile_id if c.get("cliente")==name else None) for c in clients],
                profiles, cards, inventory_complete=True,calendar=calendar)
        except (TypeError,ValueError,KeyError):
            add("Bloqueada","No se pudo validar la identidad de la recurrencia."); continue
        if ident in blocked or len(rows)!=1:
            add("Bloqueada",blocked.get(ident,"Recurrencia no única.")); continue
        row=rows[0]
        if row["periodo"]!=target:
            add("Bloqueada","El período no es el último mes cerrado."); continue
        if row["estado"]=="existente":
            add("Existente","Ya existe exactamente la siguiente tarjeta; no se duplica."); continue
        if row["estado"]!="proyectada" or not row["fecha_limite"]:
            add("Bloqueada",row.get("motivo") or row.get("motivo_fecha") or "Fecha oficial no verificada."); continue
        try:
            # Stable placeholder for revision equality; assign a real unique ID
            # only during the final locked insert.
            new=construir_siguiente_ocurrencia(old,"Rollover revisado",hoy=today,
                nueva_id="PREVIEW",perfiles=[profile],calendario=calendar)
        except (TypeError,ValueError,KeyError):
            add("Bloqueada","No se pudo construir la ocurrencia oficial."); continue
        if (set(new)-TASK_FIELDS or new["estado"]!="Pendiente" or
            new["fecha_limite"]!=row["fecha_limite"] or explicit(new) is None or
            explicit(new)[:2]!=(route,target) or metadata(new).get("estado")!="verificado" or
            metadata(new).get("fuente")!=row["fuente"] or
            new["serie_id"]!=series or _positive_int(new["ocurrencia"])!=row["ocurrencia"]):
            add("Bloqueada","La ocurrencia no coincide con la resolución oficial."); continue
        add("Lista",due=row["fecha_limite"],source=row["fuente"],new=new,
            revision=_revision(clients_exact[0],profile,old,new,calendar))
    return result


def _read(conn):
    task_cols=", ".join(f'"{col}"' for col in sorted(TASK_FIELDS))
    return {key:[dict(r) for r in conn.execute(text(sql)).mappings()] for key,sql in (
        ("clients",'SELECT "cliente","estado" FROM "clientes"'),
        ("profiles",'SELECT "id","cliente","cuit","condicion_iva","iibb_regimen","iibb_jurisdiccion" FROM "fiscal_clientes"'),
        ("tasks",'SELECT '+task_cols+' FROM "tareas"'))}


def read_preview(engine, *, role):
    if role!="admin_general" or engine.dialect.name!="postgresql":
        raise PermissionError("Vista previa reservada a administración general.")
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = 15000"))
        snapshot=_read(conn)
    return propose(snapshot,role=role,allowed={c["cliente"] for c in snapshot["clients"]})


def apply_one(engine, *, role, actor, approved, card, revision, active_admin):
    """Single selected server-generated candidate; no bulk or background writer.
    Lock all participating tables in EXCLUSIVE mode (including against
    SELECT FOR UPDATE) to serialize against legacy completion and onboarding writers. A lock conflict aborts the transaction, never retries
    the write silently. A pre-existing exact target is a no-op.
    """
    def authorized():
        return (role=="admin_general" and approved is True and bool(actor)
                and os.getenv(FLAG)=="1" and active_admin(actor))
    if not authorized() or engine.dialect.name!="postgresql":
        raise PermissionError("Creación no habilitada o no autorizada.")
    if not isinstance(card,str) or not card or not isinstance(revision,str) or len(revision)!=64:
        raise ValueError("Repetí la vista previa.")
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = 5000"))
        conn.execute(text("SET LOCAL statement_timeout = 15000"))
        conn.execute(text('LOCK TABLE "clientes", "fiscal_clientes", "tareas" IN EXCLUSIVE MODE'))
        if not authorized():
            raise PermissionError("Autorización ya no vigente.")
        snapshot=_read(conn)
        current=[p for p in propose(snapshot,role=role,allowed={c["cliente"] for c in snapshot["clients"]}) if p.card==card]
        if len(current)!=1:
            raise ValueError("Cambió el inventario, repetí la vista previa.")
        p=current[0]
        if p.status=="Existente":
            # A duplicate concurrent request does not modify any row.
            return False
        if p.status!="Lista" or p.revision!=revision or not p.new:
            raise ValueError("Cambió la propuesta, repetí la vista previa.")
        if not authorized():
            raise PermissionError("Autorización ya no vigente.")
        import uuid
        new=dict(p.new,id=f"TAR-{uuid.uuid4().hex}",actualizado_por=actor)
        cols=list(new)
        conn.execute(text('INSERT INTO "tareas" ('+", ".join(f'"{c}"' for c in cols)+
                          ") VALUES ("+", ".join(":"+c for c in cols)+")"),new)
        return True
