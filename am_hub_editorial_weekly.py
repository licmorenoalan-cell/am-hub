"""Opt-in calendar pilot: individual review and quick batch input."""
import os
import unicodedata
from datetime import date, datetime, time, timedelta

from am_hub_editorial import CHANNELS, FORMATS, planned_piece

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


def approved_link(piece):
    if not piece.get("approved") or piece["state"] not in ("Aprobado", "Programado", "Publicado"):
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
