"""Private working copy and explicit client snapshot for the editorial service plan."""

from datetime import date, datetime, timedelta

from sqlalchemy.exc import IntegrityError

from am_hub_editorial import CHANNELS, FORMATS, TZ, Conflict, month_bounds, valid_url, week_start

PERIODS = ("Semanal", "Mensual")
MODES = ("Fija", "Condicional", "Hasta", "Sin meta")
RESOURCE_TYPES = ("Drive", "Guía de marca", "Canva", "Otro recurso")
PUBLIC_FIELDS = ("description", "included", "excluded", "notes", "resources", "goals", "plan")
FIELDS = ("description", "included", "excluded", "notes", "internal")


def service_card(repo):
    with repo.engine.connect() as conn:
        rev, record = repo._read(conn, "service_card", "service")
    record = record or {"draft": {}, "shared": None}
    return (rev, record) if repo.access.role == "staff" else (None, record["shared"])


def _date(value):
    return date.fromisoformat(value).isoformat() if value else ""


def _text(value, limit):
    value = str(value or "").strip()
    if len(value) > limit:
        raise ValueError(f"Un campo supera el máximo de {limit} caracteres.")
    return value


def clean_card(card):
    clean = {k: _text(card.get(k), 220 if k == "description" else 1800) for k in FIELDS}
    if _text(card.get("plan"), 100):
        clean["plan"] = _text(card.get("plan"), 100)
    if not clean["description"]:
        raise ValueError("Ingresá una descripción breve del servicio.")
    resources, goals = card.get("resources", []), card.get("goals", [])
    if len(resources) > 12 or len(goals) > 32:
        raise ValueError("La ficha admite hasta 12 recursos y 32 metas o referencias.")
    clean["resources"] = []
    for resource in resources:
        kind, label, url = resource["kind"], _text(resource.get("label"), 100), valid_url(resource["url"])
        if kind not in RESOURCE_TYPES or not label or not url:
            raise ValueError("Completá tipo, nombre y enlace HTTPS de cada recurso.")
        clean["resources"].append(dict(kind=kind, label=label, url=url))
    clean["goals"] = []
    for goal in goals:
        channel, window, mode = goal["channel"], goal["window"], goal["mode"]
        formats = list(dict.fromkeys(goal["formats"]))
        start, end = _date(goal["start"]), _date(goal.get("end"))
        note, title = _text(goal.get("note"), 240), _text(goal.get("label"), 100)
        target = goal.get("target")
        if (channel not in CHANNELS or window not in PERIODS or mode not in MODES or
                any(f not in FORMATS for f in formats) or not start or (end and end < start) or not title):
            raise ValueError("Revisá canal, formato, rótulo, frecuencia y vigencia de la meta.")
        if not formats and mode != "Sin meta":
            raise ValueError("Elegí los formatos que efectivamente integran la meta.")
        if channel == "Facebook" and mode != "Sin meta" and not note:
            raise ValueError("Si Facebook tiene cuota propia, documentá el alcance que la justifica.")
        if mode == "Condicional" and not note:
            raise ValueError("Indicá de qué depende la meta condicional.")
        if mode != "Sin meta" and (type(target) is not int or not 1 <= target <= 999):
            raise ValueError("La cantidad tiene que estar entre 1 y 999.")
        for other in clean["goals"]:
            if (mode != "Sin meta" and other["mode"] != "Sin meta" and channel == other["channel"]
                    and window == other["window"] and set(formats).intersection(other["formats"])
                    and (not end or other["start"] <= end) and (not other["end"] or start <= other["end"])):
                raise ValueError("Hay metas superpuestas para el mismo canal, formato y frecuencia.")
        clean["goals"].append(dict(label=title, channel=channel, window=window, mode=mode,
                                   formats=formats, start=start, end=end, note=note,
                                   target=None if mode == "Sin meta" else target))
    return clean


def mutate_service(repo, expected, action, card=None):
    repo._staff()
    try:
        with repo.engine.begin() as conn:
            rev, record = repo._read(conn, "service_card", "service")
            if rev != expected:
                raise Conflict("La ficha cambió. Volvé a abrirla antes de guardar.")
            record = record or {"draft": {}, "shared": None}
            if action == "save":
                record["draft"] = clean_card(card)
            elif action == "share" and record["draft"]:
                record["shared"] = {field: record["draft"][field] for field in PUBLIC_FIELDS
                                    if field in record["draft"]}
            elif action == "hide" and record["shared"]:
                record["shared"] = None
            else:
                raise ValueError("Guardá la ficha antes de compartirla.")
            repo._save(conn, "service_card", "service", rev, record)
    except IntegrityError as exc:
        raise Conflict("Otra sesión acaba de guardar la ficha. Volvé a abrirla.") from exc


def _local_day(value):
    if not value:
        return None
    stamp = datetime.fromisoformat(value)
    return stamp.astimezone(TZ).date() if stamp.tzinfo else stamp.date()


def service_progress(pieces, goals, first, last, windows=PERIODS):
    """Group by calendar windows; planned approvals and real publications use distinct dates."""
    current = {}
    for piece in pieces:
        ident = piece["id"]
        if ident not in current or piece["number"] > current[ident]["number"]:
            current[ident] = piece
    rows = []
    for goal in goals:
        window = goal["window"]
        if window not in windows:
            continue
        weekly = window == "Semanal"
        cursor = week_start(first) if weekly else first.replace(day=1)
        valid_from = date.fromisoformat(goal["start"])
        valid_until = date.fromisoformat(goal["end"]) if goal.get("end") else date.max
        relevant = [
            p for p in current.values()
            if p["channel"] == goal["channel"] and (not goal["formats"] or p["format"] in goal["formats"])
            and p["state"] not in ("Cancelado", "Revisión cerrada")
            and not (p["channel"] == "Facebook" and p.get("adaptation") and goal["mode"] != "Sin meta")
        ]
        while cursor <= last:
            end = cursor + timedelta(days=6) if weekly else month_bounds(cursor.strftime("%Y-%m"))[1]
            lo, hi = max(first, cursor, valid_from), min(last, end, valid_until)
            if lo <= hi:
                def inside(value):
                    day = _local_day(value)
                    return day is not None and lo <= day <= hi
                approved = [p for p in relevant if p.get("approved") and p["state"] in
                            ("Aprobado", "Aprobada con cambios", "Programado", "Publicado") and inside(p["scheduled"])]
                rows.append(dict(
                    label=goal["label"], channel=goal["channel"], window=window, mode=goal["mode"],
                    note=goal["note"], target=goal["target"], start=lo.isoformat(), end=hi.isoformat(),
                    partial=lo != cursor or hi != end, approved=len(approved),
                    scheduled=sum(p["state"] == "Programado" for p in approved),
                    published=sum(p["state"] == "Publicado" and inside(p.get("published_at")) for p in relevant),
                ))
            cursor = end + timedelta(days=1)
    return rows


def progress_labels(row):
    target = row["target"]
    def stage(label, value):
        if target is not None and not row["partial"] and row["mode"] in ("Fija", "Condicional"):
            return f"{label} {value} de {target} ({value * 100 / target:.0f}%)"
        return f"{label} {value}"
    return (stage("Aprobadas", row["approved"]), stage("Publicadas", row["published"]),
            f'Programadas {row["scheduled"]}')
