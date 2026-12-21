"""Opt-in calendar pilot: individual review and quick batch input."""
import os
import unicodedata
from datetime import date, datetime, time, timedelta

from am_hub_editorial import CHANNELS, FORMATS, Conflict, now, planned_piece
from sqlalchemy.exc import IntegrityError

NETWORKS = {
    "Instagram": ("#78265a", "#fce7f3"), "LinkedIn": ("#155e75", "#ecfeff"),
    "Facebook": ("#1e40af", "#dbeafe"), "TikTok": ("#312e81", "#e0e7ff"),
    "YouTube": ("#991b1b", "#fee2e2"), "Web": ("#166534", "#dcfce7"),
    "Mailing": ("#92400e", "#fef3c7"), "Otro": ("#334155", "#f1f5f9"),
}
DAYS = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")


def enabled(client):
    def normalize(name):
        return unicodedata.normalize("NFC", str(name).strip()).casefold()
    configured = os.environ.get("AM_HUB_EDITORIAL_WEEKLY_CLIENTS", "")
    return bool(client) and normalize(client) in {normalize(name) for name in configured.split("|") if name.strip()}


def calendar_pilot(repo):
    """Private service preference; the public service snapshot does not contain it."""
    with repo.engine.connect() as conn:
        rev, doc = repo._read(conn, "service_card", "weekly_calendar")
    return rev, bool(doc.get("enabled")) if doc else enabled(repo.client)


def can_manage_calendar(repo):
    check = getattr(repo, "calendar_admin_check", None)
    return bool(repo.access.role == "staff" and callable(check) and check())


def configure_calendar(repo, expected, active):
    if not can_manage_calendar(repo):
        raise PermissionError("Solo administración general puede cambiar este ajuste de Marketing digital.")
    if type(active) is not bool:
        raise ValueError("Elegí activar o desactivar la vista.")
    try:
        with repo.engine.begin() as conn:
            revision, doc = repo._read(conn, "service_card", "weekly_calendar")
            if revision != expected:
                raise Conflict("Otro administrador cambió el ajuste. Volvé a abrir la ficha.")
            history = (doc or {}).get("history", [])[-49:]
            history.append(dict(at=now().isoformat(timespec="minutes"), actor=repo.access.name, enabled=active))
            repo._save(conn, "service_card", "weekly_calendar", revision, dict(enabled=active, history=history))
    except IntegrityError as exc:
        raise Conflict("Otro administrador cambió el ajuste. Volvé a abrir la ficha.") from exc


def approved_link(piece):
    if not piece.get("approved") or piece["state"] not in ("Aprobado", "Aprobada con cambios", "Programado", "Publicado"):
        return ""
    return piece.get("url") or ""


def day_groups(pieces, first, last):
    index = {}
    for piece in pieces:
        index.setdefault(piece["scheduled"][:10], []).append(piece)
    return [(day, sorted(index.get(day.isoformat(), ()), key=lambda p: (p["scheduled"], p["id"])))
            for day in (first + timedelta(days=i) for i in range((last - first).days + 1))]


def batch_input(raw):
    """Pipe-delimited rows only; spreadsheet users can paste tabs instead."""
    aliases = {"ig": "Instagram", "li": "LinkedIn", "fb": "Facebook"}
    formats = {"historia": "Story", "post": "Feed", "posteo": "Feed"}
    rows = [line for line in raw.splitlines() if line.strip()]
    if not rows or len(rows) > 30:
        raise ValueError("Cargá entre 1 y 30 piezas por lote.")
    values, errors = [], []
    for i, line in enumerate(rows, 1):
        fields = [v.strip() for v in line.split("\t" if "\t" in line else "|")]
        try:
            if not 4 <= len(fields) <= 8:
                raise ValueError("Usá Fecha | Red | Formato | Título | Enlace (opcional) | Hora (opcional) | Copy (opcional) | Archivo (opcional).")
            fields += [""] * (8 - len(fields))
            day, channel, fmt, title, url, hour, copy, source = fields
            if day[:1].isdigit() and "/" in day:
                day = datetime.strptime(day, "%d/%m/%Y").date()
            else:
                day = date.fromisoformat(day)
            if not 2000 <= day.year <= 2100:
                raise ValueError("Revisá el año de publicación.")
            channel = aliases.get(channel.casefold(), next((v for v in CHANNELS if v.casefold() == channel.casefold()), ""))
            fmt = formats.get(fmt.casefold(), next((v for v in FORMATS if v.casefold() == fmt.casefold()), ""))
            hour = time.fromisoformat(hour) if hour else time(10)
            if hour.tzinfo:
                raise ValueError("Cargá la hora local como HH:MM.")
            if source and ("/" in source or "\\" in source or len(source) > 240):
                raise ValueError("Usá solo el nombre de archivo, sin ruta.")
            values.append(dict(planned_piece(title, datetime.combine(day, hour), channel, fmt, copy, url), file=source))
        except ValueError as exc:
            errors.append(f"Fila {i}: {exc}")
    if errors:
        raise ValueError("\n".join(errors))
    return values
