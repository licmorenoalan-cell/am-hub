"""Narrow offline checks on reviewed IIBB layouts. Output contains counts only."""
from decimal import Decimal, ROUND_DOWN
from datetime import date, datetime
from pathlib import Path
from calendar import monthrange
from zoneinfo import ZoneInfo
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
# R606M extraction order, not a guessed semantic row order. This strict
# template is deliberately limited to the reviewed fully-taxable annex.
_ARBA_SUMMARY_PREFIX = """base imponible exentaimpuesto determinadoalicuota
saldo excedente cooperativa
saldo acumulado al cierre (saldo de la dj + saldo a favor anterior)
saldo a favor anterior
saldo de la dj (id - art. 208 - deducciones + compensaciones - otros creditos sin art. 208)
total de otros creditos
credito por pago cic
honorarios profesionales (posterior ano 2003)
credito fiscal copret
pagos a cuenta registrados (original)
dj art. 208 cf (t.o.2011)
otros creditos
datos adicionales
total ingresos:
total ingresos exentos/gravados tasa 0%:
total ingresos no gravados:
total ingresos gravados:
ingresos ano anterior:
total de deducciones computadas para el periodo
compensaciones
percepciones aduaneras:
percepciones:
retenciones banco:
retenciones:
total impuesto determinado / minimo:
totales deducciones:
fecha de vencimiento:fecha de expedicion:
fecha de envio:fecha de inicio:
estado:
rectificativa:
periodo:
tipo dj:
nro. comprobante:
ingreso/s por actividad/es
ingresos declaradoscodigo de actividad
ap. y nom. o razon social:
c.u.i.t.:
anticipo impuesto iibb
comprobante declaracion jurada
impuesto sobre los ingresos brutos
agencia de recaudacion
provincia de buenos aires"""
_ARBA_ANNEX_PREFIX = """total impuesto determinado / minimo:
fecha de vencimiento:fecha de expedicion:
fecha de envio:fecha de inicio:
estado:
rectificativa:
periodo:
tipo dj:
nro. comprobante:
ingreso/s por actividad/es
ap. y nom. o razon social:
c.u.i.t.:
agencia de recaudacion
provincia de buenos aires
base imponible exentaimpuesto determinadoalicuotaingresos declaradoscodigo de actividad
anticipo impuesto iibb
anexo - detalle actividades
impuesto sobre los ingresos brutos"""
_ARBA_ACK_PREFIX = """declaracion jurada
impuesto sobre los ingresos brutos
datos de la dj
formulario:
tipo de dj:
regimen:
nro. de comprobante:
fecha de imputacion:
c.u.i.t.:
tipo de presentacion:
periodo:
monto a pagar/ saldo a favor:
constancia de presentacion de dj
el presente comprobante es valido ante cualquier requerimiento/ presentacion que deba efectuarse
con el mismo ante terceros.
agencia de recaudacion
provincia de buenos aires"""
_ARBA_MONEY = r"\$[ \t\u00a0]*(-?(?:0|[1-9][0-9]{0,12}|[1-9][0-9]{0,2}(?:\.[0-9]{3}){1,4}),[0-9]{2})"
_ARBA_ACTIVITY = re.compile(r"(\d{6})[ \t]+" + _ARBA_MONEY + r"[ \t]+([0-9]{1,2},[0-9]{2})[ \t]+" + _ARBA_MONEY + r"[ \t]*")
_ARBA_NOTICE = "si desea visualizar detalle de actividades secundarias, ver hoja 2"
_DEDUCTION_HEAD = ["deducciones del contribuyentededucciones de los agentes", "agregadas eliminadas total"]


def _clean_lines(value):
    # Whitespace normalization only: preserve labels, line order and values.
    return "\n".join(re.sub(r"[ \t\u00a0]+", " ", line.strip()) for line in value.strip().splitlines())


def _scalar(line):
    m = re.fullmatch(_ARBA_MONEY,line.strip())
    if not m:
        raise ValueError("Renglón monetario ARBA desconocido.")
    return money(m[1])


def _arba_footer(summary):
    return tuple(money(v) for v in field(r"(?m)^" + (_ARBA_MONEY + r"\n") * 6 + _ARBA_MONEY + r"\s*\Z",summary))


def _arba_observed_date(value):
    if value is None:
        return datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
    if type(value) is not date:
        raise ValueError("Fecha de observación ARBA inválida.")
    return value


def _arba_filing_date(filed, month, year, observed):
    close = date(int(year),int(month),monthrange(int(year),int(month))[1])
    if not close < filed <= observed:
        raise ValueError("Fecha de presentación fuera del período cerrado o de la observación.")


def arba_detail_summary(detail, *, observed_on=None):
    """Historical one page or strictly reviewed two-page full-taxable annex."""
    pages = [_clean_lines(p) for p in normalized(detail).split("\f")]
    if len(pages)==1 and not _ARBA_HEADER.search(pages[0]):
        if _ARBA_NOTICE in pages[0] or "anexo - detalle actividades" in pages[0]:
            raise ValueError("El detalle requiere su anexo original.")
        return pages[0], None
    if len(pages) not in (1,2):
        raise ValueError("Anexo fuera del layout revisado.")
    summary=pages[0]
    single=len(pages)==1
    annex=pages[1] if not single else None
    headers = [list(_ARBA_HEADER.finditer(p)) for p in pages]
    if any(len(m) != 1 for m in headers):
        raise ValueError("Cabecera del resumen o anexo ausente o ambigua.")
    left=headers[0][0]
    # Actual single-sheet modern original observed with precisely three
    # explicit activity rows, no annex notice and full independent sums.
    # Do not accept a missing/truncated multi-sheet summary as this layout.
    if summary[:left.start()].strip()!=_ARBA_SUMMARY_PREFIX:
        raise ValueError("Orden de rótulos o cabecera documental no reconocido.")
    a=tuple(v.strip() for v in left.groups())
    if single:
        if _ARBA_NOTICE in summary or "anexo - detalle actividades" in summary:
            raise ValueError("El detalle requiere su anexo original.")
    else:
        right=headers[1][0]
        if (annex[:right.start()].strip()!=_ARBA_ANNEX_PREFIX
                or summary.count(_ARBA_NOTICE)!=1 or _ARBA_NOTICE in annex):
            raise ValueError("Orden de rótulos o cabecera documental no reconocido.")
        if a!=tuple(v.strip() for v in right.groups()):
            raise ValueError("El anexo pertenece a otra DDJJ, fecha o identidad.")
    ident,name,reference,started,issued,month,year,filed,due=a
    validate_cuit(ident)
    start_date,issue_date,filed_date,_=(datetime.strptime(x,"%d/%m/%Y").date() for x in (started,issued,filed,due))
    observed=_arba_observed_date(observed_on)
    _arba_filing_date(filed_date,month,year,observed)
    if not start_date<=filed_date<=issue_date<=observed:
        raise ValueError("Fechas de inicio, envío y expedición no concilian.")
    tail=summary[left.end():].strip().splitlines()
    # Deduction section is identical, after exact activity/notice layout.
    if single:
        if len(tail)!=28:
            raise ValueError("Renglones del resumen de una hoja incompletos o desconocidos.")
        rows=[_ARBA_ACTIVITY.fullmatch(line) for line in tail[:3]]
        if not all(rows):
            raise ValueError("Actividades de una hoja incompletas o desconocidas.")
        tax_idx=3
    else:
        if len(tail)!=27 or tail[1]!=_ARBA_NOTICE:
            raise ValueError("Renglones del resumen incompletos o desconocidos.")
        principal=_ARBA_ACTIVITY.fullmatch(tail[0])
        annex_lines=annex[right.end():].strip().splitlines()
        rows=[_ARBA_ACTIVITY.fullmatch(line) for line in annex_lines[:-1]]
        if not principal or len(rows)<2 or not all(rows) or principal.groups()!=rows[0].groups():
            raise ValueError("Actividades del anexo incompletas o no reconocidas.")
        tax_idx=2
    total=_scalar(tail[tax_idx])
    if not single and _scalar(annex_lines[-1])!=total:
        raise ValueError("Total de impuesto del anexo no concilia.")
    if tail[tax_idx+1:tax_idx+3]!=_DEDUCTION_HEAD:
        raise ValueError("Rótulos de deducciones desconocidos.")
    ded=[]
    for line in tail[tax_idx+3:tax_idx+8]:
        m=re.fullmatch((_ARBA_MONEY+r"[ \t]+")*3+_ARBA_MONEY,line)
        if not m:
            raise ValueError("Renglón de deducciones desconocido.")
        row=tuple(money(x) for x in m.groups())
        if min(row)<0 or row[0]+row[1]-row[2]!=row[3]:
            raise ValueError("Deducciones no concilian.")
        ded.append(row)
    if len(ded)!=5 or any(ded[0][i]!=sum(row[i] for row in ded[1:]) for i in range(4)):
        raise ValueError("Totales de deducciones no concilian.")
    scalars=tuple(_scalar(line) for line in tail[tax_idx+8:])
    (compensation,deductions,*other,period_balance,prior,accumulated,cooperative,prior_year,
        gross,exempt,nontaxable,taxable)=scalars
    if (len(other)!=6 or compensation!=0 or any(other) or deductions!=ded[0][3]
            or min(prior,prior_year,gross,exempt,nontaxable,taxable)<0 or cooperative!=0
            or gross!=taxable or exempt!=0 or nontaxable!=0
            or period_balance!=(total-deductions).quantize(Decimal("0.1"),rounding=ROUND_DOWN)
            or period_balance-prior!=accumulated):
        raise ValueError("Saldo, bases o ajustes fuera del layout conciliado.")
    values=[m.groups() for m in rows]
    if len({row[0] for row in values})!=len(values):
        raise ValueError("Actividad duplicada.")
    # The reviewed normal-rate layout truncates calculated tax to one
    # decimal. No minimum, exemptions, other exceptions or signed bases
    # are interpreted: any difference requires manual evidence.
    for _,base,rate,tax in values:
        base,rate,tax=map(money,(base,rate,tax))
        if base>0 and rate==0:
            # A positive base at zero rate contradicts this fully-taxable
            # layout's zero exempt/rate-zero subtotal. A zero-base row with
            # zero tax does not make a monetary exemption claim.
            raise ValueError("Base positiva con alícuota cero requiere revisión de exención.")
        if (min(base,rate,tax)<0 or rate>100 or tax!=(base*rate/100).quantize(Decimal("0.1"),rounding=ROUND_DOWN)):
            raise ValueError("Base, alícuota e impuesto de actividad no concilian.")
    if sum(money(row[1]) for row in values)!=taxable or sum(money(row[3]) for row in values)!=total:
        raise ValueError("Totales de actividades, base gravada o impuesto no concilian.")
    return summary,(ident,reference,filed,month,year,due)


def arba_footer(detail, *, observed_on=None):
    return _arba_footer(arba_detail_summary(detail,observed_on=observed_on)[0])


def arba(detail, receipt, *, expected_cuit=None, expected_period=None, expected_transaction=None,
         expected_legal_due=None, observed_on=None):
    """Original R606M with separate official accepted receipt, no writes."""
    observed=_arba_observed_date(observed_on)
    d,modern=arba_detail_summary(detail,observed_on=observed)
    r=_clean_lines(normalized(receipt))
    if any(re.search(r"\b(rechaz\w*|borrador|en proceso|anulad\w*|pendiente)\b", text) for text in (normalized(detail), r)):
        raise ValueError("DDJJ o comprobante no aceptados.")
    prefix,sep,values=r.partition("\nr-606m\n")
    if not sep or prefix!=_ARBA_ACK_PREFIX:
        raise ValueError("Acuse oficial no reconocido.")
    ar=re.fullmatch(r"original\nmensual\n(\d{9,11})\n("+_ARBA_DATE+r")\n("+CUIT+r")\nobligacion principal\n(20\d{2}) / ((?:0[1-9]|1[0-2]))\n"+_ARBA_MONEY,values)
    if not ar:
        raise ValueError("Datos exactos del acuse no reconocidos.")
    trans,filed,ident,year,month,amount=ar.groups()
    _arba_filing_date(datetime.strptime(filed,"%d/%m/%Y").date(),month,year,observed)
    if not modern and (not re.search(r"comprobante (?:de )?declaracion jurada",d) or
            not re.search(r"(?m)^saldo de la dj \(id - art\. 208",d)
            or d.count("r-606m")!=1 or len(re.findall(CUIT,d))!=1):
        raise ValueError("Cabecera del resumen histórico ambigua.")
    if modern and expected_legal_due is not None and datetime.strptime(modern[5],"%d/%m/%Y").date()!=expected_legal_due:
        raise ValueError("El vencimiento impreso no coincide con la agenda revisada.")
    group=modern[:5] if modern else field(r"(?m)^\s*r-606m\s*\n("+CUIT+r")\s*\n[^\n]+\n(\d{9,11})"
                  r"\s*\noriginal\s*\ncerrada\s*\n\d{2}/\d{2}/\d{4}\s*\n(\d{2}/\d{2}/\d{4})"
                  r"\s*\n(\d{2})/(\d{4})\s*$",d)
    d_ident,d_trans,d_filed,d_month,d_year=group
    if ((validate_cuit(ident),trans,month,year)!=(validate_cuit(d_ident),d_trans,d_month,d_year)
            or datetime.strptime(filed,"%d/%m/%Y")!=datetime.strptime(d_filed,"%d/%m/%Y")):
        raise ValueError("Comprobante y DDJJ no coinciden en identidad, período, transacción o fecha.")
    if ((expected_cuit is not None and validate_cuit(ident)!=validate_cuit(expected_cuit))
            or (expected_period is not None and f"{year}-{month}"!=expected_period)
            or (expected_transaction is not None and trans!=expected_transaction)):
        raise ValueError("El comprobante no corresponde al expediente autorizado.")
    footer=_arba_footer(d)
    return ("ARBA · R-606M",trans,"Conciliado" if footer[0]==money(amount) else "Revisión de saldo","Acuse separado")


# Reviewed CM03 print: decimal comma, optional canonical grouped thousands,
# never an incomplete group, leading dot/zero, or decimal without cents.
_CM03_MONEY = r"\$[ \t\u00a0]*(-?(?:0|[1-9][0-9]{0,2}(?:\.[0-9]{3})*),[0-9]{2})"
# Denial vocabulary only on an explicit filing statement or labelled
# observation; legal/historical prose is not evidence of a denial.
_CM03_DENIAL_VALUE = (
    r"(?:error(?:es)?|fallid[oa]|denegad[oa]|invalid[oa]|pendiente|"
    r"no\s+(?:aceptad[oa]|presentad[oa]|aprobad[oa]|admitid[oa])"
    r"|no\s+se\s+(?:ha\s+)?(?:aceptado|presentado|aprobado|admitido))"
)
_CM03_NEGATIVE = re.compile(
    r"\b(?:rechaz\w*|borrador|en proceso|anulad\w*)\b"
    r"|\b(?:presentacion|ddjj|declaracion jurada)(?:\s*:\s*|\s+)"
    r"(?:(?:fue|es|esta|resulto|ha\s+sido)\s+|no\s+(?:fue|ha\s+sido)\s+)?"
    + _CM03_DENIAL_VALUE + r"\b"
    r"|\bobservacion\s*:\s*" + _CM03_DENIAL_VALUE + r"\b"
    r"|\bresultado[ \t]*:"  # No Result field exists in the verified print.
    r"|(?m:^[ \t]*" + _CM03_DENIAL_VALUE + r"[ \t]*$)"
    # Negative verbalized state: "no fue aceptada" is not "fue no aceptada".
    r"|\b(?:presentacion|ddjj|declaracion jurada)\s+no\s+(?:fue|ha\s+sido|esta)\s+"
    r"(?:aceptad[oa]|presentad[oa]|aprobad[oa]|admitid[oa])\b"
)



# Geographic names only: this validates row identity, not which jurisdictions
# are actually registered for the contributor. Their exact coverage still
# needs independent SIFERE evidence; unknown labels are left for review.
_CM03_JURISDICTIONS = {
    "buenos aires", "catamarca", "chaco", "chubut", "cordoba", "corrientes",
    "entre rios", "formosa", "jujuy", "la pampa", "la rioja", "mendoza",
    "misiones", "neuquen", "rio negro", "salta", "san juan", "san luis",
    "santa cruz", "santa fe", "santiago del estero", "tierra del fuego", "tucuman", "caba",
}
_CM03_JURISDICTION_ALIASES = {
    "capital": "caba", "capital federal": "caba", "ciudad autonoma de buenos aires": "caba",
}


def _cm03_timestamp(filed, period, observed_on):
    """Bound a filing against a closed period and a trusted observation date."""
    if not re.fullmatch(r"20[0-9]{2}(?:0[1-9]|1[0-2])", period):
        raise ValueError("Período CM03 inválido.")
    year, month = int(period[:4]), int(period[4:])
    close = date(year, month, monthrange(year, month)[1])
    zone = ZoneInfo("America/Argentina/Buenos_Aires")
    now = datetime.now(zone)
    if observed_on is None:
        observed = now.date()
    elif type(observed_on) is date and observed_on <= now.date():
        observed = observed_on
    else:
        raise ValueError("Fecha de observación CM03 inválida.")
    if not close < filed.date() <= observed or filed.replace(tzinfo=zone) > now:
        raise ValueError("Fecha de presentación CM03 fuera del período cerrado o de la observación.")
    return filed


def _cm03_header(detail, *, observed_on=None):
    d = normalized(detail)
    if ("jurisdicciones incluidas" not in d or "convenio multilateral" not in d
            or _CM03_NEGATIVE.search(d)):
        raise ValueError("Falta la DDJJ CM03 presentada con detalle jurisdiccional.")
    # Official print may omit version in the DDJJ header; if present, only the
    # version confirmed by the archived 5866 receipt is admitted.
    for label in (r"\bn[°º][ \t]*formulario", r"\bestado", r"\bcuit",
                  r"(?m)^[ \t]*anticipo", r"(?m)^[ \t]*secuencia",
                  r"\bdatos presentacion arca", r"\bn[°º][ \t]*de transaccion"):
        if len(re.findall(label + r"[ \t]*:", d)) != 1:
            raise ValueError("Campo de encabezado CM03 ausente o ambiguo.")
    form = field(r"(?m)\bn[°º][ \t]*formulario[ \t]*:[ \t]*([^\n]+)$", d)
    if not re.fullmatch(r"5866(?:[ \t]+v600)?[ \t]*", form):
        raise ValueError("Formulario CM03 no reconocido.")
    state = field(r"(?m)\bestado[ \t]*:[ \t]*([^\n]+)$", d)
    if state.strip() != "presentada":
        raise ValueError("Estado CM03 distinto de presentada.")
    cuit = validate_cuit(field(r"(?m)^\s*cuit\s*:\s*(" + CUIT + r")\b", d))
    period = field(r"(?m)^\s*anticipo\s*:\s*(\d{6})\s*$", d)
    sequence = field(r"(?m)^\s*secuencia\s*:\s*(original|rectificativa\s+\d+)\s*$", d)
    day, hour, trans = field(
        r"(?m)^[ \t]*datos presentacion arca[ \t]*:[ \t]*ddjj presentada el[ \t]+"
        r"(\d{2}/\d{2}/\d{4})[ \t]+-[ \t]+(\d{2}:\d{2}:\d{2})[ \t]+ante arca,"
        r"[ \t]*n[°º][ \t]*de transaccion[ \t]*:[ \t]*(\d{9,12})[ \t]*$", d)
    filed = _cm03_timestamp(datetime.strptime(day + " " + hour, "%d/%m/%Y %H:%M:%S"), period, observed_on)
    return d, cuit, period, sequence, trans, filed


def _cm03_facts(detail, *, expected_cuit=None, expected_period=None, expected_transaction=None, expected_sequence=None,
                observed_on=None):
    """CM03 with unique official header, filing time and reconciled jurisdictional totals."""
    d, cuit, period, sequence, trans, filed = _cm03_header(detail, observed_on=observed_on)
    if ((expected_cuit is not None and cuit != validate_cuit(expected_cuit))
            or (expected_period is not None and period != expected_period.replace("-", ""))
            or (expected_transaction is not None and trans != expected_transaction)
            or (expected_sequence is not None and sequence != expected_sequence)):
        raise ValueError("La DDJJ no corresponde al expediente autorizado.")
    if (len(re.findall(r"\bjurisdicciones incluidas\b", d)) != 1
            or len(re.findall(r"\btotal a pagar[ \t]*:", d)) != 1):
        raise ValueError("Tabla jurisdiccional o total CM03 ambiguos.")
    total = money(field(r"(?m)^\s*total a pagar\s*:\s*" + _CM03_MONEY + r"\s*$", d))
    table = field(r"(?m)^[ \t]*jurisdicciones incluidas[ \t]*\n([\s\S]*?)(?=^[ \t]*total a pagar[ \t]*:)", d)
    row_pattern = r"[ \t]*([a-z][a-z .-]*?)[ \t]+" + (_CM03_MONEY + r"[ \t]+") * 5 + _CM03_MONEY + r"[ \t]*"
    rows, headings = [], []
    for line in table.splitlines():
        if not line.strip():
            continue
        if "$" in line:
            match = re.fullmatch(row_pattern, line)
            if not match:
                raise ValueError("Renglón monetario jurisdiccional incompleto o no reconocido.")
            rows.append(match.groups())
        elif rows:
            raise ValueError("Detalle jurisdiccional incompleto o no reconocido.")
        else:
            headings.append(line)
    heading = " ".join(" ".join(headings).split())
    if heading not in {
        "jurisdiccion anticipo impuesto determinado valores restan valores suman a favor contribuyente a favor fisco a pagar",
        "jurisdiccion anticipo valores restan valores suman a favor a favor fisco a pagar impuesto contribuyente determinado",
    }:
        raise ValueError("Encabezado jurisdiccional CM03 no reconocido.")
    # The verified one-page DDJJ has no monetary amounts outside its table
    # and final total. Reject trailing rows, hidden tables and malformed extra
    # dollar tokens rather than silently dropping them.
    if d.count("$") != len(rows) * 6 + 1:
        raise ValueError("Importes CM03 fuera de la tabla y total reconocidos.")
    # Final aggregate row is also printed; require it and the detail to agree.
    labels = [row[0].strip() for row in rows]
    if len(rows) < 2 or labels[-1] != "totales" or len(set(labels)) != len(labels):
        raise ValueError("No se distingue la fila total de las jurisdicciones.")
    # Recognize aliases only for duplicate detection, never change the text
    # or infer that the printed inventory is complete for this account.
    canonical = [_CM03_JURISDICTION_ALIASES.get(label, label) for label in labels[:-1]]
    if any(label not in _CM03_JURISDICTIONS for label in canonical) or len(set(canonical)) != len(canonical):
        raise ValueError("Jurisdicción CM03 desconocida o repetida.")
    # Reconcile all six printed monetary aggregates, not only the last.
    # This is a table consistency check, not acceptance of a batch or proof
    # of correctness of the underlying individual tax calculations.
    printed = [tuple(money(value) for value in row[1:]) for row in rows]
    sums_match = all(sum(row[index] for row in printed[:-1]) == printed[-1][index]
                     for index in range(6))
    return dict(transaction=trans,filed_at=filed,rows=tuple(zip(canonical,printed[:-1])),
                total=total,matched=sums_match and printed[-1][-1]==total)


def cm03(detail, *, expected_cuit=None, expected_period=None, expected_transaction=None, expected_sequence=None,
         observed_on=None):
    facts=_cm03_facts(detail,expected_cuit=expected_cuit,expected_period=expected_period,
                     expected_transaction=expected_transaction,expected_sequence=expected_sequence,observed_on=observed_on)
    return ("COMARB · CM03",facts["transaction"],"Conciliado" if facts["matched"] else
            "Revisión de saldo","Transacción impresa en DDJJ")


def check_sifere_receipt(receipt, *, expected_cuit, expected_period, expected_transaction,
                         expected_filed_at=None, observed_on=None):
    """Identify the archived 5866 ticket; it does not state sequence or balance."""
    r = normalized(receipt)
    field(r"^[ \t]*acuse de recibo de dj[ \t]*$", r)
    for label in ("organismo recaudador", "formulario", "cuit", "periodo",
                  r"nro\.[ \t]+de transaccion", "fecha de presentacion"):
        if len(re.findall(r"(?m)^[ \t]*" + label + r"[ \t]*:", r)) != 1:
            raise ValueError("Campo de acuse SIFERE ausente o ambiguo.")
    join = r"(?:[ \t]+|[ \t]*\n[ \t]*)"
    field(r"^[ \t]*organismo recaudador:[ \t]*sifere convenio" + join + r"multilateral[ \t]*$", r)
    field(r"^[ \t]*formulario:[ \t]*5866[ \t]+v600[ \t]+-[ \t]+cm presentacion"
          + join + r"y" + join + r"pago[ \t]*$", r)
    if (_CM03_NEGATIVE.search(r)
            or re.search(r"\bestado[ \t]*:", r)
            or len(re.findall(r"\bcuit[ \t]*:", r)) != 1
            or "$" in r):
        # The reviewed 5866 receipt has no separate state field. Do not
        # reinterpret an unexpected status layout as accepted.
        raise ValueError("Acuse SIFERE no aceptado o de layout desconocido.")
    ident = field(r"^[ \t]*cuit:[ \t]*(\d{2}-\d{8}-\d|\d{11})[ \t]*$", r)
    period = field(r"^[ \t]*periodo:[ \t]*(20\d{2}-(?:0[1-9]|1[0-2]))[ \t]*$", r)
    ref = field(r"^[ \t]*nro\.[ \t]+de transaccion:[ \t]*(\d{9,12})[ \t]*$", r)
    day, hour = field(r"^[ \t]*fecha de presentacion[ \t]*:[ \t]*(\d{4}-\d{2}-\d{2})"
                      r"[ \t]+hora[ \t]*:[ \t]*(\d{2}:\d{2}:\d{2})[ \t]*$", r)
    filed = _cm03_timestamp(datetime.strptime(day + " " + hour, "%Y-%m-%d %H:%M:%S"),
                            period.replace("-", ""), observed_on)
    if ((validate_cuit(ident), period, ref) != (validate_cuit(expected_cuit), expected_period, expected_transaction)
            or (expected_filed_at is not None and filed != expected_filed_at)):
        raise ValueError("Acuse SIFERE fuera de alcance o fecha/hora discordante.")


def check_cm03_pair(detail, receipt, *, expected_cuit, expected_period, expected_transaction,
                    expected_sequence, observed_on=None):
    """A standalone detail or ticket is not a verified pair."""
    result = cm03(detail, expected_cuit=expected_cuit, expected_period=expected_period,
                  expected_transaction=expected_transaction, expected_sequence=expected_sequence,
                  observed_on=observed_on)
    filed = _cm03_header(detail, observed_on=observed_on)[-1]
    check_sifere_receipt(receipt, expected_cuit=expected_cuit, expected_period=expected_period,
                         expected_transaction=expected_transaction, expected_filed_at=filed,
                         observed_on=observed_on)
    return result


def verified_cm03_facts(detail,receipt,*,expected_cuit,expected_period,expected_transaction,
                        expected_sequence,observed_on=None):
    facts=_cm03_facts(detail,expected_cuit=expected_cuit,expected_period=expected_period,
                      expected_transaction=expected_transaction,expected_sequence=expected_sequence,observed_on=observed_on)
    check_sifere_receipt(receipt,expected_cuit=expected_cuit,expected_period=expected_period,
                         expected_transaction=expected_transaction,expected_filed_at=facts["filed_at"],observed_on=observed_on)
    if not facts["matched"]:raise ValueError("Totales CM03 no conciliados.")
    return facts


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
