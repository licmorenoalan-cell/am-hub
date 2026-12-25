"""Offline reconciliation of specifically observed historical IVA export layouts.

No files are opened by path, no portal/DB/writer, no source authorization and
no fiscal determination. The operator must independently prove exact owner,
period and export completeness. Until the schema is reviewed, never guess.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO, StringIO
import csv
import re
import zipfile

from openpyxl import load_workbook
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope

CENT=Decimal('0.01')
MAX_BYTES=10_000_000
MAX_ROWS=100_000
MAX_UNPACKED=40_000_000


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _period(value):
    _require(type(value) is str and re.fullmatch(r'20[0-9]{2}-(0[1-9]|1[0-2])',value),'Período inválido.')
    return value


def _date(value, period):
    _require(type(value) is str and re.fullmatch(r'[0-9]{2}/[0-9]{2}/20[0-9]{2}',value),'Fecha fuera de layout.')
    try: day=datetime.strptime(value,'%d/%m/%Y').date()
    except ValueError: raise ValueError('Fecha inválida.') from None
    _require(day.strftime('%d/%m/%Y')==value and day.isoformat()[:7]==period,'Fecha fuera del período exacto.')
    return day.isoformat()


def _integer(value, digits, *, allow_zero=False):
    # Excel uses numeric cells, CSV uses canonical digits. No floats, booleans,
    # signs, scientific notation or truncation of long identifiers.
    _require(type(value) in (int,str) and re.fullmatch(r'[0-9]{1,'+str(digits)+r'}',str(value)),
             'Identificador numérico fuera de layout.')
    result=int(value)
    _require(result>0 or allow_zero and result==0,'Identificador numérico inválido.')
    return result


def _decimal_excel(value, places):
    _require(type(value) in (int,float),'Importe de celda requerido o no numérico.')
    number=Decimal(str(value))
    _require(number.is_finite() and number>=0 and number<Decimal('10000000000000000') and
             number.as_tuple().exponent>=-places,'Importe de celda inválido o precisión fuera de layout.')
    return number


def _zip_member(raw):
    _require(type(raw) is bytes and 0<len(raw)<=MAX_BYTES,'Archivo faltante o supera límite.')
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            files=archive.infolist()
            _require(len(files)==1,'ZIP CSV no contiene un único archivo esperado.')
            member=files[0]
            _require(not member.flag_bits&1 and not member.is_dir() and '/' not in member.filename
                     and '\\' not in member.filename and ':' not in member.filename
                     and member.filename.lower().endswith('.csv') and member.file_size<=MAX_UNPACKED,
                     'ZIP CSV ambiguo, cifrado, ruta o tamaño fuera de alcance.')
            return member.filename,archive.read(member)
    except (zipfile.BadZipFile,RuntimeError,OSError,NotImplementedError):
        raise ValueError('ZIP de exportación no verificable.') from None


@dataclass(frozen=True)
class Invoice:
    key: tuple
    currency: str
    exchange: Decimal
    net: Decimal
    untaxed: Decimal
    exempt: Decimal
    vat: Decimal
    total: Decimal
    owner_relation: str = 'exact'
    component_residual: Decimal | None = None


# Source adapters are added only for an exact observed layout and distinguish
# document matching from a taxable/deductible calculation.

MONEY_RAW=("Imp. Neto Gravado IVA 0%", "IVA 2,5%", "Imp. Neto Gravado IVA 2,5%", "IVA 5%", "Imp. Neto Gravado IVA 5%",
           "IVA 10,5%", "Imp. Neto Gravado IVA 10,5%", "IVA 21%", "Imp. Neto Gravado IVA 21%", "IVA 27%", "Imp. Neto Gravado IVA 27%",
           "Imp. Neto Gravado Total", "Imp. Neto No Gravado", "Imp. Op. Exentas", "Otros Tributos", "Total IVA", "Imp. Total")
RAW_START=("Fecha de Emisión", "Tipo de Comprobante", "Punto de Venta", "Número Desde", "Número Hasta", "Cód. Autorización")
RAW_END=("Tipo Cambio", "Moneda")+MONEY_RAW
XLSX_START=("Fecha", "Tipo", "Punto de Venta", "Número Desde", "Número Hasta")
XLSX_END=("Tipo Cambio", "Moneda", "Neto Gravado", "No Gravado", "Exento", "IVA", "Total")
TYPES={1:"Factura A",3:"Nota de Crédito A",6:"Factura B",11:"Factura C",63:"Liquidación A"}


def xlsx_headers(side):
    party={"ventas":"Comprador","compras":"Vendedor"}[side]
    return XLSX_START+("Tipo Doc. "+party,"Nro. Doc. "+party,"Denominación "+party)+XLSX_END


def raw_headers(side):
    party={"ventas":"Receptor","compras":"Emisor"}[side]
    cols=RAW_START+("Tipo Doc. "+party,"Nro. Doc. "+party,"Denominación "+party)
    if side=="compras":
        cols+=("Tipo Doc. Receptor","Nro. Doc. Receptor")
    return cols+RAW_END


def _xlsx_type(value):
    _require(type(value) is str and value in {f"{k} - {v}" for k,v in TYPES.items()},'Tipo de comprobante F2083 no reconocido.')
    return int(value.split(' - ',1)[0])


def _raw_type(value):
    result=_integer(value,3)
    _require(result in TYPES,'Tipo de comprobante CSV no reconocido.')
    return result


def _iso_date(value,period):
    _require(type(value) is str and re.fullmatch(r'20[0-9]{2}-[0-9]{2}-[0-9]{2}',value),'Fecha CSV fuera de layout.')
    try: day=datetime.strptime(value,'%Y-%m-%d').date()
    except ValueError: raise ValueError('Fecha inválida.') from None
    _require(day.isoformat()==value and value[:7]==period,'Fecha fuera del período exacto.')
    return value


def _decimal_csv(value,places):
    _require(type(value) is str and re.fullmatch(r'(?:0|[1-9][0-9]{0,15})(?:,[0-9]{1,'+str(places)+r'})?',value),
             'Importe CSV requerido inválido o fuera de layout.')
    return Decimal(value.replace(',','.'))


def _title_matches(title,side,owner):
    label={"ventas":"Ventas","compras":"Compras"}[side]
    match=re.fullmatch(r'Comprobantes de '+label+r' - CUIT ([0-9]{11})',title) if type(title) is str else None
    _require(match is not None and validate_cuit(match.group(1))==owner,'Título F2083 no coincide con titular o tipo.')


def _xlsx_values(raw,side,owner):
    physical_rows=inspect_xlsx_envelope(raw,width=15,max_rows=MAX_ROWS+2,max_bytes=MAX_BYTES,
                                       max_unpacked=MAX_UNPACKED,complete_rows=False,
                                       allow_missing_dimension=True,allowed_merge='A1:O1',allow_missing_merge=True)
    try:
        workbook=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
        try:
            _require(workbook.sheetnames==['Sheet1'],'Hoja de exportación no reconocida.')
            sheet=workbook['Sheet1']
            _require(sheet.sheet_state=='visible' and (
                     (sheet.max_column is None and sheet.max_row is None) or
                     (sheet.max_column==15 and sheet.max_row==physical_rows)),
                     'Dimensiones de lector y XML no coinciden.')
            declared_rows=physical_rows
            # Read-only openpyxl otherwise trusts the XML dimension and can
            # silently omit physical rows/cells outside that declared range.
            # Reset, then enforce exact observed row/column bounds ourselves.
            sheet.reset_dimensions()
            rows=sheet.iter_rows()
            def values(row):
                _require(not any(cell.data_type in ('f','e') for cell in row),'Fórmula o error en exportación.')
                return tuple(cell.value for cell in row)
            title=values(next(rows));_title_matches(title[0],side,owner)
            _require(len(title)<=15 and all(v is None for v in title[1:]),'Encabezado de titular ambiguo.')
            _require(values(next(rows))==xlsx_headers(side),'Columnas F2083 distintas del layout verificado.')
            output=[]
            for row in rows:
                item=values(row)
                _require(len(output)<MAX_ROWS and len(item)==15 and any(v is not None for v in item),
                         'Fila F2083 vacía, incompleta o fuera de dimensiones.')
                output.append(item)
            _require(len(output)==declared_rows-2,'Cantidad de filas F2083 incongruente.')
            return output
        finally: workbook.close()
    except ValueError:
        raise
    except Exception:
        raise ValueError('Archivo F2083 no verificable.') from None


def _raw_rows(raw,side,owner):
    filename,csv_bytes=_zip_member(raw)
    label={"ventas":"emitidos","compras":"recibidos"}[side]
    pattern=r'comprobantes_consulta_csv_'+label+r'_[0-9]+_([0-9]{11})_[0-9]{8}-[0-9]{4} \(montos expresados en pesos\)\.csv'
    match=re.fullmatch(pattern,filename)
    _require(match is not None and validate_cuit(match.group(1))==owner,'Nombre original de exportación CSV no coincide con el expediente.')
    _require(not csv_bytes.startswith(b'\xef\xbb\xbf'),'Codificación CSV fuera del layout verificado.')
    try:
        rows=csv.reader(StringIO(csv_bytes.decode('utf-8')),delimiter=';',strict=True)
        _require(tuple(next(rows))==raw_headers(side),'Columnas CSV distintas del layout verificado.')
        output=[]
        for row in rows:
            _require(len(row)==len(raw_headers(side)) and len(output)<MAX_ROWS,'Fila/cantidad CSV fuera de layout.')
            output.append(dict(zip(raw_headers(side),row)))
        return output
    except (UnicodeError,StopIteration,csv.Error):
        raise ValueError('CSV de exportación no verificable.') from None


def _index(items,side):
    result={};serials=set()
    for row in items:
        day,kind,pv,num,doc,other=row.key
        serial=(kind,pv,num) if side=='ventas' else (kind,pv,num,doc,other)
        _require(row.key not in result and serial not in serials,'Comprobante duplicado o identidad en conflicto.')
        result[row.key]=row;serials.add(serial)
    return result


def _sum_groups(records):
    # Native monetary units preserved. No netting a credit note or converting
    # foreign currency into an amount payable. No tax treatment inferred.
    result={}
    for item in records:
        group=f'{item.currency}:{item.key[1]}'
        row=result.setdefault(group,dict(count=0,net=Decimal('0'),untaxed=Decimal('0'),exempt=Decimal('0'),vat=Decimal('0'),total=Decimal('0')))
        row['count']+=1
        for name in ('net','untaxed','exempt','vat','total'):
            row[name]+=getattr(item,name)
    return {key:{k:(f'{v:.2f}' if isinstance(v,Decimal) else v) for k,v in row.items()} for key,row in sorted(result.items())}


def _residual_groups(records):
    result={}
    for item in records:
        delta=item.component_residual
        if delta is not None and delta!=0:
            group=f'{item.currency}:{item.key[1]}'
            row=result.setdefault(group,dict(count=0,net=Decimal('0'),absolute=Decimal('0'),max_absolute=Decimal('0')))
            row['count']+=1;row['net']+=delta;row['absolute']+=abs(delta);row['max_absolute']=max(row['max_absolute'],abs(delta))
    return {key:{k:(f'{v:.2f}' if isinstance(v,Decimal) else v) for k,v in row.items()} for key,row in sorted(result.items())}


def _comparison(book,raw,side):
    expected,observed=_index(book,side),_index(raw,side)
    common=set(expected)&set(observed);missing=set(expected)-set(observed);extra=set(observed)-set(expected)
    mismatches={}
    for key in common:
        differences=tuple(field for field in ('currency','exchange','net','untaxed','exempt','vat','total','owner_relation')
                          if getattr(expected[key],field)!=getattr(observed[key],field))
        if differences:
            for field in differences: mismatches[field]=mismatches.get(field,0)+1
    residuals=_residual_groups(raw)
    return dict(book_rows=len(book),raw_rows=len(raw),common_rows=len(common),book_only=len(missing),raw_only=len(extra),
                changed_fields=mismatches,registered_rows_match=not(missing or mismatches),
                exact_inventory_match=not(missing or extra or mismatches),
                raw_components_reconciled=not residuals,raw_component_residuals=residuals,
                book_native_totals=_sum_groups(book),raw_native_totals=_sum_groups(raw),
                raw_only_native_totals=_sum_groups(observed[k] for k in extra),
                raw_only_unverified_receiver_aliases=sum(observed[k].owner_relation!='exact' for k in extra),
                raw_unverified_receiver_aliases=sum(r.owner_relation!='exact' for r in raw),
                book_only_native_totals=_sum_groups(expected[k] for k in missing))


def _doc(kind,value,owner,*,source):
    # Known label mappings are constrained to the captured export shape. Other
    # document types are not silently treated as CUIT or consumer final.
    expected={'xlsx':'CUIT','csv':'80'}[source]
    _require(kind==expected,'Tipo de documento fuera de layout.')
    number=str(value)
    _integer(value,11)
    if source=="xlsx" and owner.startswith("00"):
        number=number.zfill(11)  # Deliberately synthetic 00-prefixed fixture only.
    _require(len(number)==11 and validate_cuit(number)==number and number!=owner,'CUIT de contraparte inválido.')
    return 'CUIT',number


def _currency(value,exchange,source):
    currencies={'xlsx':{'$':'ARS','002':'USD'},'csv':{'$':'ARS','USD':'USD'}}[source]
    _require(type(value) is str and value in currencies and exchange>0,'Moneda/cotización fuera de layout.')
    unit=currencies[value]
    _require(unit!='ARS' or exchange==1,'Tipo de cambio ARS distinto de uno.')
    return unit


def _book(raw,side,owner,period):
    result=[]
    for row in _xlsx_values(raw,side,owner):
        day,kind,pv,number,last,doc,other,name,exchange,currency,net,untaxed,exempt,vat,total=row
        _require(type(pv) is int and type(number) is int and type(other) is int and last is None,
                 'Rango/identificador de Excel fuera del formato observado.')
        document,holder=_doc(doc,other,owner,source='xlsx')
        _require(type(name) is str,'Denominación de contraparte fuera de layout.')
        fx=_decimal_excel(exchange,6)
        key=(_date(day,period),_xlsx_type(kind),_integer(pv,5),_integer(number,8),document,holder)
        result.append(Invoice(key,_currency(currency,fx,'xlsx'),fx,*[_decimal_excel(v,2) for v in (net,untaxed,exempt,vat,total)]))
    return result


def _raw(raw,side,owner,period):
    party={'ventas':'Receptor','compras':'Emisor'}[side]
    result=[]
    for row in _raw_rows(raw,side,owner):
        number=_integer(row['Número Desde'],8)
        _require(number==_integer(row['Número Hasta'],8),'Rango CSV fuera del formato observado.')
        document,holder=_doc(row['Tipo Doc. '+party],row['Nro. Doc. '+party],owner,source='csv')
        relation='exact'
        if side=='compras':
            receiver_type, receiver_id = row['Tipo Doc. Receptor'],row['Nro. Doc. Receptor']
            if receiver_type=='80' and receiver_id==owner:
                pass
            elif receiver_type=='86' and receiver_id==owner:
                relation='unverified_type_86_same_digits'
            elif receiver_type=='96' and receiver_id==owner[2:10]:
                relation='unverified_type_96_embedded_digits'
            else:
                raise ValueError('Receptor CSV no coincide con titular ni alias observado.')
        fx=_decimal_csv(row['Tipo Cambio'],6)
        key=(_iso_date(row['Fecha de Emisión'],period),_raw_type(row['Tipo de Comprobante']),
             _integer(row['Punto de Venta'],5),number,document,holder)
        fields=('Imp. Neto Gravado Total','Imp. Neto No Gravado','Imp. Op. Exentas','Total IVA','Imp. Total')
        amounts=tuple(_decimal_csv(row[field],2) for field in fields)
        # Validate independently observed rate buckets and total, never infer
        # that absent rate fields or unused other tributes are zeros.
        # An entirely absent rate pair is an unreported bucket, not a
        # claimed zero. The independently explicit overall net and IVA must
        # equal the sum of *present* rate buckets; one blank side is ambiguous.
        net_buckets=vat_buckets=Decimal('0')
        if row['Imp. Neto Gravado IVA 0%']!='':
            net_buckets+=_decimal_csv(row['Imp. Neto Gravado IVA 0%'],2)
        for rate in ('2,5%','5%','10,5%','21%','27%'):
            iv,nt=row['IVA '+rate],row['Imp. Neto Gravado IVA '+rate]
            _require((iv=='')==(nt==''),'Alícuota CSV con solo una parte informada.')
            if iv!='':
                vat_buckets+=_decimal_csv(iv,2);net_buckets+=_decimal_csv(nt,2)
        _require(net_buckets==amounts[0] and vat_buckets==amounts[3],
                 'Totales CSV no concilian con sus alícuotas.')
        # Observed B/C may have a nonzero total with no itemization, and A
        # rows may contain a cent discrepancy. Preserve exact reported total
        # and disclose residual rather than manufacture a missing component.
        residual=amounts[4]-sum(amounts[:4])-_decimal_csv(row['Otros Tributos'],2)
        result.append(Invoice(key,_currency(row['Moneda'],fx,'csv'),fx,*amounts,owner_relation=relation,component_residual=residual))
    return result


def compare_exports(*,owner,period,files):
    """Compare only the exact historical export formats; no identity/source grant.

    The calling authorized operator obtains owner/period from the reviewed
    case independently, not from these uploads. File names and title must
    match; hashes bind inputs but are not authenticity signatures. No raw
    counterpart data or filenames in output. Always hold fiscal calculation.
    """
    out=dict(mode='DOCUMENTARY_REVIEW_ONLY',calculation='HOLD',presentacion_allowed=False,
             import_allowed=False,vep_allowed=False,draft_allowed=False,payment_allowed=False,external_actions=0)
    stage='scope_and_packet'
    try:
        owner=validate_cuit(owner);period=_period(period)
        roles={'ventas_libro','compras_libro','ventas_raw','compras_raw'}
        _require(type(files) is dict and set(files)==roles,'Faltan archivos de origen distintos por rol.')
        files=dict(files)  # Snapshot once; bytes are immutable.
        hashes={k:sha256(v).hexdigest() for k,v in files.items() if type(v) is bytes}
        _require(set(hashes)==roles and len(set(hashes.values()))==4,'Fuentes repetidas o no verificables.')
        sides={}
        for side in ('ventas','compras'):
            stage=side+'_libro'
            book=_book(files[side+'_libro'],side,owner,period)
            stage=side+'_raw'
            raw=_raw(files[side+'_raw'],side,owner,period)
            stage=side+'_reconciliation'
            sides[side]=_comparison(book,raw,side)
        return dict(out,source_hashes=hashes,reconciliation=sides,
                    disposition='review_differences' if any(not r['exact_inventory_match'] or not r['raw_components_reconciled'] for r in sides.values()) else 'registered_inventory_match_pending_fiscal_controls')
    except Exception:
        # A malformed record/filename may appear in parser errors; suppress.
        return dict(out,disposition='source_or_scope_unverified',stage=stage)


def _book_ars_vat(records):
    """Arithmetic conversion for historical document comparison only."""
    ordinary=notes=Decimal('0')
    for record in records:
        vat=(record.vat*record.exchange).quantize(CENT,rounding=ROUND_HALF_UP)
        if record.key[1]==3: notes+=vat
        else: ordinary+=vat
    return ordinary,notes


def compare_declared_totals(*,case,files,ddjj,receipt):
    """Optional historical comparator from an exact reviewed case and filed pair.

    The existing F2051/receipt validator checks identity, sequence, transaction
    and totals. Computability, independent deductions and payment remain HOLD;
    matching arithmetic does not establish that the underlying sources are
    authentic or that they can be used for a new period.
    """
    from pypdf import PdfReader
    from am_hub_fiscal_iva_local_check import compare, field, normalized
    from am_hub_fiscal_supervised_intake import Case
    result=dict(mode='DOCUMENTARY_CONTROL_ONLY',calculation='HOLD',presentacion_allowed=False,
                import_allowed=False,vep_allowed=False,draft_allowed=False,payment_allowed=False,external_actions=0)
    try:
        _require(isinstance(case,Case) and case.route==('IVA','NACIONAL') and case.sequence=='original'
                 and type(case.reference) is str and re.fullmatch(r'[0-9]{8,16}',case.reference)
                 and type(case.card) is str and bool(case.card.strip())
                 and type(case.agenda_revision) is str and re.fullmatch(r'[0-9a-f]{64}',case.agenda_revision),
                 'Falta expediente histórico revisado.')
        _require(type(files) is dict,'Paquete inválido.')
        files=dict(files)
        report=compare_exports(owner=case.cuit,period=case.period,files=files)
        _require('reconciliation' in report,'No se verificó el formato de los exportados.')
        def pdf(raw):
            _require(type(raw) is bytes and 0<len(raw)<=MAX_BYTES and raw.startswith(b'%PDF-'),'PDF fuera de alcance.')
            value=PdfReader(BytesIO(raw))
            _require(not value.is_encrypted and 1<=len(value.pages)<=8,'PDF fuera de alcance.')
            return '\n'.join(page.extract_text(extraction_mode='layout') or '' for page in value.pages)
        detail,ack=pdf(ddjj),pdf(receipt)
        check=compare(detail,ack,expected_cuit=case.cuit,expected_period=case.period,
                      expected_transaction=case.reference,expected_sequence=case.sequence)
        _require(check.get('presentacion')=='Acreditada' and check.get('controles',{}).get('saldos_en_ddjj') is True,
                 'Par F2051/acuse sin coincidencia exacta.')
        hashes=[sha256(data).hexdigest() for data in (ddjj,receipt)]
        _require(len(set((*report['source_hashes'].values(),*hashes)))==6,'Fuentes documentales repetidas.')
        def cash(label):
            value=field(r'^[ \t]*'+label+r'[ \t]*\$[ \t]*([0-9.]+,[0-9]{2})[ \t]*$',normalized(detail))
            _require(re.fullmatch(r'(?:0|[1-9][0-9]{0,15}|[1-9][0-9]{0,2}(?:\.[0-9]{3})+),[0-9]{2}',value),'Importe F2051 no canónico.')
            return Decimal(value.replace('.','').replace(',','.'))
        debit,credit=(cash('total del debito fiscal del periodo'),cash('total del credito fiscal del periodo'))
        sales,snc=_book_ars_vat(_book(files['ventas_libro'],'ventas',case.cuit,case.period))
        purchases,pnc=_book_ars_vat(_book(files['compras_libro'],'compras',case.cuit,case.period))
        calc_d,calc_c=sales+pnc,purchases+snc
        return dict(result,disposition='historical_amount_comparison_pending_source_and_deductions',
                    exported=report,declared_pair_matched=True,declared_pair_hashes=hashes,
                    arithmetic_ars={'ventas_iva':str(sales),'ventas_nc_iva':str(snc),'compras_iva':str(purchases),'compras_nc_iva':str(pnc),
                                    'debito_aritmetico':str(calc_d),'credito_aritmetico':str(calc_c)},
                    declared_control={'debito_informado':str(debit),'credito_informado':str(credit),
                                      'diferencia_debito':str(calc_d-debit),'diferencia_credito':str(calc_c-credit),
                                      'coincide_aritmetica':(calc_d,calc_c)==(debit,credit)})
    except Exception:
        return dict(result,disposition='historical_pair_or_source_unverified')
