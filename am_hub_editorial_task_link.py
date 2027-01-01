"""Create one private work ticket for a real editorial draft, in the same transaction."""
import json
import re
from datetime import date, datetime
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from am_hub_editorial import CHANNELS, FORMATS, DOCS, Conflict, _scope, now, planned_piece
from am_hub_editorial_internal_review import policy_for, can_edit_piece

PREFIX = "editorial:piece:v1:"
CREATIVE = "Creación de creatividad"
LINKED = "Tarea existente vinculada"
INACTIVE = frozenset(("pausada", "pausado", "finalizada", "finalizado", "cancelada", "cancelado",
                      "anulada", "anulado", "archivada", "archivado", "completada", "completado", "hecho", "hecha"))
CREATIVE_CATEGORIES = frozenset((
    CREATIVE.casefold(), "creación de contenido", "producción de contenido",
    "contenido editorial", "producción audiovisual", "novedad web",
))


def piece_from_reference(reference):
    ref = str(reference or "")
    value = ref[len(PREFIX):] if ref.startswith(PREFIX) else ""
    return value if re.fullmatch(r"[a-f0-9]{32}", value) else ""


def linked_task_id(client, piece):
    return "TAR-ED-" + uuid5(NAMESPACE_URL, f"amhub:editable:{client}:{piece}").hex


def can_manage_link(repo):
    policy = policy_for(repo)
    return bool(policy and repo.access.role == "staff" and policy.can_review(repo.access.name))


def _web_task(row):
    title = " ".join(str(row.get("tarea") or "").split()).casefold()
    # Old titles may prefix an abbreviated account label. It is never used
    # for identity; the task and piece must still share the exact tenant.
    return bool(re.match(r"^(?:[^·]+ · )?novedad web(?:$|\s*[:·–—-]\s*|\s+\d+\b)", title))


def eligible_existing_task(row, client, editor, piece=None):
    category = " ".join(str(row.get("categoria") or "").split()).casefold()
    web = _web_task(row) or category == "novedad web"
    editorial = category in CREATIVE_CATEGORIES or (category in {"", "marketing", "bandeja de entrada"} and web)
    return bool(editorial and (not web or piece is None or
                              (piece.get("channel"), piece.get("format")) == ("Web", "Novedad"))
                and row.get("id") and row.get("cliente") == client and row.get("responsable_am") == editor
                and not str(row.get("id_externo") or "").strip()
                and str(row.get("estado") or "").strip().casefold() not in INACTIVE | {""})


def navigation_piece(repo, row, role, username):
    """Resolve only the exact reciprocal task-to-piece link in the current tenant.

    A task title is not a reliable identity, so never search by title or
    substitute a different piece. A web task must still point to Web/Novedad.
    """
    if (not repo or repo.access.role != "staff" or repo.access.name != username
            or role not in ("equipo", "admin", "admin_general")
            or not row.get("id") or row.get("cliente") != repo.client
            or (role == "equipo" and str(row.get("responsable_am", "")).strip() != username)
            or not policy_for(repo) or not can_edit_piece(repo)):
        return None, ""
    ident = piece_from_reference(row.get("id_externo"))
    if not ident:
        return None, ""
    matches = repo.pieces(piece_id=ident)
    if (len(matches) != 1 or matches[0]["id"] != ident or str(row["id"]) !=
            (matches[0].get("linked_creative_task_id") or linked_task_id(repo.client, ident))):
        return None, "El vínculo no coincide con una pieza única de esta cuenta."
    piece = matches[0]
    web = _web_task(row) or " ".join(str(row.get("categoria") or "").split()).casefold() == "novedad web"
    if web and (piece.get("channel"), piece.get("format")) != ("Web", "Novedad"):
        return None, "El vínculo de esta tarea web apunta a otro formato. Revisá la asociación antes de abrirlo."
    return piece, ""


def read_navigation_task(repo, task_id):
    """Read just the linked task, never another tenant or a cached row."""
    with repo.engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT id, cliente, responsable_am, id_externo, estado, categoria, tarea "
            "FROM tareas WHERE id=:id AND cliente=:client LIMIT 2"
        ), dict(id=task_id, client=repo.client)).mappings().all()
    return dict(rows[0]) if len(rows) == 1 else None


def link_existing_task(repo, task_id, ident, expected, *, briefing):
    """Adopt a private task without changing its assignment, scheduling or history."""
    if not can_manage_link(repo):
        raise PermissionError("Solo la persona aprobadora puede vincular la tarea.")
    editor = str(policy_for(repo).editor or "").strip()
    can_assign = getattr(repo, "can_assign_creative_editor", None)
    if not editor or not callable(can_assign) or not can_assign(editor):
        raise PermissionError("La editora debe estar activa y asignada a esta cuenta.")
    brief = str(briefing or "").strip()
    if not brief or len(brief) > 4000 or not re.fullmatch(r"[a-f0-9]{32}", str(ident or "")):
        raise ValueError("Elegí un borrador real y completá su briefing interno.")
    reference = PREFIX + ident
    with repo.engine.begin() as conn:
        rev, doc = repo._read(conn, "piece", ident)
        if not doc or rev != expected:
            raise Conflict("El borrador cambió. Volvé a abrirlo.")
        version = doc["versions"][-1]
        if version["channel"] not in CHANNELS or version["format"] not in FORMATS:
            raise ValueError("El borrador no tiene un canal y formato editorial compatibles.")
        if version["state"] != "Borrador" or version.get("shared") or version.get("internal_review"):
            raise ValueError("Elegí un borrador privado que todavía no entró en revisión.")
        if doc.get("linked_creative_task") or conn.execute(text(
            'SELECT 1 FROM tareas WHERE cliente = :client AND id_externo = :reference LIMIT 1'
        ), dict(client=repo.client, reference=reference)).first():
            raise Conflict("Este borrador ya tiene una tarea vinculada.")
        rows = conn.execute(text(
            'SELECT id, cliente, responsable_am, id_externo, estado, categoria, tarea FROM tareas WHERE id = :id LIMIT 2'
        ), dict(id=task_id)).mappings().all()
        if len(rows) != 1 or not eligible_existing_task(rows[0], repo.client, editor, version):
            raise Conflict("La tarea no está disponible para este vínculo.")
        if not can_manage_link(repo) or not can_assign(editor):
            raise PermissionError("Cambió el acceso o la asignación.")
        row = rows[0]
        result = conn.execute(text(
            'UPDATE tareas SET id_externo = :reference, fecha_actualizacion = :updated, actualizado_por = :actor '
            'WHERE id = :id AND cliente = :client AND responsable_am = :editor AND estado = :state '
            "AND coalesce(id_externo, '') = :old AND coalesce(categoria, '') = :category "
            "AND coalesce(tarea, '') = :title"
        ), dict(reference=reference, id=task_id, client=repo.client, editor=editor, state=row["estado"],
                old=row["id_externo"] or "", category=row["categoria"] or "", title=row["tarea"] or "",
                updated=now().date().isoformat(), actor=repo.access.name))
        if result.rowcount != 1:
            raise Conflict("La tarea cambió. Volvé a abrirla.")
        doc.update(linked_creative_task=True, linked_creative_task_id=task_id,
                   briefing=doc.get("briefing") or brief)
        doc["history"].append(repo._event(version["number"], LINKED))
        repo._save(conn, "piece", ident, rev, doc)
    return task_id


def _link(repo, ident, expected, *, briefing, due, priority, draft=None):
    """The host must supply an editor-assignment verifier bound to this account."""
    if not can_manage_link(repo):
        raise PermissionError("Solo la persona aprobadora del piloto puede asignar creatividad.")
    policy = policy_for(repo)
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
        if not doc and draft is None:
            raise Conflict("El borrador ya no existe en esta cuenta.")
        if doc and doc.get("linked_creative_task_id"):
            raise Conflict("Esta pieza ya tiene una tarea de creatividad. No se creó otra.")
        prior = conn.execute(text(
            'SELECT cliente, id_externo FROM tareas WHERE id = :task_id'
        ), {"task_id": task_id}).first()
        if prior:
            if prior.cliente == repo.client and prior.id_externo == reference:
                if draft is not None and doc:
                    return task_id
                raise Conflict("Esta pieza ya tiene una tarea de creatividad. No se creó otra.")
            raise Conflict("El identificador de la tarea no está disponible.")
        if draft is None:
            if not expected or expected != rev:
                raise Conflict("El borrador cambió. Volvé a abrir la versión vigente.")
            version = doc["versions"][-1]
        else:
            if doc:
                raise Conflict("La pieza ya existe; elegí el borrador existente.")
            drafts = conn.execute(select(DOCS.c.body).where(_scope(DOCS, repo.client, kind="piece"))).scalars()
            coordinate = lambda v: (v["title"].casefold(), v["scheduled"], v["channel"], v["format"])
            for raw in drafts:
                current = json.loads(raw)["versions"][-1]
                if current["state"] != "Cancelado" and coordinate(current) == coordinate(draft):
                    raise Conflict("Hay una pieza con el mismo título, fecha, red y formato. Vinculá el borrador existente.")
            version = dict(draft, number=1, state="Borrador", shared=False, approved=False, asset=None)
            doc = dict(versions=[version], history=[repo._event(1, "Nueva versión")])
        if version["state"] != "Borrador" or version.get("shared") or version.get("internal_review"):
            raise ValueError("Elegí un borrador no compartido que todavía no ingresó a revisión interna.")
        # Revalidate role and delegation directly before starting the writes.
        if not can_manage_link(repo) or not can_assign(editor):
            raise PermissionError("Cambió la asignación o tu acceso a esta cuenta.")
        doc["linked_creative_task"] = True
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



def create_linked_task(repo, ident, expected, *, briefing, due, priority):
    return _link(repo, ident, expected, briefing=briefing, due=due, priority=priority)


def create_draft_and_task(repo, *, title, scheduled, channel, format, briefing, due, priority):
    draft = planned_piece(title, scheduled, channel, format, "")
    if type(due) is not date or due > datetime.fromisoformat(draft["scheduled"]).date():
        raise ValueError("La entrega interna no puede ser posterior a la publicación.")
    signature = repr((repo.client, draft["title"].casefold(), draft["scheduled"], channel, format))
    ident = uuid5(NAMESPACE_URL, "amhub:new-editorial:" + signature).hex
    try:
        return _link(repo, ident, 0, briefing=briefing, due=due, priority=priority, draft=draft)
    except IntegrityError:
        # A concurrent submit can create the same deterministic pair first.
        return _link(repo, ident, 0, briefing=briefing, due=due, priority=priority, draft=draft)


def return_task_for_changes(repo, connection, ident, editor, existing_task=None):
    """Return only the deterministic task belonging to the reviewed piece and account."""
    connection.execute(text(
        'UPDATE tareas SET estado = :state, actualizado_por = :actor, fecha_actualizacion = :updated '
        'WHERE id = :task_id AND cliente = :client AND id_externo = :reference '
        'AND (:adopted = 1 OR categoria = :category) AND responsable_am = :editor AND estado <> :state'
    ), dict(state="Pendiente", actor=repo.access.name, updated=now().date().isoformat(),
            task_id=existing_task or linked_task_id(repo.client, ident), adopted=int(bool(existing_task)),
            client=repo.client, reference=PREFIX + ident,
            category=CREATIVE, editor=editor))
