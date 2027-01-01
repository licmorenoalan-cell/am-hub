"""Explicit, atomic metadata-only interchange of two finalized Web task links.

No content/version/state/approval/asset/briefing changes or semantic title
matching. Disabled by default. Requires the current general-admin reviewer.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import os

from sqlalchemy import bindparam, text
from am_hub_editorial import now
from am_hub_editorial_link_audit import _allowed, _select_ids
from am_hub_editorial_task_link import PREFIX, _web_task, piece_from_reference, linked_task_id
from am_hub_editorial_internal_review import policy_for

FLAG = "AM_HUB_EDITORIAL_LINK_SWAP"
EVENT = "Vínculo interno corregido"


@dataclass(frozen=True)
class Preview:
    revision: str
    rows: tuple


def enabled():
    return os.getenv(FLAG) == "1"


def _authorize(repo, role, username):
    if not _allowed(repo, role, username):
        raise PermissionError("Corrección reservada a la administración aprobadora.")
    editor = policy_for(repo).editor
    can_assign = getattr(repo, "can_assign_creative_editor", None)
    if not editor or not callable(can_assign) or not can_assign(editor):
        raise PermissionError("La asignación editorial cambió.")
    return editor


def _ids(task_ids, piece_ids):
    tasks = _select_ids(task_ids, maximum=2)
    pieces = _select_ids(piece_ids, maximum=2)
    if len(tasks) != 2 or len(pieces) != 2 or any(piece_from_reference(PREFIX+p) != p for p in pieces):
        raise ValueError("Seleccioná exactamente dos tareas y dos piezas distintas.")
    return tuple(sorted(tasks)), tuple(sorted(pieces))


def _read(conn, repo, task_ids, piece_ids):
    query = text("""SELECT * FROM tareas WHERE cliente=:client
                  AND (id IN :ids OR id_externo IN :refs)""").bindparams(
                      bindparam("ids", expanding=True), bindparam("refs", expanding=True))
    rows = [dict(r) for r in conn.execute(query, {"client":repo.client, "ids":task_ids,
                                                 "refs":[PREFIX+p for p in piece_ids]}).mappings()]
    docs = {ident:repo._read(conn, "piece", ident) for ident in piece_ids}
    # Explicit competing backlinks elsewhere in this tenant are a HOLD, even
    # when orphaned and not reflected in the tareas reference list.
    other_backlinks = text("""SELECT id, CAST(body AS jsonb)->>'linked_creative_task_id' AS backlink,
        CAST(body AS jsonb)->>'linked_creative_task' AS linked
        FROM amhub_editorial_documents WHERE client=:client AND kind='piece' AND id NOT IN :pieces""").bindparams(
        bindparam("pieces",expanding=True))
    extras = conn.execute(other_backlinks, {"client":repo.client,"pieces":piece_ids}).mappings()
    competing = any((r["backlink"] or (linked_task_id(repo.client,r["id"]) if r["linked"]=="true" else None))
                    in task_ids for r in extras)
    return rows,docs,competing


def _validate(repo, *, editor, task_ids, piece_ids, rows, docs, competing):
    if competing:
        raise ValueError("Otra pieza tiene una referencia a una de estas tareas.")
    own = {}
    current = {}
    refs = {}
    for ident in task_ids:
        matches=[r for r in rows if r.get("id")==ident and r.get("cliente")==repo.client]
        if len(matches)!=1:
            raise ValueError("Tarea no única.")
        row=matches[0]
        web = _web_task(row) or " ".join(str(row.get("categoria") or "").split()).casefold()=="novedad web"
        target=piece_from_reference(row.get("id_externo"))
        if (row.get("estado")!="Finalizada" or row.get("responsable_am")!=editor or not web
                or target not in piece_ids or target in refs):
            raise ValueError("Se requieren dos tareas web finalizadas, asignadas y con destinos distintos.")
        own[ident]=row
        refs[target]=ident
    if set(refs)!=set(piece_ids):
        raise ValueError("El par no tiene dos destinos exactos.")
    for ident in piece_ids:
        rev,doc=docs.get(ident,(0,None))
        if not doc or not rev:
            raise ValueError("Pieza no disponible.")
        matches=[r for r in rows if r.get("cliente")==repo.client and r.get("id_externo")==PREFIX+ident]
        if (len(matches)!=1 or matches[0]["id"]!=refs[ident]
                or doc.get("linked_creative_task") is not True
                or doc.get("linked_creative_task_id")!=refs[ident]):
            raise ValueError("Vínculo no recíproco, legado o duplicado.")
        v=doc["versions"][-1]
        if ((v["channel"],v["format"],v["state"])!=("Web","Novedad","Enviado")
                or v.get("shared") is not True or v.get("approved") is not False):
            raise ValueError("Las dos piezas deben ser Web/Novedad enviadas y pendientes de autorización.")
        current[ident]=v
    # The digest includes both selected task rows, exact current doc revisions
    # and full private docs. No raw content is sent to the browser as a token.
    digest=sha256(json.dumps(["AMHUB_EDITORIAL_LINK_SWAP_V1",repo.client,repo.access.name,
                              editor,[(i,own[i]) for i in task_ids],
                              [(p,docs[p]) for p in piece_ids]],
                             sort_keys=True,ensure_ascii=False,default=str,separators=(",",":")).encode()).hexdigest()
    display=[]
    for ident in task_ids:
        old=piece_from_reference(own[ident]["id_externo"])
        new=next(p for p in piece_ids if p!=old)
        display.append({"Tarea":own[ident]["tarea"],"Tarea ID":ident,
                       "Vínculo actual":current[old]["title"],"Pieza actual ID":old,
                       "Vínculo propuesto":current[new]["title"],"Pieza propuesta ID":new,
                       "Versión destino":current[new]["number"],"Estado destino":current[new]["state"],
                       "Fecha destino":current[new]["scheduled"][:10]})
    return Preview(digest,tuple(display)),own,refs


def prepare(repo, task_ids, piece_ids, *, role, username):
    editor=_authorize(repo,role,username)
    tasks,pieces=_ids(task_ids,piece_ids)
    if repo.engine.dialect.name!="postgresql":
        raise PermissionError("La corrección requiere PostgreSQL.")
    with repo.engine.connect() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = 15000"))
        rows,docs,competing=_read(conn,repo,tasks,pieces)
        preview,_,_=_validate(repo,editor=editor,task_ids=tasks,piece_ids=pieces,rows=rows,docs=docs,competing=competing)
        if _authorize(repo,role,username)!=editor:
            raise PermissionError("Cambió la asignación.")
        return preview


def apply(repo, task_ids, piece_ids, *, role, username, expected, confirmed):
    """Only two exact current links, in one transaction. No silent retry."""
    if not enabled() or confirmed is not True:
        raise PermissionError("Corrección no habilitada o no confirmada.")
    editor=_authorize(repo,role,username)
    tasks,pieces=_ids(task_ids,piece_ids)
    if repo.engine.dialect.name!="postgresql" or not isinstance(expected,str) or len(expected)!=64:
        raise PermissionError("Repetí la vista previa.")
    with repo.engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = 5000"))
        conn.execute(text("SET LOCAL statement_timeout = 15000"))
        # Prevent phantom references or competing approval/metadata updates
        # throughout the bounded transaction, while ordinary readers continue.
        conn.execute(text('LOCK TABLE "tareas", "amhub_editorial_documents" IN EXCLUSIVE MODE'))
        if not enabled() or _authorize(repo,role,username)!=editor:
            raise PermissionError("Autorización ya no vigente.")
        rows,docs,competing=_read(conn,repo,tasks,pieces)
        preview,own,refs=_validate(repo,editor=editor,task_ids=tasks,piece_ids=pieces,rows=rows,docs=docs,competing=competing)
        if preview.revision!=expected:
            raise ValueError("El par cambió desde la vista previa.")
        if not enabled() or _authorize(repo,role,username)!=editor:
            raise PermissionError("Autorización ya no vigente.")
        expected_tasks={}
        updated=now().date().isoformat()
        for ident in tasks:
            old=own[ident]["id_externo"]
            dest=next(p for p in pieces if PREFIX+p!=old)
            result=conn.execute(text("""UPDATE tareas SET id_externo=:dest, fecha_actualizacion=:updated,
                actualizado_por=:actor WHERE id=:id AND cliente=:client AND id_externo=:old
                AND estado='Finalizada' AND responsable_am=:editor"""),
                dict(dest=PREFIX+dest,updated=updated,actor=username,
                     id=ident,client=repo.client,old=old,editor=editor))
            expected_tasks[ident]=dict(own[ident],id_externo=PREFIX+dest,fecha_actualizacion=updated,actualizado_por=username)
            if result.rowcount!=1:
                raise ValueError("Cambió la referencia de una tarea.")
        for ident in pieces:
            rev,doc=docs[ident]
            new_task=next(t for t in tasks if t!=refs[ident])
            doc["linked_creative_task_id"]=new_task
            doc["history"].append(repo._event(doc["versions"][-1]["number"],EVENT))
            repo._save(conn,"piece",ident,rev,doc)
        # Confirm both new reciprocal mappings and current states inside the
        # same transaction; rollback even if a trigger changed an association.
        after,after_docs,other=_read(conn,repo,tasks,pieces)
        _,after_tasks,after_refs=_validate(repo,editor=editor,task_ids=tasks,piece_ids=pieces,
                                rows=after,docs=after_docs,competing=other)
        if (any(after_refs[p]==refs[p] for p in pieces) or after_tasks!=expected_tasks or
                any(after_docs[p]!=(docs[p][0]+1,docs[p][1]) for p in pieces)):
            raise ValueError("No se verificó el intercambio completo y estrictamente administrativo.")
        return True
