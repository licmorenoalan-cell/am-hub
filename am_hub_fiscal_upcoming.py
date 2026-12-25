"""Read-only planning of the next monthly obligation, not a task writer.

The caller must supply an authorized, complete snapshot of the selected account.
No access to SQL, mail, fiscal portals, task creation or closure.
"""
from am_hub_fiscal_card_schedule import ROUTE, CLOSED, plan
from am_hub_tax_calendar import encode_metadata, is_fiscal, load_calendar, metadata, resolve
from am_hub_fiscal_onboarding import validate_cuit
import re
import unicodedata
from datetime import date, datetime

FIELDS = ("impuesto", "obligacion", "jurisdiccion")
PERIOD = r"[0-9]{4}-(0[1-9]|1[0-2])"
MONTHLY = {route for route in ROUTE if route[1] in {"MENSUAL", "CM03"}}
OPEN = {"a priorizar", "pendiente", "en curso", "en revisión", "pausada"}


def normalized_name(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


def state_of(row):
    return normalized_name(row.get("estado"))


def _month_index(period):
    year, month = map(int, period.split("-"))
    return year * 12 + month



def _positive_int(value):
    if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]*(?:\.0+)?", str(value)):
        return None
    return int(str(value).split(".")[0])


def _route(meta):
    return tuple(meta.get(field) for field in FIELDS)


# Display allowlists for the diagnostic only. Never echo unstructured metadata,
# descriptions, names, CUIT, raw external IDs or unexpected status/category text.
_DIAGNOSTIC_TAXES = {route[0] for route in ROUTE} | {"ANTICIPOS", "BIENES PERSONALES"}
_DIAGNOSTIC_CATEGORIES = {
    "iva": "IVA", "ingresos brutos": "Ingresos Brutos", "iibb": "Ingresos Brutos",
    "autónomos": "Autónomos", "autonomos": "Autónomos", "monotributo": "Monotributo",
    "anticipos": "Anticipos", "ganancias": "Ganancias",
    "bienes personales": "Bienes Personales", "impuestos": "Impuestos",
    "tasas municipales": "Tasas municipales", "casas particulares": "Casas Particulares",
}


def _field_status(value):
    if value is None or value == "":
        return "Falta"
    return "Presente" if isinstance(value, str) and bool(value.strip()) else "Inválido"


def _diagnostic_id(value, *, _fixture=False):
    if not isinstance(value, str):
        return False
    if _fixture and re.fullmatch(r"DEMO-[A-Z0-9-]{1,60}", value):
        return True
    # Exact generated ID shapes, not arbitrary prefixed text or number strings.
    if re.fullmatch(r"TAR-(?:[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}|ONB-[0-9a-f]{24})", value):
        return True
    if re.fullmatch(r"TAR-20[0-9]{18}", value):
        stamp = value[4:]
        try:
            return datetime.strptime(stamp, "%Y%m%d%H%M%S%f").strftime("%Y%m%d%H%M%S%f") == stamp
        except ValueError:
            return False
    return False


def _diagnostic_due(value):
    # Stored task date, not an official-calendar match. No arbitrary strings.
    if type(value) is date:
        value = value.isoformat()
    if not isinstance(value, str) or not re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", value):
        return ""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return ""


def _diagnostic_occurrence(value):
    # Conservative display bound (100 years of monthly occurrences). Never echo
    # a large numeric identifier or change the proyector's existing validation.
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    if not re.fullmatch(r"[1-9][0-9]{0,3}(?:\.0{1,4})?", str(value)):
        return None
    n = _positive_int(value)
    return n if n is not None and n <= 1200 else None


def diagnose_upcoming_inventory(account_name, cards, *, inventory_complete=False, _fixture=False):
    """List only own fiscal rows requiring identity review, never modify or infer.

    The caller must have verified the exact account/profile scope. Normalized
    aliases and duplicate IDs may block but never become rows of this account.
    """
    if inventory_complete is not True or not isinstance(account_name, str) or not account_name.strip():
        raise ValueError("Se requiere una cuenta exacta y su inventario completo.")
    own = [r for r in cards if r.get("cliente") == account_name]
    aliases = [r for r in cards if r.get("cliente") != account_name
               and normalized_name(r.get("cliente")) == normalized_name(account_name)]
    output = []
    for row in own:
        if not is_fiscal(row):
            continue
        m = metadata(row)
        identity = [_field_status(m.get(key)) for key in FIELDS]
        period = _field_status(m.get("periodo"))
        if period == "Presente" and not re.fullmatch(
                r"[0-9]{4}(?:-(?:0[1-9]|1[0-2]|H[12]))?", m["periodo"]):
            period = "Inválido"
        route = _route(m)
        # A monthly route requires a month, even when a syntactically valid
        # annual/semestral period may be meaningful for other obligations.
        if (period == "Presente" and all(isinstance(v, str) for v in route)
                and route in MONTHLY and not re.fullmatch(PERIOD, m["periodo"])):
            period = "Inválido"
        series = _field_status(row.get("serie_id"))
        raw_occurrence = row.get("ocurrencia")
        occurrence_value = _diagnostic_occurrence(raw_occurrence)
        occurrence_shape = (isinstance(raw_occurrence, (str, int, float)) and not isinstance(raw_occurrence, bool)
                            and re.fullmatch(r"[1-9][0-9]*(?:\.0+)?", str(raw_occurrence)))
        occurrence = ("Presente" if occurrence_value is not None else "No mostrada" if occurrence_shape
                      else "Falta" if raw_occurrence in (None, "") else "Inválido")
        ident = row.get("id")
        recognized_id = _diagnostic_id(ident, _fixture=_fixture)
        duplicate_id = bool(ident) and sum(r.get("id") == ident for r in cards) > 1
        safe_id = recognized_id and not duplicate_id
        status = state_of(row)
        fiscal_reasons = []
        reference_reasons = []
        global_block = False
        # Preserve exact proyector semantics: missing route triple or a fiscal
        # alias blocks all selected routes. Unknown reference shape alone does not.
        if not all(isinstance(v, str) and v for v in _route(m)):
            global_block = True
            fiscal_reasons.append("Identidad fiscal incompleta; bloquea deduplicación del inventario.")
        elif identity != ["Presente"] * 3:
            fiscal_reasons.append("Campos de identidad no válidos; revisar.")
        elif _route(m) not in ROUTE:
            fiscal_reasons.append("Ruta no admitida por el proyector; revisar sin asumir régimen.")
        if period != "Presente":
            fiscal_reasons.append("Período estructurado no verificable; no inferir desde texto o fecha.")
        if series != "Presente" or occurrence in {"Falta", "Inválido"}:
            fiscal_reasons.append("Serie u ocurrencia no verificables; revisar vinculación.")
        if occurrence == "No mostrada":
            fiscal_reasons.append("Ocurrencia fuera del rango visual seguro; revisar sin presumir invalidez fiscal.")
        if status not in OPEN | CLOSED:
            fiscal_reasons.append("Estado administrativo no reconocido.")
        if duplicate_id:
            reference_reasons.append("ID de tarjeta no verificable de forma única: duplicado en inventario.")
        if not ident:
            reference_reasons.append("Referencia ausente; no es una tarjeta elegible como origen o sucesor identificable.")
        elif not recognized_id:
            reference_reasons.append("Formato de ID no reconocido; no se muestra ni se presume inválido o duplicado.")
        if any(is_fiscal(r) for r in aliases):
            global_block = True
            fiscal_reasons.append("Identidad de cuenta ambigua en el inventario; revisar sin fusionar.")
        elif any(series == "Presente" and r.get("serie_id") == row.get("serie_id") for r in aliases):
            fiscal_reasons.append("Identidad de cuenta ambigua en la serie; revisar sin fusionar.")
        if not fiscal_reasons and not reference_reasons:
            continue
        if global_block:
            impact = "Bloqueo global de la cuenta"
        elif fiscal_reasons:
            impact = "Revisión de ruta o serie; no bloqueo global por esta fila"
        elif not ident:
            impact = "Referencia ausente; no elegible como origen o sucesor"
        elif duplicate_id:
            impact = "Referencia duplicada; revisar origen o sucesor"
        else:
            impact = "Solo referencia; no bloquea por formato de ID"
        tax = m.get("impuesto")
        output.append(dict(tarjeta=ident if safe_id else "ID no verificable",
                    referencia_formato="Reconocido" if recognized_id else "No reconocido",
                    referencia_unicidad="Duplicado global" if duplicate_id else "Único en inventario" if ident else "Sin referencia",
                    alcance=impact,
                    impuesto=tax if isinstance(tax, str) and tax in _DIAGNOSTIC_TAXES else "Sin identificar",
                    categoria=_DIAGNOSTIC_CATEGORIES.get(normalized_name(row.get("categoria")),
                                                          "Fiscal sin categoría normalizada"),
                    estado=status.capitalize() if status in OPEN | CLOSED else "Desconocido",
                    fecha_registrada_no_oficial=_diagnostic_due(row.get("fecha_limite")),
                    ocurrencia_registrada=occurrence_value,
                    campo_impuesto=identity[0], campo_obligacion=identity[1],
                    campo_jurisdiccion=identity[2], campo_periodo=period,
                    campo_serie=series, campo_ocurrencia=occurrence,
                    integridad_fiscal="Revisar" if fiscal_reasons else "Sin faltantes observados",
                    motivo_fiscal=" ".join(fiscal_reasons),
                    motivo_referencia=" ".join(reference_reasons),
                    motivo=" ".join(fiscal_reasons + reference_reasons)))
    return output


def project_upcoming(client_id, profile_id, card_ids, clients, profiles, cards, *,
                     inventory_complete=False, calendar=None, _fixture=False):
    """Project one monthly successor per selected open anchor, without mutating anything.

    An existing successor (even closed) is never proposed again. Unknown identity,
    competing series or mismatched occurrence are review blockers. A missing or
    ambiguous official date is shown as pending, not estimated. No fiscal result
    is inferred from administrative states.
    """
    if inventory_complete is not True:
        raise ValueError("Se requiere inventario completo de tarjetas de la cuenta, incluso finalizadas.")
    catalog = load_calendar() if calendar is None else calendar
    # Reuse the strengthened existing account/profile/card identity validation.
    anchors, blocked = plan(client_id, profile_id, card_ids, clients, profiles, cards,
                            calendar=catalog, _fixture=_fixture)
    account = next(row for row in clients if row.get("id") == client_id)
    profile = next(row for row in profiles if row.get("id") == profile_id)
    digit = int(validate_cuit(profile.get("cuit"))[-1])
    own = [(row, metadata(row)) for row in cards if row.get("cliente") == account["cliente"]]
    owner = normalized_name(account["cliente"])
    account_alias = (sum(normalized_name(r.get("cliente")) == owner for r in clients) != 1
                     or sum(normalized_name(r.get("cliente")) == owner for r in profiles) != 1)
    task_aliases = [r for r in cards if normalized_name(r.get("cliente")) == owner
                    and r.get("cliente") != account["cliente"]]
    rows = []
    selected = {row["card"] for row in anchors}
    for item in anchors:
        ident = item["card"]
        anchor, meta = next((row, meta) for row, meta in own if row.get("id") == ident)
        route = _route(meta)
        series = anchor["serie_id"]
        occurrence = _positive_int(anchor.get("ocurrencia"))
        if state_of(anchor) not in OPEN:
            blocked[ident] = "Estado administrativo de origen no admitido; no se proyecta otra tarjeta."
            continue
        if (route not in MONTHLY or anchor.get("frecuencia") != "Mensual"
                or _positive_int(anchor.get("intervalo")) != 1 or occurrence is None):
            blocked[ident] = "Cadencia mensual u ocurrencia no verificadas; no se proyecta otra tarjeta."
            continue
        # Reuse the official resolver, never assume a date from the current due date.
        nxt = resolve({"id_externo": encode_metadata(dict(meta, terminacion=digit)),
                       "frecuencia": "Mensual", "intervalo": 1},
                      calendar=catalog, next_period=True)
        target = nxt["contexto"].get("periodo")
        if not isinstance(target, str) or not re.fullmatch(PERIOD, target) or target <= meta["periodo"]:
            blocked[ident] = "No se pudo determinar el próximo período."
            continue
        data = dict(tarjeta_origen=ident, serie_id=series, ocurrencia=occurrence + 1,
                    impuesto=route[0], obligacion=route[1], jurisdiccion=route[2],
                    periodo_origen=meta["periodo"], periodo=target,
                    estado_administrativo_origen=anchor["estado"],
                    presentacion="No inferida", pago="No inferido", aviso="No inferido",
                    fecha_limite=nxt["fecha"], fuente=nxt["contexto"].get("fuente", ""),
                    motivo_fecha=nxt["motivo"], tarjeta_existente=None,
                    estado="proyectada" if nxt["fecha"] else "fecha_oficial_pendiente",
                    crear=False, cerrar=False)
        route_rows = [(r, m) for r, m in own if _route(m) == route]
        related = [(r, m) for r, m in own if r.get("serie_id") == series]
        matches = [(r, m) for r, m in route_rows if m.get("periodo") == target]
        slots = [(r, m) for r, m in related if _positive_int(r.get("ocurrencia")) == occurrence + 1]
        def hold(reason):
            data.update(estado="revision_requerida", motivo=reason)
        # Check the entire account, including closed and legacy cards.
        if account_alias or any(is_fiscal(r) or r.get("serie_id") == series for r in task_aliases):
            hold("Identidad de cuenta ambigua en el inventario; revisar sin fusionar.")
        elif any(is_fiscal(r) and not all(isinstance(v, str) and v for v in _route(m))
               for r, m in own):
            hold("Hay tarjetas fiscales sin identidad estructurada; revisar inventario antes de deduplicar.")
        elif any(m.get("modo_fecha") or
                 (m.get("terminacion") is not None and str(m["terminacion"]) != str(digit)) or
                 not isinstance(m.get("periodo"), str) or not re.fullmatch(PERIOD, m["periodo"])
                 for r, m in route_rows):
            hold("Obligación con período o identidad sin verificar.")
        elif any(_route(m) != route or m.get("modo_fecha") or
                 _positive_int(r.get("ocurrencia")) is None or
                 (m.get("terminacion") is not None and str(m["terminacion"]) != str(digit)) or
                 not isinstance(m.get("periodo"), str) or not re.fullmatch(PERIOD, m["periodo"])
                 for r, m in related):
            hold("Serie con identidad o período contradictorios.")
        elif any(state_of(r) not in OPEN | CLOSED for r, m in route_rows):
            hold("Estado administrativo desconocido en la obligación.")
        elif (len({m["periodo"] for r, m in related}) != len(related) or
              len({_positive_int(r["ocurrencia"]) for r, m in related}) != len(related) or
              any(_month_index(m["periodo"]) - _positive_int(r["ocurrencia"]) !=
                  _month_index(meta["periodo"]) - occurrence for r, m in related)):
            hold("Períodos u ocurrencias de la serie repetidos o incoherentes.")
        elif sum(m.get("periodo") == meta["periodo"] for r, m in route_rows) != 1:
            hold("Más de una tarjeta para el período de origen.")
        elif any(r.get("serie_id") != series and r.get("id") in selected
                 for r, m in route_rows):
            hold("Más de una serie de origen seleccionada para la misma obligación.")
        elif len(matches) > 1 or len(slots) > 1:
            hold("Obligación o siguiente ocurrencia duplicada.")
        elif matches or slots:
            if (len(matches) == len(slots) == 1 and matches[0][0] is slots[0][0]
                    and matches[0][0].get("id") and matches[0][0]["id"] != ident
                    and sum(r.get("id") == matches[0][0]["id"] for r in cards) == 1):
                data.update(estado="existente", tarjeta_existente=matches[0][0]["id"])
            else:
                hold("El período existente y la serie/ocurrencia no coinciden.")
        elif any(m.get("periodo", "") > meta["periodo"] for r, m in related):
            hold("Existe un período posterior de la serie; revisar el hueco antes de continuar.")
        elif any(r.get("serie_id") != series and state_of(r) not in CLOSED
                 for r, m in route_rows):
            hold("Otra serie abierta para la misma obligación.")
        elif any(r.get("id") != ident and (m.get("periodo") == meta["periodo"] or
                 _positive_int(r.get("ocurrencia")) == occurrence) for r, m in related):
            hold("El período u ocurrencia de origen no es único.")
        rows.append(data)
    return rows, blocked
