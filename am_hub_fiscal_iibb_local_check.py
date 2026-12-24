"""Narrow offline checks on reviewed IIBB layouts. Output contains counts only."""
from decimal import Decimal
from datetime import datetime
from pathlib import Path
import re

from am_hub_fiscal_iva_local_check import field, normalized
from am_hub_fiscal_onboarding import validate_cuit

CUIT = r"\d{2}-\d{8}-\d"
MONEY = r"\$[ \t\u00a0]*(-?[\d.]+,\d{2})"


def money(value):
    return Decimal(value.replace(".", "").replace(",", "."))


def read_pdf(path, *, layout=False):
    from pypdf import PdfReader
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 10_000_000:
        raise ValueError("Entrada local no admitida.")
    pdf = PdfReader(path)
    if len(pdf.pages) != 1:
        raise ValueError("Layout de una página requerido.")
    page = pdf.pages[0]
    return (page.extract_text(extraction_mode="layout") if layout else page.extract_text()) or ""


def arba(detail, receipt, *, expected_cuit=None, expected_period=None, expected_transaction=None):
    """First-page R-606M only, original sequence. Do not search amounts anywhere."""
    d, r = normalized(detail), normalized(receipt)
    if any(re.search(r"\b(rechaz\w*|borrador|en proceso|anulad\w*)\b", text) for text in (d, r)):
        raise ValueError("DDJJ o comprobante no aceptados.")
    if not all(x in r for x in ("formulario", "declaracion jurada", "nro. de comprobante",
                                "monto a pagar/ saldo a favor")):
        raise ValueError("No es el comprobante R-606M revisado.")
    if (not re.search(r"comprobante (?:de )?declaracion jurada", d) or
            not re.search(r"(?m)^saldo de la dj \(id - art\. 208", d)):
        raise ValueError("Falta detalle R-606M con renglón de saldo de la DDJJ.")
    ar = field(r"(?m)^r-606m\s*\noriginal\s*\n[^\n]+\n(\d{9,11})\s*\n(\d{2}/\d{2}/\d{4})"
               r"\s*\n(" + CUIT + r")\s*\n[^\n]+\n(\d{4})\s*/\s*(\d{2})\s*\n" + MONEY + r"\s*$", r)
    trans, filed, ident, year, month, amount = ar
    group = field(r"(?m)^\s*r-606m\s*\n(" + CUIT + r")\s*\n[^\n]+\n(\d{9,11})"
                  r"\s*\noriginal\s*\n[^\n]+\n\d{2}/\d{2}/\d{4}\s*\n(\d{2}/\d{2}/\d{4})"
                  r"\s*\n(\d{2})/(\d{4})\s*$", d)
    d_ident, d_trans, d_filed, d_month, d_year = group
    if ((validate_cuit(ident), trans, month, year) != (validate_cuit(d_ident), d_trans, d_month, d_year)
            or datetime.strptime(filed, "%d/%m/%Y") != datetime.strptime(d_filed, "%d/%m/%Y")):
        raise ValueError("Comprobante y DDJJ no coinciden en identidad, período, transacción o fecha.")
    if ((expected_cuit is not None and validate_cuit(ident) != validate_cuit(expected_cuit))
            or (expected_period is not None and f"{year}-{month}" != expected_period)
            or (expected_transaction is not None and trans != expected_transaction)):
        raise ValueError("El comprobante no corresponde al expediente autorizado.")
    # In this template the last seven monetary-only rows are a fixed footer.
    # The first is «Saldo de la DJ», next «Total a pagar» and historical bases.
    footer = field(r"(?m)^" + (MONEY + r"\n") * 6 + MONEY + r"\s*\Z", d)
    return ("ARBA · R-606M", trans,
            "Conciliado" if money(footer[0]) == money(amount) else "Revisión de saldo",
            "Acuse separado")


def cm03(detail, *, expected_cuit=None, expected_period=None, expected_transaction=None, expected_sequence=None):
    """CM03 with printed transaction and jurisdictional totals on the same page."""
    d = normalized(detail)
    if ("jurisdicciones incluidas" not in d or "convenio multilateral" not in d
            or re.search(r"\b(rechaz\w*|borrador|en proceso|anulad\w*)\b", d)):
        raise ValueError("Falta la DDJJ CM03 presentada con detalle jurisdiccional.")
    cuit = validate_cuit(field(r"(?m)^\s*cuit\s*:\s*(" + CUIT + r")\b", d))
    period = field(r"(?m)^\s*anticipo\s*:\s*(\d{6})\s*$", d)
    sequence = field(r"(?m)^\s*secuencia\s*:\s*(original|rectificativa\s+\d+)\s*$", d)
    trans = field(r"(?m)\bddjj presentada[^\n]*\btransaccion\s*:\s*(\d{9,12})\b", d)
    if ((expected_cuit is not None and cuit != validate_cuit(expected_cuit))
            or (expected_period is not None and period != expected_period.replace("-", ""))
            or (expected_transaction is not None and trans != expected_transaction)
            or (expected_sequence is not None and sequence != expected_sequence)):
        raise ValueError("La DDJJ no corresponde al expediente autorizado.")
    total = money(field(r"(?m)^\s*total a pagar\s*:\s*" + MONEY + r"\s*$", d))
    table = field(r"(?m)^[ \t]*jurisdicciones incluidas[ \t]*\n([\s\S]*?)(?=^[ \t]*total a pagar[ \t]*:)", d)
    row_pattern = r"[ \t]*([a-z][a-z .-]*?)[ \t]+" + (MONEY + r"[ \t]+") * 5 + MONEY + r"[ \t]*"
    rows = []
    for line in table.splitlines():
        if re.search(MONEY, line):
            match = re.fullmatch(row_pattern, line)
            if not match:
                raise ValueError("Renglón monetario jurisdiccional incompleto o no reconocido.")
            rows.append(match.groups())
    # Final aggregate row is also printed; require it and the detail to agree.
    labels = [row[0].strip() for row in rows]
    if len(rows) < 2 or labels[-1] != "totales" or len(set(labels)) != len(labels):
        raise ValueError("No se distingue la fila total de las jurisdicciones.")
    # Reconcile all six printed monetary aggregates, not only the last.
    # This is a table consistency check, not acceptance of a batch or proof
    # of correctness of the underlying individual tax calculations.
    printed = [tuple(money(value) for value in row[1:]) for row in rows]
    sums_match = all(sum(row[index] for row in printed[:-1]) == printed[-1][index]
                     for index in range(6))
    return ("COMARB · CM03", trans, "Conciliado" if sums_match and printed[-1][-1] == total else
            "Revisión de saldo", "Transacción impresa en DDJJ")


def check_sifere_receipt(receipt, *, expected_cuit, expected_period, expected_transaction):
    """Identify the archived 5866 ticket; it does not state sequence or balance."""
    r = normalized(receipt)
    field(r"^[ \t]*acuse de recibo de dj[ \t]*$", r)
    join = r"(?:[ \t]+|[ \t]*\n[ \t]*)"
    field(r"^[ \t]*organismo recaudador:[ \t]*sifere convenio" + join + r"multilateral[ \t]*$", r)
    field(r"^[ \t]*formulario:[ \t]*5866[ \t]+v600[ \t]+-[ \t]+cm presentacion"
          + join + r"y" + join + r"pago[ \t]*$", r)
    if re.search(r"\b(rechaz\w*|borrador|en proceso|anulad\w*)\b", r):
        raise ValueError("Acuse SIFERE no aceptado.")
    ident = field(r"^[ \t]*cuit:[ \t]*(\d{2}-\d{8}-\d|\d{11})[ \t]*$", r)
    period = field(r"^[ \t]*periodo:[ \t]*(20\d{2}-(?:0[1-9]|1[0-2]))[ \t]*$", r)
    ref = field(r"^[ \t]*nro\.[ \t]+de transaccion:[ \t]*(\d{9,12})[ \t]*$", r)
    if (validate_cuit(ident), period, ref) != (validate_cuit(expected_cuit), expected_period, expected_transaction):
        raise ValueError("Acuse SIFERE fuera de alcance.")


def summarize(checks):
    unique = {}
    for route, transaction, result, source in checks:
        key = (route, transaction)
        prev = unique.setdefault(key, (result, source))
        if prev != (result, source):
            unique[key] = ("Revisión de saldo", "Evidencia contradictoria")
    counts = {}
    for (route, _), (result, source) in unique.items():
        key = (route, result, source)
        counts[key] = counts.get(key, 0) + 1
    return [{"ruta": route, "saldos": outcome, "tipo_evidencia": source, "casos": n,
             "pago": "Por verificar"} for (route, outcome, source), n in sorted(counts.items())]


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arba", nargs=2, action="append", default=[], metavar=("DDJJ", "ACUSE"))
    parser.add_argument("--cm03", action="append", default=[])
    args = parser.parse_args()
    results, rejected = [], 0
    for check, paths in [(arba, pair) for pair in args.arba] + [(cm03, [p]) for p in args.cm03]:
        try:
            results.append(check(*(read_pdf(p, layout=check is cm03) for p in paths)))
        except (ValueError, OSError, ArithmeticError):
            rejected += 1
    print(json.dumps(dict(resultados=summarize(results), no_acreditados=rejected), ensure_ascii=False))
    return 1 if rejected else 0


if __name__ == "__main__":
    raise SystemExit(main())
