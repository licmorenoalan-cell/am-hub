"""Private, explicitly opted-in editorial review configuration per existing account."""
import json

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from am_hub_editorial import DOCS, Conflict, now
from am_hub_editorial_weekly import can_manage_calendar

KIND = "service_card"
CONFIG_ID = "internal_editorial_policy"


def account_policy(repo, conn=None, *, for_update=False):
    if repo.access.role != "staff":
        return 0, {}
    if conn is None:
        with repo.engine.connect() as connection:
            return account_policy(repo, connection, for_update=for_update)
    if for_update:
        row = conn.execute(select(DOCS.c.revision, DOCS.c.body).where(
            repo._where(KIND, CONFIG_ID)
        ).with_for_update()).first()
        return (row.revision, json.loads(row.body)) if row else (0, {})
    rev, data = repo._read(conn, KIND, CONFIG_ID)
    return rev, data or {}


def set_account_policy(repo, expected, *, enabled, reviewer="", editor="", confirmed=False):
    if not can_manage_calendar(repo) or getattr(repo, "internal_review_policy", None):
        raise PermissionError("Solo Administración general puede configurar esta cuenta; el piloto original no se modifica.")
    if type(enabled) is not bool or confirmed is not True:
        raise ValueError("Confirmá el ajuste antes de guardar.")
    reviewer, editor = str(reviewer or "").strip(), str(editor or "").strip()
    check = getattr(repo, "editorial_account_eligible", None)
    def authorized():
        return can_manage_calendar(repo) and (not enabled or (
            bool(reviewer and editor and reviewer.casefold() != editor.casefold())
            and callable(check) and check("review", reviewer) and check("edit", editor)
        ))
    if not authorized():
        raise PermissionError("Elegí una persona aprobadora y un editor activo y asignado a esta cuenta.")
    try:
        with repo.engine.begin() as conn:
            rev, old = account_policy(repo, conn, for_update=True)
            if expected != rev:
                raise Conflict("Cambió la configuración. Volvé a abrir la ficha.")
            if not authorized():
                raise PermissionError("La asignación o tu acceso cambió.")
            data = dict(enabled=enabled, reviewer=reviewer if enabled else "", editor=editor if enabled else "")
            if all(old.get(key) == value for key, value in data.items()):
                return
            entry = dict(data, actor=repo.access.name, at=now().isoformat(timespec="minutes"))
            data["history"] = [*old.get("history", [])[-49:], entry]
            repo._save(conn, KIND, CONFIG_ID, rev, data)
    except IntegrityError as exc:
        raise Conflict("Cambió la configuración. Volvé a abrir la ficha.") from exc
