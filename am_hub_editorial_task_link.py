"""Create one private work ticket for a real editorial draft, in the same transaction."""
import re
from datetime import date
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

from am_hub_editorial import Conflict, now
from am_hub_editorial_internal_review import policy_for, policy_from_snapshot
from am_hub_editorial_account_review import account_policy

PREFIX = "editorial:piece:v1:"
CREATIVE = "Creación de creatividad"


def piece_from_reference(reference):
    ref = str(reference or "")
    value = ref[len(PREFIX):] if ref.startswith(PREFIX) else ""
    return value if re.fullmatch(r"[a-f0-9]{32}", value) else ""


def linked_task_id(client, piece):
    return "TAR-ED-" + uuid5(NAMESPACE_URL, f"amhub:editable:{client}:{piece}").hex


def enrollment_policy(repo, conn=None):
    legacy = policy_for(repo)
    if legacy:
        return legacy, None
    rev, config = account_policy(repo, conn, for_update=conn is not None)
    if not config.get("enabled"):
        return None, None
    snapshot = dict(reviewer=config["reviewer"], editor=config["editor"], revision=rev)
    return policy_from_snapshot(repo, snapshot), snapshot


def can_manage_link(repo):
    policy, _ = enrollment_policy(repo)
    return bool(policy and repo.access.role == "staff" and policy.can_review(repo.access.name))


def create_linked_task(repo, ident, expected, *, briefing, due, priority):
    """The host must supply an editor-assignment verifier bound to this account."""
    if not can_manage_link(repo):
        raise PermissionError("Solo la persona aprobadora del piloto puede asignar creatividad.")
    policy, snapshot = enrollment_policy(repo)
    if not policy:
        raise PermissionError("La revisión interna no está activa en esta cuenta.")
    editor = str(policy.editor or "").strip()
    can_assign = getattr(repo, "can_assign_creative_editor", None)
    if not editor or not callable(can_assign) or not can_assign(editor):
        raise PermissionError("La editora debe estar activa y asignada a esta cuenta.")
    if not re.fullmatch(r"[a-f0-9]{32}", str(ident or "")):
        raise ValueError("Elegí un borrador editorial real de esta cuenta.")
    brief = str(briefing or "").strip()
    if not brief or len(brief) > 4000:
        raise ValueError("Escribí el briefing (hasta 4.000 caracteres).")
    if type(due) is not date or priority not in ("Alta", "Media", "Baja"):
        raise ValueError("Indicá vencimiento y prioridad.")
    task_id = linked_task_id(repo.client, ident)
    reference = PREFIX + ident
    with repo.engine.begin() as conn:
        rev, doc = repo._read(conn, "piece", ident)
        if not doc:
            raise Conflict("El borrador ya no existe en esta cuenta.")
        prior = conn.execute(text(
            'SELECT cliente, id_externo FROM tareas WHERE id = :task_id'
        ), {"task_id": task_id}).first()
        if prior:
            if prior.cliente == repo.client and prior.id_externo == reference:
                raise Conflict("Esta pieza ya tiene una tarea de creatividad. No se creó otra.")
            raise Conflict("El identificador de la tarea no está disponible.")
        if not expected or expected != rev:
            raise Conflict("El borrador cambió. Volvé a abrir la versión vigente.")
        version = doc["versions"][-1]
        if version["state"] != "Borrador" or version.get("shared") or version.get("internal_review") or doc.get("_internal_workflow"):
            raise ValueError("Elegí un borrador no compartido que todavía no ingresó a revisión interna.")
        # Revalidate role and delegation directly before starting the writes.
        latest, active_snapshot = enrollment_policy(repo, conn)
        if (not latest or active_snapshot != snapshot or latest.editor != editor
                or not latest.can_review(repo.access.name) or not can_assign(editor)):
            raise PermissionError("Cambió la asignación o tu acceso a esta cuenta.")
        if snapshot:
            doc["_internal_workflow"] = snapshot
        doc["briefing"] = brief
        doc["history"].append(repo._event(version["number"], "Briefing interno actualizado"))
        repo._save(conn, "piece", ident, rev, doc)
        fields = dict(
            id=task_id, cliente=repo.client, unidad="AM Consultora", proyecto="AM Consultora",
            tarea=f"Creatividad · {version['title']}",
            descripcion="Abrí la pieza vinculada para ver el briefing vigente.",
            responsable_am=editor, prioridad=priority, estado="Pendiente", fecha_limite=due.isoformat(),
            checklist="[]", avance=0, recurrente="No", frecuencia="", intervalo=1, serie_id="",
            ocurrencia=1, comentarios="", origen="AM Hub", id_externo=reference, categoria=CREATIVE,
            fecha_carga=now().date().isoformat(), creado_por=repo.access.name,
            fecha_actualizacion=now().date().isoformat(), actualizado_por=repo.access.name,
        )
        columns = ", ".join(f'"{name}"' for name in fields)
        params = ", ".join(f":{name}" for name in fields)
        conn.execute(text(f'INSERT INTO "tareas" ({columns}) VALUES ({params})'),
                     {key: str(value) for key, value in fields.items()})
    return task_id
