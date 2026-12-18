"""Client weekly requests, stored in the existing tenant-scoped tracking model."""
from datetime import date, timedelta
from hashlib import sha256
import json
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from am_hub_editorial import TZ, now
from am_hub_editorial_tracking_resources import list_tracking

CATEGORIES = ("Novedad tributaria", "Novedad interna", "Novedad institucional", "Otra")


def first_week(clock=None):
    day = (clock or now()).astimezone(TZ).date()
    return day - timedelta(days=day.weekday()) + timedelta(days=14)


def week_label(value):
    start = date.fromisoformat(value) if isinstance(value, str) else value
    return f"{start:%d/%m/%Y} – {start + timedelta(days=6):%d/%m/%Y} (ART)"


def check_actor(repo):
    from am_hub_tracking_feedback import authorize
    authorize(repo)


def submit_weekly(repo, week, category, detail, submission_id):
    check_actor(repo)
    start = date.fromisoformat(week)
    detail = detail.strip()
    minimum = first_week()
    if start.weekday() or start < minimum or start > minimum + timedelta(weeks=51):
        raise ValueError("Elegí una semana disponible, con una semana completa de anticipación.")
    if category not in CATEGORIES or not detail or len(detail) > 2000:
        raise ValueError("Elegí una categoría y escribí tu solicitud (hasta 2.000 caracteres).")
    token = str(UUID(submission_id))
    ident = "trk-week-" + sha256(json.dumps([repo.client, repo.access.name, token]).encode()).hexdigest()
    proposal = dict(detail=detail, ideal=week, week=week, category=category, author=repo.access.name)
    snapshot = dict(title=category + " · " + week_label(week), state="Pendiente", progress=None,
                    step="", responsible="", owner="Ninguna", due="", request_text="",
                    updated=now().isoformat(), content_request=proposal)
    def same(doc):
        if not doc or (doc.get("shared") or {}).get("content_request") != proposal:
            raise ValueError("La solicitud ya fue usada con otro contenido. Prepará una nueva.")
    try:
        with repo.engine.begin() as conn:
            check_actor(repo)
            _, old = repo._read(conn, "tracking", ident)
            if old:
                same(old)
                return ident
            repo._save(conn, "tracking", ident, 0, dict(draft=snapshot, shared=snapshot,
                       draft_resources=[], shared_resources=[],
                       history=[repo._event(1, "Solicitud editorial recibida")]))
    except IntegrityError:
        # Concurrent duplicate submits can only recover the exact same persisted command.
        with repo.engine.connect() as conn:
            check_actor(repo)
            _, old = repo._read(conn, "tracking", ident)
            same(old)
    return ident


def own_requests(repo):
    check_actor(repo)
    return sorted((r for r in list_tracking(repo) if r.get("content_request", {}).get("author") == repo.access.name
                   and r["content_request"].get("week")),
                  key=lambda r: (r["content_request"]["week"], r["updated"]), reverse=True)


def review_cards(rows):
    # Input must be list_tracking from the authorized client repository (shared projection).
    return [r for r in rows if r.get("state") == "En revisión"]
