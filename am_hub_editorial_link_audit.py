"""Administrative read-only inspection of an explicitly selected pair of links."""
from sqlalchemy import text

from am_hub_editorial_task_link import PREFIX, can_manage_link, linked_task_id, piece_from_reference

FIELDS = "id, cliente, tarea, responsable_am, estado, fecha_limite, id_externo"


def _allowed(repo, role, username):
    return bool(role == "admin_general" and username and repo and
                repo.access.name == username and can_manage_link(repo))


def _select_ids(values, *, maximum):
    if not isinstance(values, (tuple, list)) or not 1 <= len(values) <= maximum:
        raise ValueError("Seleccioná uno o dos registros exactos.")
    if any(not isinstance(v, str) or not v.strip() or len(v) > 256 for v in values) or len(set(values)) != len(values):
        raise ValueError("La selección no es única.")
    return tuple(values)


def describe(client, task_ids, piece_ids, tasks, docs):
    """Private admin projection. No copy, assets, briefing, history or credentials."""
    tasks = [r for r in tasks if r.get("cliente") == client]
    pieces, task_rows = [], []
    for ident in piece_ids:
        rev, doc = docs.get(ident, (0, None))
        if not doc or not rev:
            pieces.append({"Pieza ID": ident, "Estado vínculo": "Pieza no disponible"})
            continue
        current = doc["versions"][-1]
        explicit = doc.get("linked_creative_task_id")
        flag = doc.get("linked_creative_task") is True
        backlink = explicit or (linked_task_id(client, ident) if flag else None)
        references = [r for r in tasks if r.get("id_externo") == PREFIX + ident]
        reverse = [r for r in tasks if backlink and r.get("id") == backlink]
        reciprocal = (len(references) == len(reverse) == 1 and
                      references[0]["id"] == backlink and flag)
        if len(references) > 1 or len(reverse) > 1:
            status = "Duplicado"
        elif reciprocal:
            status = "Recíproco ocupado"
        elif backlink or references or flag:
            status = "Ocupado o inconsistente"
        else:
            status = "Sin vínculo"
        pieces.append({"Pieza ID":ident,"Título":current["title"],"Canal":current["channel"],
                       "Formato":current["format"],"Fecha":current["scheduled"][:10],
                       "Versión":current["number"],"Estado pieza":current["state"],"Revisión":rev,
                       "Estado vínculo":status,"Referencia desde pieza":backlink or "",
                       "Cantidad de tareas que apuntan":len(references),
                       "Tareas que apuntan": " | ".join(str(r["id"]) for r in references),
                       "Título de tarea recíproca":reverse[0]["tarea"] if reciprocal else ""})
    by_piece={r["Pieza ID"]:r for r in pieces}
    for ident in task_ids:
        matches=[r for r in tasks if r.get("id")==ident]
        if len(matches)!=1:
            task_rows.append({"Tarea ID":ident,"Estado vínculo":"Tarea ausente o duplicada"}); continue
        task=matches[0]
        target=piece_from_reference(task.get("id_externo"))
        piece=by_piece.get(target)
        state=("Sin referencia editorial" if not target else
               "Fuera del par seleccionado" if not piece else
               "Recíproco" if piece.get("Estado vínculo")=="Recíproco ocupado" and
               piece.get("Referencia desde pieza")==ident else "Inconsistente")
        task_rows.append({"Tarea ID":ident,"Título":task["tarea"],"Estado tarea":task["estado"],
                          "Vencimiento":task["fecha_limite"],"Pieza vinculada ID":target,
                          "Título de pieza":piece.get("Título","") if piece else "",
                          "Estado vínculo":state})
    return task_rows,pieces


def audit(repo, task_ids, piece_ids, *, role, username):
    """Exact task/piece backlinks and competing references in one read-only snapshot."""
    if not _allowed(repo, role, username) or repo.engine.dialect.name != "postgresql":
        raise PermissionError("Diagnóstico reservado a administración general.")
    task_ids=_select_ids(task_ids,maximum=2)
    piece_ids=_select_ids(piece_ids,maximum=2)
    if any(piece_from_reference(PREFIX+ident)!=ident for ident in piece_ids):
        raise ValueError("Identidad editorial inválida.")
    with repo.engine.connect() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = 15000"))
        docs={ident:repo._read(conn,"piece",ident) for ident in piece_ids}
        # Include any exact reciprocal backlink, plus even closed/other tasks
        # pointing to the selected pieces. Never read another tenant's records.
        selected=set(task_ids)
        for ident,(_,doc) in docs.items():
            if doc:
                backlink=doc.get("linked_creative_task_id")
                if backlink:
                    selected.add(backlink)
                elif doc.get("linked_creative_task") is True:
                    selected.add(linked_task_id(repo.client,ident))
        from sqlalchemy import bindparam
        query=text("SELECT "+FIELDS+" FROM tareas WHERE cliente=:client AND "
                   "(id IN :ids OR id_externo IN :refs)").bindparams(
                       bindparam("ids",expanding=True),bindparam("refs",expanding=True))
        rows=[dict(r) for r in conn.execute(query,{"client":repo.client,"ids":sorted(selected),
                                                  "refs":[PREFIX+i for i in piece_ids]}).mappings()]
        if not _allowed(repo,role,username):
            raise PermissionError("Cambió el acceso.")
        return describe(repo.client,task_ids,piece_ids,rows,docs)
