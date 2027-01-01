"""Documentary ARCA Mis Comprobantes capture review (including provisional months).

Only original native XLSX bytes obtained through the separately authorized
operator's exact query are accepted. No session, credential, portal client,
tax calculation, source completeness beyond the observed query, or writer
is created. In particular an open month can never become closed by replay.
"""
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re

from openpyxl import load_workbook

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_iva_accepted_book_replay import fresh_cols, amount, number, LIMIT, TYPES
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope

FORMAT = "AMHUB-MC-CAPTURE-1"
QUERY_FORMAT = "AMHUB-MC-QUERY-1"
MAX_MANIFEST = 65536
ROLES = ("ventas", "compras")
# Exact type 8 label observed in native source; no fiscal semantics implied.
DOCUMENT_TYPES = {**TYPES, 8: "Nota de Crédito B"}
HOLD = dict(calculation="HOLD", authority_verified=False, session_verified=False,
            source_completeness_verified=False, deduction_eligibility_verified=False,
            presentacion_allowed=False, import_allowed=False, vep_allowed=False,
            draft_allowed=False, payment_allowed=False, external_actions=0)


def _need(ok):
    if not ok:
        raise ValueError("mis_comprobantes_capture_unverified")


def _hash(raw):
    return sha256(raw).hexdigest()


def _day(value):
    _need(type(value) is str)
    parsed = date.fromisoformat(value)
    _need(parsed.isoformat() == value)
    return parsed


def _window(period, observed_on):
    _need(type(period) is str and re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", period))
    start = _day(period + "-01")
    end = start.replace(day=monthrange(start.year, start.month)[1])
    through = min(end, observed_on - timedelta(days=1))
    _need(start <= through)
    return start, through, end


def _query(raw, *, owner, side, period, observed_on, start, through):
    _need(type(raw) is bytes and 0 < len(raw) <= MAX_MANIFEST)
    obj = read_unique_json(raw)
    expected = dict(format=QUERY_FORMAT, owner=owner,
                    represented_owner=owner, source="Mis Comprobantes",
                    view="Comprobantes Emitidos" if side == "ventas" else "Comprobantes Recibidos",
                    version="2.2.7", role=side, period=period,
                    observed_on=observed_on.isoformat(), from_date=start.isoformat(),
                    through_date=through.isoformat(), owner_filter="Emisor" if side == "ventas" else "Receptor",
                    extra_filters=False, availability="hasta_el_dia_de_ayer_inclusive",
                    export_method="native_excel", row_count=None)
    _need(type(obj) is dict and set(obj) == set(expected))
    count = obj["row_count"]
    _need(type(count) is int and 0 <= count <= 20000)
    expected["row_count"] = count
    _need(obj == expected and type(obj["extra_filters"]) is bool)
    return count


def _amount(value, *, required=False, places=2):
    if value is None or value == "":
        _need(not required)
        return
    n = amount(value, places)
    _need(Decimal(0) <= n < Decimal("10000000000000000"))


def _workbook(raw, *, owner, side, start, through, count):
    _need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    cols = fresh_cols(side)
    n = inspect_xlsx_envelope(raw, width=len(cols), max_rows=20002,
        max_bytes=LIMIT, max_unpacked=25 * LIMIT, allow_missing_dimension=True,
        allowed_merge=f"A1:{'AD' if side == 'compras' else 'AB'}1", allow_missing_merge=True,
        allow_mc_empty_trailing_row=(count == 0))
    observed_native_empty_row = count == 0 and n == 3
    _need(n == count + 2 or observed_native_empty_row)
    workbook = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    try:
        _need(workbook.sheetnames == ["Sheet1"] and workbook.active.sheet_state == "visible")
        sheet = workbook.active
        sheet.reset_dimensions()

        def cells(row):
            _need(len(row) == len(cols) and not any(c.data_type in ("f", "e") for c in row))
            return tuple(c.value for c in row)

        rows = map(cells, sheet.iter_rows(min_col=1, max_col=len(cols)))
        title = next(rows)
        label = "Emitidos" if side == "ventas" else "Recibidos"
        _need(title[0] == f"Mis Comprobantes {label} - CUIT {owner}" and all(v is None for v in title[1:]))
        _need(next(rows) == tuple(cols))
        if observed_native_empty_row:
            _need(all(v is None for v in next(rows)))
            _need(next(rows, None) is None)
        seen = set()
        types = {}
        aliases = 0
        anonymous_receiver = 0
        unknown_type = 0
        for values in rows:
            row = dict(zip(cols, values))
            typ = row["Tipo"]
            _need(type(typ) is str and re.fullmatch(r"[1-9][0-9]{0,2} - [^\x00-\x1f\x7f]{1,120}", typ))
            kind, type_label = typ.split(" - ", 1)
            kind = int(kind)
            if kind in DOCUMENT_TYPES:
                _need(DOCUMENT_TYPES[kind] == type_label)
            else:
                # Unknown labels are retained only as an aggregate exception;
                # do not classify or imply their fiscal treatment.
                unknown_type += 1
            day = datetime.strptime(row["Fecha"], "%d/%m/%Y").date()
            _need(day.strftime("%d/%m/%Y") == row["Fecha"] and start <= day <= through)
            pv = number(row["Punto de Venta"], 5)
            serial = number(row["Número Desde"])
            _need(pv > 0 and serial > 0 and serial == number(row["Número Hasta"]))
            party = "Receptor" if side == "ventas" else "Emisor"
            doc_type, doc_number = row[f"Tipo Doc. {party}"], row[f"Nro. Doc. {party}"]
            if side == "ventas" and kind == 6 and type(doc_type) is int and doc_type == 99:
                # Native Factura B emitted with numeric recipient code 99
                # and missing/zero document, no denomination. This is only
                # an anonymous documentary observation, not a CUIT, proof
                # that identification was unnecessary, or fiscal treatment.
                _need((doc_number is None or (type(doc_number) is int and doc_number == 0))
                      and row["Denominación Receptor"] in (None, ""))
                anonymous_receiver += 1
            else:
                _need(doc_type == "CUIT")
                counterparty = validate_cuit(str(doc_number))
                _need(counterparty != owner)
            # Emitted uniqueness belongs to the represented owner's document
            # number, not to an invented anonymous counterparty.
            key = (kind, pv, serial) if side == "ventas" else (counterparty, kind, pv, serial)
            _need(key not in seen)
            seen.add(key)
            cae = row["Cód. Autorización"]
            _need((kind == 81 and cae is None) or (number(cae, 14) > 0 and len(str(cae)) == 14))
            if side == "compras":
                receiver = (row["Tipo Doc. Receptor"], str(row["Nro. Doc. Receptor"]))
                if receiver in (("DNI", owner[2:10]), ("CUIL", owner)):
                    # Native receiver labels can be DNI or the exact owner
                    # digits labeled CUIL. Neither proves CUIT equivalence,
                    # credit eligibility, or fiscal computation; inventory only.
                    aliases += 1
                else:
                    _need(receiver == ("CUIT", owner))
            fx = amount(row["Tipo Cambio"], 6)
            _need((row["Moneda"] == "$" and fx == 1) or (row["Moneda"] == "USD" and fx > 0))
            # Check original numeric cell syntax only. Do not infer taxable
            # base, tax credit, sign, missing amounts, or component matching.
            money_cols = cols[cols.index("Neto Grav. IVA 0%"):]
            for col in money_cols:
                _amount(row[col], required=(col == "Imp. Total"))
            types[str(kind)] = types.get(str(kind), 0) + 1
        _need(len(seen) == count)
        return dict(row_count=count, owner_alias_unverified=aliases,
                    anonymous_receiver_unverified=anonymous_receiver,
                    unknown_document_type=unknown_type, document_type_counts=types)
    finally:
        workbook.close()


def review_capture(folder, manifest_bytes, *, today=None):
    """Read a two-export private docket. Default output is nonidentifying counts.

    Reviewed query JSON documents what the operator saw. It is not a signed
    response from ARCA. A full-month result proves only this query's count
    and exact date range as observed, not completeness of all fiscal inputs.
    """
    out = dict(mode="MC_DOCUMENTARY_CAPTURE_ONLY", disposition="HOLD", **HOLD)
    try:
        today = datetime.now(TZ).date() if today is None else today
        _need(type(today) is date and type(manifest_bytes) is bytes and 0 < len(manifest_bytes) <= MAX_MANIFEST)
        manifest = read_unique_json(manifest_bytes)
        _need(type(manifest) is dict and set(manifest) == {"format", "owner", "period", "observed_on", "captures"}
              and manifest["format"] == FORMAT)
        owner = manifest["owner"]
        _need(validate_cuit(owner) == owner)
        period = manifest["period"]
        observed_on = _day(manifest["observed_on"])
        _need(observed_on <= today)
        start, through, end = _window(period, observed_on)
        captures = manifest["captures"]
        _need(type(captures) is dict and set(captures) == set(ROLES))
        source_refs = []
        data = {}
        for side in ROLES:
            spec = captures[side]
            _need(type(spec) is dict and set(spec) == {"workbook", "query"})
            for role, ext in (("workbook", ".xlsx"), ("query", ".json")):
                pin = spec[role]
                _need(type(pin) is dict and set(pin) == {"name", "sha256"}
                      and type(pin["name"]) is str and pin["name"].lower().endswith(ext)
                      and type(pin["sha256"]) is str and re.fullmatch(r"[0-9a-f]{64}", pin["sha256"]))
                raw = read_private(Path(folder), pin["name"], limit=LIMIT if role=="workbook" else MAX_MANIFEST)
                _need(_hash(raw) == pin["sha256"])
                source_refs.append(pin)
                data[(side, role)] = raw
        _need(len({p["name"].casefold() for p in source_refs}) == 4
              and len({p["sha256"] for p in source_refs}) == 4)
        reviews = {}
        for side in ROLES:
            count = _query(data[(side, "query")], owner=owner, side=side,
                period=period, observed_on=observed_on, start=start, through=through)
            reviews[side] = _workbook(data[(side, "workbook")], owner=owner,
                side=side, start=start, through=through, count=count)
        # Detect changed evidence before returning. A historical provisional
        # capture stays provisional even when replayed after month-end.
        for pin in source_refs:
            _need(_hash(read_private(Path(folder), pin["name"], limit=LIMIT)) == pin["sha256"])
        return dict(out, disposition="observed_query_inventory_matched",
                    coverage="full_month_query_snapshot" if through == end else "provisional_open_month",
                    observed_on=observed_on.isoformat(), requested_period=period,
                    queried_from=start.isoformat(), queried_through=through.isoformat(),
                    owner_scope_documentary_only=True, original_pins_matched=True,
                    query_counts_matched=True, inventories=reviews,
                    refresh_required_before_fiscal_use=True)
    except Exception:
        return out
