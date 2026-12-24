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


def read_pdf(path, *, layout=False, arba_detail=False):
    from pypdf import PdfReader
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 10_000_000:
        raise ValueError("Entrada local no admitida.")
    pdf = PdfReader(path)
    if not 1 <= len(pdf.pages) <= (2 if arba_detail else 1):
        raise ValueError("Cantidad de páginas fuera del layout admitido.")
    pages = [(page.extract_text(extraction_mode="layout") if layout else page.extract_text()) or ""
             for page in pdf.pages]
    if any("\f" in text for text in pages):
        raise ValueError("Separador de página ambiguo.")
    return "\f".join(pages)


# The two-page official summary repeats the first activity in the annex.
# Never sum that activity twice, or silently ignore an extra page.
_ARBA_DATE = r"\d{2}/\d{2}/\d{4}"
_ARBA_HEADER = re.compile(r"(?m)^[ \t]*r-606m[ \t]*\n(" + CUIT + r")[ \t]*\n([^\n]+)\n(\d{9,11})[ \t]*\n"
    r"original[ \t]*\ncerrada[ \t]*\n(" + _ARBA_DATE + r")[ \t]*\n(" + _ARBA_DATE + r")[ \t]*\n"
    r"((?:0[1-9]|1[0-2]))/(20\d{2})[ \t]*\n(" + _ARBA_DATE + r")[ \t]*\n(" + _ARBA_DATE + r")[ \t]*$")
_ARBA_ACTIVITY = re.compile(r"(\d{6})[ \t]+" + MONEY + r"[ \t]+(\d+,\d{2})[ \t]+" + MONEY + r"[ \t]*")
_ARBA_NOTICE = "si desea visualizar detalle de actividades secundarias, ver hoja 2"


def _arba_footer(summary):
    return tuple(money(v) for v in field(r"(?m)^" + (MONEY + r"\n") * 6 + MONEY + r"\s*\Z", summary))


def arba_detail_summary(detail):
    """Return normalized summary and optional checked new-layout identity.

    One-page historical format remains supported. The only continuation
    allowed is a second-page R606M activity annex with the same complete
    header and all activity rows reconciling to the summary totals.
    """
    pages = normalized(detail).split("\f")
    if len(pages) == 1:
        if (_ARBA_NOTICE in pages[0] or "anexo - detalle actividades" in pages[0]
                or _ARBA_HEADER.search(pages[0])):
            raise ValueError("El detalle requiere su anexo original.")
        return pages[0], None
    if len(pages) != 2:
        raise ValueError("Anexo fuera del layout revisado.")
    summary, annex = pages
    if (summary.count(_ARBA_NOTICE) != 1 or "anexo - detalle actividades" in summary
            or annex.count("anexo - detalle actividades") != 1
            or "comprobante declaracion jurada" not in summary
            or "comprobante declaracion jurada" in annex
            or _ARBA_NOTICE in annex
            or not all(summary.count(x)==1 for x in ("saldo acumulado al cierre (saldo de la dj + saldo a favor anterior)",
                "saldo excedente cooperativa", "total ingresos gravados:", "total ingresos no gravados:",
                "total ingresos exentos/gravados tasa 0%:", "total ingresos:"))
            or not all("fecha de vencimiento:fecha de expedicion:" in p and
                       "fecha de envio:fecha de inicio:" in p and
                       "total impuesto determinado / minimo:" in p for p in pages)):
        raise ValueError("No se identifica el resumen y su anexo de actividades.")
    headers = [list(_ARBA_HEADER.finditer(p)) for p in pages]
    if any(len(m) != 1 for m in headers):
        raise ValueError("Cabecera del resumen o anexo ausente o ambigua.")
    left, right = (m[0] for m in headers)
    a, b = (tuple(v.strip() for v in m.groups()) for m in (left,right))
    if a != b:
        raise ValueError("El anexo pertenece a otra DDJJ, fecha o identidad.")
    ident, name, reference, started, issued, month, year, filed, due = a
    validate_cuit(ident)
    start_date, issue_date, filed_date, _ = (datetime.strptime(x,"%d/%m/%Y") for x in (started,issued,filed,due))
    if not start_date <= filed_date <= issue_date:
        raise ValueError("Fechas de inicio, envío y expedición no concilian.")
    tail = summary[left.end():].strip().splitlines()
    if len(tail)<3 or tail[1].strip()!=_ARBA_NOTICE:
        raise ValueError("Renglón de actividad principal o aviso de anexo no reconocido.")
    principal = _ARBA_ACTIVITY.fullmatch(tail[0].strip())
    total = re.fullmatch(MONEY,tail[2].strip())
    annex_lines = annex[right.end():].strip().splitlines()
    annex_rows = [_ARBA_ACTIVITY.fullmatch(line.strip()) for line in annex_lines[:-1]]
    annex_total = re.fullmatch(MONEY,annex_lines[-1].strip()) if annex_lines else None
    if (not principal or sum(bool(_ARBA_ACTIVITY.fullmatch(line.strip())) for line in tail)!=1
            or not total or not annex_total or len(annex_rows)<2
            or not all(annex_rows) or principal.groups()!=annex_rows[0].groups()):
        raise ValueError("Actividades del anexo incompletas o no reconocidas.")
    values=[m.groups() for m in annex_rows]
    if len({row[0] for row in values})!=len(values):
        raise ValueError("Actividad duplicada en el anexo.")
    # Do not guess exempt/unclassified bases. This layout supports a full
    # taxable activity total only; differing bases retain manual review.
    footer=_arba_footer(summary)
    # New summary's second footer cell is *cooperative excess*, not an
    # amount to pay. Require zero cooperative excess and reconcile the
    # signed period result with the prior positive credit to the accumulated
    # amount that the separate acuse reports. Do not infer payment.
    balance_rows=tuple(money(v) for v in field(r"(?m)^" + (MONEY + r"\n") * 8 + MONEY + r"\s*\Z",summary))
    if (balance_rows[1]<0 or balance_rows[0]-balance_rows[1]!=footer[0] or footer[1]!=0
            or any(money(row[1])<0 or money(row[3])<0 for row in values)
            or sum(money(row[1]) for row in values)!=footer[6]
            or footer[3]!=footer[6] or footer[4]!=0 or footer[5]!=0
            or sum(money(row[3]) for row in values)!=money(total[1])
            or money(total[1])!=money(annex_total[1])):
        raise ValueError("Totales de actividades, base gravada o impuesto no concilian.")
    return summary, (ident,reference,filed,month,year,due)


def arba_footer(detail):
    """Read the same verified summary footer, never an annex footer."""
    return _arba_footer(arba_detail_summary(detail)[0])


def arba(detail, receipt, *, expected_cuit=None, expected_period=None, expected_transaction=None,
         expected_legal_due=None):
    """Original R-606M, single page or fully reconciled official activity annex."""
    d, modern = arba_detail_summary(detail)
    r = normalized(receipt)
    if any(re.search(r"\b(rechaz\w*|borrador|en proceso|anulad\w*)\b", text) for text in (normalized(detail), r)):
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
    if modern and expected_legal_due is not None and datetime.strptime(modern[5],"%d/%m/%Y").date()!=expected_legal_due:
        raise ValueError("El vencimiento impreso no coincide con la agenda revisada.")
    group = modern[:5] if modern else field(r"(?m)^\s*r-606m\s*\n(" + CUIT + r")\s*\n[^\n]+\n(\d{9,11})"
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
    # The last seven monetary-only rows belong to the checked summary, not
    # the annex. The modern layout binds the accumulated balance to the
    # receipt; cooperative excess is checked separately above.
    footer = _arba_footer(d)
    return ("ARBA · R-606M", trans,
            "Conciliado" if footer[0] == money(amount) else "Revisión de saldo",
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
            results.append(check(*(read_pdf(p, layout=check is cm03,
                arba_detail=check is arba and i==0) for i,p in enumerate(paths))))
        except (ValueError, OSError, ArithmeticError):
            rejected += 1
    print(json.dumps(dict(resultados=summarize(results), no_acreditados=rejected), ensure_ascii=False))
    return 1 if rejected else 0


if __name__ == "__main__":
    raise SystemExit(main())
