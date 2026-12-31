"""Calendar month and week boundaries; weeks never include days outside the selected month."""
from datetime import date, timedelta

from am_hub_editorial import month_bounds, week_start

MONTHS = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
          "Septiembre", "Octubre", "Noviembre", "Diciembre")
LEGACY_SHARED = {"aprobado", "programado", "publicado", "correcciones"}

CANCELLED_STATES = frozenset(("cancelado", "cancelada", "anulado", "anulada"))


def is_cancelled(state):
    return str(state).strip().casefold() in CANCELLED_STATES


def calendar_status_visible(state, *, staff=False, selected=(), cancelled=False):
    """Cancelled work is archived, never part of the ordinary agenda.

    Staff may explicitly consult archived pieces using the cancellation filter.
    Clients never see archived cards, regardless of a stale/injected filter.
    """
    if cancelled or is_cancelled(state):
        return bool(staff and any(is_cancelled(value) for value in selected))
    return True



def month_label(month):
    return f"{MONTHS[month.month-1]} {month.year}"


def as_day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def month_options(today, dates=()):
    current = today.year * 12 + today.month - 1
    months = {date(i // 12, i % 12 + 1, 1) for i in range(current-12, current+13)}
    months.update(day.replace(day=1) for day in dates if day)
    return sorted(months, reverse=True)


def calendar_month_options(today, dates=()):
    """Current month first; upcoming months chronologically; archive newest first."""
    current = today.replace(day=1)
    available = month_options(today, dates)
    return [current, *sorted(month for month in available if month > current),
            *sorted((month for month in available if month < current), reverse=True)]


def weeks_in_month(month):
    lo, hi = month_bounds(month.strftime("%Y-%m"))
    week = week_start(lo)
    weeks = []
    while week <= hi:
        weeks.append((max(week, lo), min(week + timedelta(days=6), hi)))
        week += timedelta(days=7)
    return weeks


def legacy_calendar_rows(records, pieces, *, staff):
    copied = {str(p["legacy_id"]) for p in pieces if p.get("legacy_id")}
    return [r for r in records if str(r.get("id")) not in copied and (
        staff or str(r.get("estado", "")).strip().casefold() in LEGACY_SHARED)]


def tracking_matches(row, mode):
    if mode in ("En revisión", "Cambios solicitados", "Autorizado"):
        return row["state"] == mode
    if mode == "Abiertas":
        return row["state"] != "Finalizada"
    if mode == "Esperan insumo":
        return (row["state"] != "Finalizada" and row["owner"] == "Cliente"
                and bool(row["request_text"]) and not row["received"])
    return True


def tracking_filter(rows, mode, lo, hi):
    return [r for r in rows if tracking_matches(r, mode)
            and (not r["due"] or lo <= as_day(r["due"]) <= hi)]
