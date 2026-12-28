"""Offline historical IVA deduction comparison; no eligibility or filing authority."""
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO, StringIO
import csv
import re

from openpyxl import load_workbook
from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope

ROLES = ("source_ret", "source_perc", "applied_ret", "applied_perc")
HEADER = ("CUIT Agente Ret./Perc.", "Impuesto", "Regimen", "Fecha Ret./Perc.",
          "Numero Certificado", "Descripcion Operacion", "Importe Ret./Perc.",
          "Numero Comprobante", "Fecha Comprobante", "Descripcion Comprobante",
          "Fecha Ingreso", "Codigo de Seguridad")
ZERO = Decimal("0.00")
MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 10000
# Code/label pairings observed by exact historical cross-check. Other layouts hold.
RET_DOC = {"1": "FACTURA", "6": "ORDEN DE PAGO"}
PERC_DOC = {"1": "FACTURA", "3": "NOTA DE CREDITO", "5": "OTRO COMPROBANTE"}


class ReplayHold(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise ReplayHold(reason)


def digits(value, low, high):
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{%d,%d}" % (low, high), value), "identity_shape")
    return value


def day(value, fmt, period=None):
    require(isinstance(value, str), "date_shape")
    parsed = datetime.strptime(value, fmt).date()
    require(parsed.strftime(fmt) == value, "date_shape")
    if period:
        require(parsed.strftime("%Y-%m") == period, "period_mismatch")
    return parsed


def money(value):
    require(type(value) in (int, float, str), "amount_shape")
    representation = str(value)
    require(re.fullmatch(r"-?[0-9]+(?:\.[0-9]{1,2})?", representation), "amount_shape")
    amount = Decimal(representation)
    require(amount.is_finite() and ZERO < abs(amount) <= Decimal("999999999999.99"), "amount_shape")
    return amount.quantize(Decimal(".01"))


def source(raw, kind, period, observed):
    return _read_source(raw, kind, period, observed)[0]


def source_perception_inventory(raw, period, observed):
    """Return validated source-only certificate observations, not applied identities."""
    return _read_source(raw, "perc", period, observed)


def current_source_inventory(raw, kind, period, observed, *, expected_count):
    """Current-only verified physical inventory; zero is a row count, not money.

    The caller separately binds the exact review and original query proof.
    Historical replay functions retain their strict nonempty contract.
    """
    require(kind in ("ret", "perc") and type(expected_count) is int
            and 0 <= expected_count <= MAX_ROWS, "current_source_count")
    keys, observed_perceptions = _read_source(raw, kind, period, observed,
        allow_header_only=expected_count == 0)
    require(len(keys) == expected_count, "current_source_count")
    return keys if kind == "ret" else observed_perceptions


def _read_source(raw, kind, period, observed, *, allow_header_only=False):
    physical = inspect_xlsx_envelope(raw, width=12, max_rows=MAX_ROWS+1,
                                     max_bytes=MAX_BYTES, max_unpacked=25*MAX_BYTES,
                                     complete_rows=True, allow_header_only=allow_header_only)
    if allow_header_only:
        require(physical == 1, "not_header_only_source")
    wb = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    try:
        require(wb.sheetnames == ["Hoja1"], "xlsx_layout")
        sheet = wb.active
        require(sheet.max_column == 12 and sheet.max_row == physical, "xlsx_layout")
        sheet.reset_dimensions()
        rows = sheet.iter_rows()
        require(tuple(c.value for c in next(rows)) == HEADER, "xlsx_header")
        keys, identities, observed_perceptions = [], set(), []
        for row in rows:
            require(len(row) == 12 and not any(c.data_type in ("f", "e") for c in row), "xlsx_cell")
            agent, tax, regime, when, cert, op, val, doc, doc_date, doc_type, entered, security = (c.value for c in row)
            require(tax == "767", "tax_unsupported")
            agent = digits(agent, 11, 11)
            cert = digits(cert, 10, 10) if kind == "ret" else digits(cert, 1, 16)
            doc = digits(doc, 16, 16) if kind == "ret" else digits(doc, 10, 16)
            when = day(when, "%d/%m/%Y", period)
            ddate = day(doc_date, "%d/%m/%Y")
            edate = day(entered, "%d/%m/%Y")
            require(ddate <= observed and edate <= observed and when <= observed, "future_source")
            require(isinstance(security, str) and 0 < len(security) <= 200, "source_security_shape")
            require(type(val) in (int, float), "xlsx_amount_type")
            amount = money(val)
            cert_key = (tax, regime, agent, int(cert))
            require(cert_key not in identities, "duplicate_certificate")
            identities.add(cert_key)
            if kind == "ret":
                require(regime == "214" and op == "RETENCION" and doc_type in ("ORDEN DE PAGO", "FACTURA") and amount > ZERO, "ret_unsupported")
                keys.append((tax, regime, agent, when, doc, cert, doc_type, amount))
            else:
                require(regime in ("493", "602") and op == "PERCEPCION" and doc_type in ("FACTURA", "OTRO COMPROBANTE", "NOTA DE CREDITO"), "perc_unsupported")
                require((amount < ZERO) == (doc_type == "NOTA DE CREDITO"), "perc_sign_conflict")
                keys.append((regime, agent, when, doc, doc_type, amount))
                observed_perceptions.append((tax, regime, agent, cert, when, doc, doc_type, amount))
        require(len(keys) == physical-1, "xlsx_reader_count")
        require(keys or allow_header_only and physical == 1, "empty_source")
        return keys, observed_perceptions
    finally:
        wb.close()


def applied(raw, kind, period, observed):
    require(not raw.startswith(b"\xef\xbb\xbf"), "csv_encoding")
    records = csv.reader(StringIO(raw.decode("utf-8"), newline=""), delimiter=";", strict=True)
    keys = []
    for r in records:
        require(len(keys) < MAX_ROWS, "csv_bound")
        if kind == "ret":
            require(len(r) == 10, "csv_layout")
            tax, regime, code, agent, blank, when, document_code, doc, cert, amount = r
            require(tax == "767" and regime == "214" and code == "0" and blank == "" and document_code in ("1", "6"), "ret_layout")
            key = (tax, regime, digits(agent, 11, 11), day(when, "%Y-%m-%d", period),
                   digits(doc, 16, 16), digits(cert, 10, 10), RET_DOC[document_code], money(amount))
            require(key[-1] > ZERO and key[3] <= observed, "ret_amount_or_date")
        else:
            require(len(r) == 8, "csv_layout")
            regime, code, agent, blank, when, document_code, doc, amount = r
            require(regime in ("493", "602") and code == "0" and blank == "" and document_code in ("1", "3", "5"), "perc_layout")
            key = (regime, digits(agent, 11, 11), day(when, "%Y-%m-%d", period), digits(doc, 10, 16), PERC_DOC[document_code], money(amount))
            require((key[-1] < ZERO) == (document_code == "3") and key[2] <= observed, "perc_amount_or_date")
        keys.append(key)
    require(keys, "empty_applied")
    return keys


def review_historical_deductions(files, pins, *, period, observed_on):
    """Compare four independently scoped historical exports.

    Pins are exact archive byte digests, not proof of source authority, taxpayer
    identity (these layouts omit owner), SCT, customs or prior-use eligibility.
    Never authorizes new deductions, posting, application, or presentation.
    """
    result = {"historical_match": False, "future_deductions_ready": False,
              "holds": ["owner_scope_external", "prior_use_not_proven", "current_source_freshness_not_proven", "customs_not_proven",
                        "perception_certificate_and_tax_not_in_applied"]}
    try:
        require(type(observed_on) is date, "date_shape")
        day(period + "-01", "%Y-%m-%d")
        require(period < observed_on.strftime("%Y-%m"), "historical_period_not_closed")
        require(set(files) == set(pins) == set(ROLES), "file_roles")
        for role in ROLES:
            raw = files[role]
            require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "file_shape")
            require(sha256(raw).hexdigest() == pins[role], "pin_mismatch")
        require(len(set(pins.values())) == len(ROLES), "file_reuse")
        matched = {}
        for kind in ("ret", "perc"):
            s = source(files["source_"+kind], kind, period, observed_on)
            a = applied(files["applied_"+kind], kind, period, observed_on)
            # Historical perception certificate is absent: equal full signed
            # keys >1 are ambiguous even if multiplicity agrees.
            require(max(Counter(k[:-2]+k[-1:] for k in s).values()) == max(Counter(k[:-2]+k[-1:] for k in a).values()) == 1, "ambiguous_full_key")
            if kind == "ret":
                require(len({k[:6] for k in a}) == len(a), "duplicate_applied_identity")
            require(Counter(s) == Counter(a), kind+"_unmatched")
            gross = sum((k[-1] for k in s if k[-1] > ZERO), ZERO)
            restitution = -sum((k[-1] for k in s if k[-1] < ZERO), ZERO)
            matched[kind] = {"rows": len(s), "gross": gross, "restitution": restitution, "net": gross-restitution}
        result.update(historical_match=True, **matched,
                      total_net=matched["ret"]["net"]+matched["perc"]["net"])
    except ReplayHold as error:
        result["holds"].append(str(error))
    except Exception:
        # Malformed archives/parsers must not leak raw values or partial sums.
        result["holds"].append("malformed_or_unsupported")
    return result
