"""Private editorial intake; no network requests or automatic publication."""
import json
import unicodedata
from datetime import date, datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from am_hub_editorial import CHANNELS, FORMATS, TZ, Conflict, now, planned_piece, valid_url, week_start

ORIGINS = ("IA", "Pedido del cliente", "Manual")
PROFILE_FIELDS = ("sector", "audience", "pillars")
OFFICIAL = ("gob.ar", "gov.ar")


def _text(value, limit):
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise ValueError(f"Completá el texto (máximo {limit} caracteres).")
    return value.strip()


def idea_context(repo, month):
    repo._staff()
    with repo.engine.connect() as conn:
        rev, profile = repo._read(conn, "idea_profile", "profile")
        _, plan = repo._read(conn, "strategy", month)
    plan = (plan or {}).get("draft", {})
    context = dict(profile or {})
    for field in ("audience", "pillars"):
        context[field] = context.get(field) or plan.get(field, "")
    return rev, context


def save_idea_context(repo, expected, data):
    repo._staff()
    clean = {k: _text(data.get(k, ""), 120 if k == "sector" else 500) for k in PROFILE_FIELDS}
    networks = list(dict.fromkeys(data.get("networks", [])))
    if any(net not in CHANNELS for net in networks):
        raise ValueError("Revisá las redes prioritarias.")
    clean.update(networks=networks, official=bool(data.get("official")))
    with repo.engine.begin() as conn:
        rev, _ = repo._read(conn, "idea_profile", "profile")
        if rev != expected:
            raise Conflict("El contexto cambió. Volvé a abrirlo.")
        repo._save(conn, "idea_profile", "profile", rev, clean)


def _week(value):
    day = date.fromisoformat(value)
    if week_start(day) != day:
        raise ValueError("Elegí una semana del calendario.")
    return day


def idea_rows(repo, week):
    repo._staff()
    _week(week)
    with repo.engine.connect() as conn:
        rev, doc = repo._read(conn, "idea_week", week)
    return rev, (doc or {}).get("rows", [])


def _clean(row, origin, today, official):
    if not isinstance(row, dict) or origin not in ORIGINS:
        raise ValueError("Revisá los datos de cada propuesta.")
    fields = {key: _text(row.get(key, ""), limit) for key, limit in (
        ("title", 160), ("angle", 300), ("copy", 2000), ("source", 2048),
        ("source_date", 10), ("jurisdiction", 120), ("channel", 30), ("format", 30))}
    fields["source"] = valid_url(fields["source"])
    if not all(fields[k] for k in ("title", "angle", "copy")) or (
            fields["channel"] not in CHANNELS or fields["format"] not in FORMATS):
        raise ValueError("Completá título, ángulo, bajada, red y formato válidos.")
    if fields["source_date"]:
        try:
            filed = date.fromisoformat(fields["source_date"])
        except ValueError:
            raise ValueError("Usá fecha de fuente AAAA-MM-DD.") from None
        if filed > today:
            raise ValueError("La fecha de la fuente no puede ser futura.")
        fields["source_date"] = filed.isoformat()
    if bool(fields["source"]) != bool(fields["source_date"]) or (origin == "IA" and not fields["source"]):
        raise ValueError("Si hay fuente, indicá su fecha. Las propuestas IA siempre requieren ambas.")
    if official and (fields["source"] or origin == "IA"):
        host = urlsplit(fields["source"]).hostname or ""
        if not any(host == allowed or host.endswith("." + allowed) for allowed in OFFICIAL):
            raise ValueError("Para este rubro usá una fuente oficial argentina.")
        if not fields["jurisdiction"]:
            raise ValueError("Indicá la jurisdicción de la fuente oficial.")
    fields["origin"] = origin
    return fields


def parse_idea_batch(raw):
    if len(raw) > 18000:
        raise ValueError("El lote es demasiado grande.")
    try:
        batch = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("El lote debe ser una lista JSON válida.") from None
    if not isinstance(batch, list) or not 1 <= len(batch) <= 3 or any(not isinstance(r, dict) for r in batch):
        raise ValueError("Importá entre 1 y 3 propuestas por lote.")
    return batch


def _topic(title):
    plain = unicodedata.normalize("NFKD", title.casefold())
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch))
    return " ".join("".join(ch if ch.isalnum() else " " for ch in plain).split())


def official_required(repo, profile):
    client_words = set(_topic(repo.client).split())
    return bool({"estudio", "mendez"} <= client_words or (profile or {}).get("official"))


def change_ideas(repo, week, expected, action, *, additions=(), origin="Manual", ident="", changes=None,
                 scheduled=None, reviewed=False, official=False):
    repo._staff()
    monday = _week(week)
    try:
        with repo.engine.begin() as conn:
            rev, doc = repo._read(conn, "idea_week", week)
            if rev != expected:
                raise Conflict("Las propuestas cambiaron. Volvé a abrirlas.")
            _, profile = repo._read(conn, "idea_profile", "profile")
            official = official or official_required(repo, profile)
            doc = doc or {"rows": []}
            rows = doc["rows"]
            row = next((r for r in rows if r["id"] == ident and r["state"] == "Pendiente"), None)
            piece_id = None
            if action == "add":
                if not additions or len(rows) + len(additions) > 40:
                    raise ValueError("Se admiten hasta 40 propuestas por semana.")
                if origin == "IA" and sum(r["origin"] == "IA" for r in rows) + len(additions) > 3:
                    raise ValueError("La semana admite hasta 3 propuestas de IA, incluidas las ya procesadas.")
                for data in additions:
                    new = _clean(data, origin, now().date(), official)
                    rows.append(dict(new, id=uuid4().hex, state="Pendiente"))
            elif not row:
                raise Conflict("La propuesta ya no está pendiente.")
            elif action == "edit":
                row.update(_clean(changes, row["origin"], now().date(), official))
            elif action == "discard":
                row["state"] = "Descartada"
            elif action == "convert":
                if not isinstance(scheduled, datetime):
                    raise ValueError("Elegí fecha y hora para el borrador.")
                if scheduled.tzinfo is None:
                    scheduled = scheduled.replace(tzinfo=TZ)
                scheduled = scheduled.astimezone(TZ)
                if not monday <= scheduled.date() <= monday + timedelta(days=6):
                    raise ValueError("La pieza debe quedar en la semana seleccionada.")
                clean = _clean(dict(row, **(changes or {})), row["origin"], now().date(), official)
                if (official or row["origin"] == "IA") and not reviewed:
                    raise ValueError("Confirmá la revisión de la fuente y del contenido; para fiscal o societario es profesional.")
                fields = planned_piece(clean["title"], scheduled, clean["channel"], clean["format"], clean["copy"])
                piece_id = sha256(f"idea:{week}:{ident}".encode()).hexdigest()[:32]
                reference = {field: clean[field] for field in ("origin", "source", "source_date", "jurisdiction", "angle")}
                repo._save(conn, "piece", piece_id, 0, dict(
                    versions=[dict(fields, number=1, state="Borrador", asset=None, shared=False, approved=False)],
                    history=[repo._event(1, "Nueva versión")], idea_reference=reference))
                row.update(clean, state="En calendario", piece_id=piece_id)
            else:
                raise ValueError("Acción no disponible.")
            topics = [_topic(r["title"]) for r in rows]
            if not all(topics) or len(topics) != len(set(topics)):
                raise ValueError("Ya hay una propuesta de ese tema en esta semana.")
            repo._save(conn, "idea_week", week, rev, doc)
            return piece_id
    except IntegrityError as exc:
        raise Conflict("Otra sesión ya guardó estos cambios. Volvé a abrir la semana.") from exc


def idea_reference(repo, piece_id):
    repo._staff()
    with repo.engine.connect() as conn:
        _, doc = repo._read(conn, "piece", piece_id)
    return (doc or {}).get("idea_reference")
