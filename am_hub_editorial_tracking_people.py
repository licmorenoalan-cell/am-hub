"""Customer-visible milestones and responses; no dependency on internal Tasks."""
from datetime import date
from uuid import uuid4

from sqlalchemy import insert, select

from am_hub_editorial import ASSETS, Conflict, _scope, now, valid_url

STATES = ("Pendiente", "En curso", "En revisión", "Finalizada", "Pausada")
MAX_INSUMO = 12 * 1024 * 1024
ATTACHMENTS = {
    "image/png": (".png", b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": (".jpg", b"\xff\xd8\xff"),
    "application/pdf": (".pdf", b"%PDF-"),
}


def tracking_people(client, active_users, assignments):
    """Use the existing username key; return only name and relationship."""
    enabled = {"sí", "si", "true", "1", "activo"}
    assigned = {str(row.get("username", "")).strip().casefold() for row in assignments
                if str(row.get("cliente", "")).strip().casefold() == client.strip().casefold()
                and str(row.get("activo", "")).strip().casefold() in enabled}
    people = {}
    for username, profile in active_users.items():
        role = profile.get("role")
        name = " ".join(profile.get("name", "").split())
        if not name or "@" in name:
            continue
        if role == "cliente" and profile.get("cliente") == client:
            people[username] = (name, "Cliente")
        elif role in ("admin", "admin_general", "equipo") and (
            username.casefold() in assigned or
            (role in ("admin", "admin_general") and name.casefold() == "alan moreno")
        ):
            people[username] = (name, "Equipo AM")
    return people


def available_people(repo):
    provider = getattr(repo, "tracking_people", None)
    return provider() if provider else {}


def list_tracking(repo):
    rows = []
    for ident, rev, doc in repo._list("tracking"):
        staff = repo.access.role == "staff"
        snapshot = doc.get("draft" if staff else "shared")
        if not snapshot:
            continue
        answers = doc.get("answers", [])
        request = doc.get("shared_request", 0)
        same_request = snapshot["request_text"] == (doc.get("shared") or {}).get("request_text")
        rows.append(dict(snapshot, id=ident, revision=rev, answers=answers, request=request,
                         received=same_request and any(a["request"] == request for a in answers),
                         shared_current=doc.get("shared") == doc.get("draft")))
    return sorted(rows, key=lambda p: (p["state"] == "Finalizada", p["due"] or "9999", p["title"]))


def tracking_groups(rows, window):
    """Group already-authorized snapshots by due date; never infer a deadline."""
    groups = {"Con vencimiento" if window is None else "Vencimientos de la semana": [],
              "Pendientes sin vencimiento": [], "Finalizadas sin vencimiento": []}
    for row in rows:
        if row["due"]:
            if window is None or window[0] <= date.fromisoformat(row["due"]) <= window[1]:
                next(iter(groups.values())).append(row)
        else:
            groups["Finalizadas sin vencimiento" if row["state"] == "Finalizada"
                   else "Pendientes sin vencimiento"].append(row)
    return [(label, group) for label, group in groups.items() if group]


def save_tracking(repo, title, state, progress, next_step, responsible, due, request, ident=None, expected=0):
    repo._staff()
    title, next_step, request = (s.strip() for s in (title, next_step, request))
    if not title or len(title) > 160 or len(next_step) > 500 or len(request) > 1000:
        raise ValueError("Revisá título, próximo paso e insumo solicitado.")
    if state not in STATES:
        raise ValueError("Revisá el estado del seguimiento.")
    if responsible and responsible not in available_people(repo):
        raise ValueError("Elegí un responsable activo de este cliente.")
    if progress is not None and (type(progress) is not int or not 0 <= progress <= 100):
        raise ValueError("Indicá avance entre 0 y 100 o dejalo sin informar.")
    if due:
        due = date.fromisoformat(due).isoformat()
    if request and state == "Finalizada":
        raise ValueError("Quitá el pedido de insumo antes de finalizar el seguimiento.")
    ident = ident or "trk-" + uuid4().hex
    with repo.engine.begin() as conn:
        rev, doc = repo._read(conn, "tracking", ident)
        if rev != expected or (expected and not doc):
            raise Conflict("El seguimiento cambió. Volvé a abrirlo.")
        doc = doc or {}
        doc["draft"] = dict(doc.get("draft", {}), title=title, state=state, progress=progress, step=next_step,
                            responsible=responsible or "", owner="Cliente" if request else "Ninguna",
                            due=due or "", request_text=request, updated=now().isoformat())
        repo._save(conn, "tracking", ident, rev, doc)
    return ident


def share_tracking(repo, ident, expected, reopen=False):
    repo._staff()
    with repo.engine.begin() as conn:
        rev, doc = repo._read(conn, "tracking", ident)
        if not doc or rev != expected:
            raise Conflict("El seguimiento cambió. Volvé a abrirlo.")
        old, draft = doc.get("shared") or {}, doc["draft"]
        if reopen and not draft["request_text"]:
            raise ValueError("Guardá un pedido de insumo antes de volver a solicitarlo.")
        if draft["request_text"] and (reopen or old.get("request_text") != draft["request_text"]):
            doc["shared_request"] = doc.get("shared_request", 0) + 1
        doc["shared"] = dict(draft)
        repo._save(conn, "tracking", ident, rev, doc)


def checked_input(filename, data):
    if not data or len(data) > MAX_INSUMO:
        raise ValueError("Adjuntá un archivo de hasta 12 MB.")
    for mime, (ext, signature) in ATTACHMENTS.items():
        if data.startswith(signature):
            return "insumo"+ext, mime, data
    raise ValueError("El archivo debe ser PDF, PNG o JPG válido.")


def respond_tracking(repo, ident, expected, *, note="", url="", media=None):
    if repo.access.role != "cliente":
        raise PermissionError("Solo el cliente puede responder este pedido.")
    note, url = note.strip(), valid_url(url)
    if len(note) > 2000 or not (note or url or media):
        raise ValueError("Adjuntá un insumo, link u observación (hasta 2.000 caracteres).")
    if media:
        media = checked_input(*media)
    with repo.engine.begin() as conn:
        rev, doc = repo._read(conn, "tracking", ident)
        shared = (doc or {}).get("shared") or {}
        if rev != expected or shared.get("owner") != "Cliente" or not shared.get("request_text"):
            raise Conflict("Este pedido no está disponible. Volvé a abrirlo.")
        replies = doc.setdefault("answers", [])
        request = doc["shared_request"]
        if any(r["request"] == request for r in replies):
            raise ValueError("Ya se recibió una respuesta a este pedido.")
        replies.append(dict(note=note, url=url, document=bool(media), request=request,
                            at=now().isoformat(), actor=repo.access.name, asked=shared["request_text"]))
        repo._save(conn, "tracking", ident, rev, doc)
        if media:
            name, mime, payload = media
            conn.execute(insert(ASSETS).values(client=repo.client, piece=ident, version=request,
                                              name=name, mime=mime, payload=payload))


def tracking_asset(repo, ident, request):
    with repo.engine.connect() as conn:
        _, doc = repo._read(conn, "tracking", ident)
        if not doc or (repo.access.role == "cliente" and not doc.get("shared")) or not any(
                r["request"] == request and r["document"] for r in doc.get("answers", [])):
            return None
        return conn.execute(select(ASSETS.c.name, ASSETS.c.mime, ASSETS.c.payload).where(
            _scope(ASSETS, repo.client, piece=ident, version=request))).first()
