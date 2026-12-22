"""Read-only selection for the operational client's home panel."""
from datetime import date, datetime
from unicodedata import normalize


ACTIVE_TASK_STATES = frozenset({"a priorizar", "pendiente", "en curso", "en revisión"})
PRIORITY_ORDER = {"alta": 0, "media": 1, "baja": 2}
OTHER_UNITS = frozenset({"brc trading", "comunidad", "personal", "universidad"})


def _identity(value):
    return " ".join(normalize("NFKC", str(value or "")).casefold().split())


def owns_team_internal_task(row, username):
    """A clientless task must be explicitly AM and assigned to the account, not an alias."""
    account = _identity(username)
    return bool(account and account != "sin asignar"
                and not str(row.get("cliente") or "").strip()
                and _identity(row.get("unidad")) == "am consultora"
                and _identity(row.get("responsable_am")) == account)


def _due(value):
    value = str(value or "").strip()
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        for pattern in ("%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(value, pattern).date()
            except ValueError:
                pass
    return None


def assigned_team_portal_tasks(rows, *, role, client, visible_clients, username, name, users=()):
    # Use the canonical client value, never a fuzzy/case-folded client match.
    account = _identity(username)
    if role != "equipo" or not client or client not in visible_clients or not account:
        return []
    allowed = set(visible_clients)
    names = {account}
    alias = _identity(name)
    if alias and not any(
        _identity(u.get("username")) != account
        and alias in (_identity(u.get("username")), _identity(u.get("name")))
        for u in users
    ):
        names.add(alias)
    names.difference_update({"", "sin asignar"})
    selected = []
    for row in rows:
        unit = _identity(row.get("unidad"))
        status = _identity(row.get("estado"))
        tenant = str(row.get("cliente") or "").strip()
        owned = owns_team_internal_task(row, username) if not tenant else (
            tenant in allowed
            and _identity(row.get("responsable_am")) in names
            and (unit == "am consultora" or (not unit and _identity(row.get("proyecto")) not in OTHER_UNITS))
        )
        if not owned or status not in ACTIVE_TASK_STATES or not str(row.get("tarea") or "").strip():
            continue
        selected.append(row)
    return sorted(selected, key=lambda row: (
        PRIORITY_ORDER.get(_identity(row.get("prioridad")), 3),
        _due(row.get("fecha_limite")) or date.max,
        _identity(row.get("tarea")),
        str(row.get("id") or ""),
    ))


def team_portal_due_label(value):
    due = _due(value)
    return due.strftime("%d/%m/%Y") if due else "Sin vencimiento definido"
