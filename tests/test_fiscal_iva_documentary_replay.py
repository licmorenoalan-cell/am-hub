from io import BytesIO,StringIO
import csv
import re
import zipfile
from decimal import Decimal
from copy import deepcopy

import pytest
from openpyxl import Workbook

from am_hub_fiscal_iva_documentary_replay import compare_exports, xlsx_headers,raw_headers,TYPES,MONEY_RAW
OWNER='00000000019'; OTHER='00000000027'; PERIOD='2026-12'


def book(side,rows,*,owner=OWNER,headers=None,title=None,merge=False):
    wb=Workbook();ws=wb.active;ws.title='Sheet1'
    ws.append([title or f'Comprobantes de {side.capitalize()} - CUIT {owner}'])
    if merge: ws.merge_cells('A1:O1')
    ws.append(headers or xlsx_headers(side))
    for r in rows:
        kind,num,currency,fx,net,vat=r
        ws.append(['10/12/2026',f'{kind} - {TYPES[kind]}',1,num,None,'CUIT',int(OTHER),'DEMO',fx,
                   {'ARS':'$','USD':'002'}[currency],net,0,0,vat,net+vat])
    stream=BytesIO();wb.save(stream);return stream.getvalue()


def fmt(val): return f'{Decimal(str(val)):.2f}'.replace('.',',')


def raw(side,rows,*,owner=OWNER,modify=None,multimember=False):
    headers=raw_headers(side);stream=StringIO();writer=csv.DictWriter(stream,headers,delimiter=';',lineterminator='\r\n');writer.writeheader()
    for kind,num,currency,fx,net,vat in rows:
        party='Receptor' if side=='ventas' else 'Emisor'
        data={k:'' for k in MONEY_RAW}; data.update({'Otros Tributos':'0,00','Imp. Neto No Gravado':'0,00','Imp. Op. Exentas':'0,00'}); data.update({'Fecha de Emisión':'2026-12-10','Tipo de Comprobante':str(kind),'Punto de Venta':'00001',
            'Número Desde':str(num),'Número Hasta':str(num),'Cód. Autorización':'10000000000000','Tipo Doc. '+party:'80','Nro. Doc. '+party:OTHER,
            'Denominación '+party:'DEMO','Tipo Cambio':fmt(fx),'Moneda':'$' if currency=='ARS' else 'USD',
            'Imp. Neto Gravado Total':fmt(net),'Total IVA':fmt(vat),'Imp. Total':fmt(net+vat),
            'Imp. Neto Gravado IVA 21%' if vat else 'Imp. Neto Gravado IVA 0%':fmt(net),'IVA 21%':fmt(vat) if vat else ''})
        if side=='compras':data.update({'Tipo Doc. Receptor':'80','Nro. Doc. Receptor':owner})
        if modify:modify(data)
        writer.writerow(data)
    result=BytesIO()
    with zipfile.ZipFile(result,'w') as archive:
        label='emitidos' if side=='ventas' else 'recibidos'
        archive.writestr(f'comprobantes_consulta_csv_{label}_123_{owner}_20270104-1234 (montos expresados en pesos).csv',stream.getvalue().encode('utf-8'))
        if multimember:archive.writestr('other.csv',b'ignore')
    return result.getvalue()


def case(extra=False):
    sales=[(1,1,'ARS',1,100,21)]
    purchases=[(1,2,'ARS',1,100,21),(1,3,'USD',1593,200,42),(3,4,'ARS',1,50,10.5)]
    extra_b=[(6,8,'ARS',1,10,0)] if extra else []
    return dict(ventas_libro=book('ventas',sales),ventas_raw=raw('ventas',sales),compras_libro=book('compras',purchases),compras_raw=raw('compras',purchases+extra_b))


def run(files,owner=OWNER,period=PERIOD):return compare_exports(owner=owner,period=period,files=files)


def held(out):
    assert out['calculation']=='HOLD' and not any(out[k] for k in ('presentacion_allowed','import_allowed','vep_allowed','draft_allowed','payment_allowed','external_actions'))


def test_historical_layout_exact_and_raw_extra_separate():
    out=run(case(extra=True));held(out)
    assert out['disposition']=='review_differences';c=out['reconciliation']['compras'];v=out['reconciliation']['ventas']
    assert c['registered_rows_match'] and not c['exact_inventory_match'] and c['common_rows']==3 and c['raw_only']==1
    assert v['exact_inventory_match'] and v['common_rows']==1
    assert c['raw_only_native_totals']['ARS:6']['vat']=='0.00'
    assert c['book_native_totals']['USD:1']['vat']=='42.00' and c['book_native_totals']['ARS:3']['vat']=='10.50'
    assert OWNER not in str(out) and OTHER not in str(out) and 'DEMO' not in str(out)


def test_all_match_is_not_fiscal_control_or_authorization():
    out=run(case());held(out);assert out['disposition']=='registered_inventory_match_pending_fiscal_controls'


@pytest.mark.parametrize('change', ['foreign_title','wrong_period','wrong_owner','missing_file','reused','bad_header','duplicate','wrong_receiver','nonfinite','formula','invalid_date','range','bad_currency','bad_amount','rate_sum','zip_extra'])
def test_bad_sources_fail_closed(change):
    f=case();r=[(1,1,'ARS',1,100,21)]
    if change=='foreign_title': f['ventas_libro']=book('ventas',r,owner=OTHER)
    elif change=='wrong_period': held(run(f,period='2026-11'));assert run(f,period='2026-11')['disposition']=='source_or_scope_unverified';return
    elif change=='wrong_owner': held(run(f,owner=OTHER));assert run(f,owner=OTHER)['disposition']=='source_or_scope_unverified';return
    elif change=='missing_file':del f['ventas_libro']
    elif change=='reused':f['compras_libro']=f['ventas_libro']
    elif change=='bad_header':f['ventas_libro']=book('ventas',r,headers=xlsx_headers('compras'))
    elif change=='duplicate':f['ventas_raw']=raw('ventas',r+r)
    elif change=='wrong_receiver':f['compras_raw']=raw('compras',r,modify=lambda d:d.update({'Nro. Doc. Receptor':OTHER}))
    elif change=='nonfinite':f['ventas_raw']=raw('ventas',r,modify=lambda d:d.update({'Total IVA':'NaN'}))
    elif change=='formula':f['ventas_raw']=raw('ventas',r,modify=lambda d:d.update({'Total IVA':'=1+2'}))
    elif change=='invalid_date':f['ventas_raw']=raw('ventas',r,modify=lambda d:d.update({'Fecha de Emisión':'2026-12-99'}))
    elif change=='range':f['ventas_raw']=raw('ventas',r,modify=lambda d:d.update({'Número Hasta':'3'}))
    elif change=='bad_currency':f['ventas_raw']=raw('ventas',r,modify=lambda d:d.update({'Moneda':'EUR'}))
    elif change=='bad_amount':f['ventas_raw']=raw('ventas',r,modify=lambda d:d.update({'Imp. Total':''}))
    elif change=='rate_sum':f['ventas_raw']=raw('ventas',r,modify=lambda d:d.update({'IVA 21%':'20,99'}))
    elif change=='zip_extra':f['ventas_raw']=raw('ventas',r,multimember=True)
    out=run(f);held(out);assert out['disposition']=='source_or_scope_unverified'


def test_mismatched_native_fx_and_document_identity_do_not_conciliate():
    f=case();f['compras_raw']=raw('compras',[(1,2,'ARS',1,100,21),(1,3,'USD',1592,200,42),(3,9,'ARS',1,50,10.5)])
    out=run(f);held(out);c=out['reconciliation']['compras'];assert c['changed_fields']=={'exchange':1} and c['book_only']==c['raw_only']==1
    assert not c['registered_rows_match']


def test_exact_filed_pair_crosscheck_documentary_amounts_without_determination():
    from datetime import date
    from reportlab.pdfgen import canvas
    from am_hub_fiscal_iva_documentary_replay import compare_declared_totals
    from am_hub_fiscal_supervised_intake import Case
    from test_fiscal_iva_local_check import DDJJ,ACK
    digest='a'*32
    detail=DDJJ.split('  Saldo técnico')[0].replace('202611','202612').replace('15/12/2026','15/01/2027')+f'''
 F.2051 V.100 {digest}
 Total del débito fiscal del período $ 31,50
 Total del crédito fiscal del período $ 66.927,00
 Saldo técnico a favor del contribuyente del período anterior $ 0,00
 Saldo técnico a favor del contribuyente $ 66.895,50
 Saldo técnico a favor de ARCA $ 0,00
 Saldo técnico a favor del contribuyente $ 66.895,50
 Saldo a favor de libre disponibilidad del período anterior neto de usos $ 5,00
 Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ 2,00
 Saldo de libre disponibilidad a favor del contribuyente del período $ 7,00
'''
    acknowledgement=ACK.replace('2026-11','2026-12').replace('2026-12-15','2027-01-15')+f'Verificador de integridad (algorítmo MD5)\n[{digest}]\n'
    def pdf(text):
        b=BytesIO();c=canvas.Canvas(b,invariant=True);cursor=c.beginText(20,780);cursor.setFont('Courier',8)
        for line in text.splitlines():cursor.textLine(line)
        c.drawText(cursor);c.save();return b.getvalue()
    scope=Case('DEMO-CARD',OWNER,PERIOD,('IVA','NACIONAL'),date(2027,1,22),'9999999990','original','a'*64)
    report=compare_declared_totals(case=scope,files=case(extra=True),ddjj=pdf(detail),receipt=pdf(acknowledgement))
    held(report);assert report['declared_control']['coincide_aritmetica'] and report['declared_pair_matched']
    assert report['exported']['disposition']=='review_differences'
    invalid=compare_declared_totals(case=scope,files=case(),ddjj=pdf(detail),receipt=pdf(acknowledgement.replace('9999999990','9999999991')))
    held(invalid);assert invalid['disposition']=='historical_pair_or_source_unverified'
    from dataclasses import replace
    for malformed in (dict(reference=None),dict(reference=''),dict(card=''),dict(agenda_revision='x')):
        invalid=compare_declared_totals(case=replace(scope,**malformed),files=case(),ddjj=pdf(detail),receipt=pdf(acknowledgement))
        held(invalid);assert invalid['disposition']=='historical_pair_or_source_unverified'


def test_receiver_aliases_do_not_count_as_exact_across_sources():
    f=case(); rows=[(1,2,'ARS',1,100,21),(1,3,'USD',1593,200,42),(3,4,'ARS',1,50,10.5),(6,8,'ARS',1,10,0),(6,9,'ARS',1,10,0)]
    def alias(d):
        if d['Número Desde']=='8':d['Tipo Doc. Receptor']='86'
        if d['Número Desde']=='9':d.update({'Tipo Doc. Receptor':'96','Nro. Doc. Receptor':OWNER[2:10]})
    f['compras_raw']=raw('compras',rows,modify=alias); out=run(f); held(out);c=out['reconciliation']['compras']
    assert c['common_rows']==3 and c['raw_only']==2 and c['raw_only_unverified_receiver_aliases']==2 and c['registered_rows_match']
    def registered_alias(d):
        if d['Número Desde']=='2': d['Tipo Doc. Receptor']='86'
    f['compras_raw']=raw('compras',rows[:3],modify=registered_alias);c=run(f)['reconciliation']['compras']
    assert c['changed_fields']=={'owner_relation':1} and not c['registered_rows_match']


def test_blank_rate_pair_distinct_from_partial_or_missing_required_total():
    f=case(); r=[(1,1,'ARS',1,100,21)]
    f['ventas_raw']=raw('ventas',r,modify=lambda d:d.update({'Imp. Neto Gravado IVA 5%':'0,00','IVA 5%':'0,00'}))
    assert run(f)['reconciliation']['ventas']['exact_inventory_match']
    for alter in ({'IVA 5%':'0,00'},{'Total IVA':''},{'IVA 21%':''}):
        f['ventas_raw']=raw('ventas',r,modify=lambda d:d.update(alter)); assert run(f)['disposition']=='source_or_scope_unverified'


def test_xlsx_declared_dimension_cannot_hide_physical_row_or_column():
    f=case(); book2=book('ventas',[(1,1,'ARS',1,100,21),(1,2,'ARS',1,100,21)])
    dest=BytesIO()
    with zipfile.ZipFile(BytesIO(book2)) as source, zipfile.ZipFile(dest,'w') as result:
        for member in source.infolist():
            content=source.read(member)
            if member.filename=='xl/worksheets/sheet1.xml':
                assert b'A1:O4' in content
                content=content.replace(b'A1:O4',b'A1:O3')
            result.writestr(member.filename,content)
    f['ventas_libro']=dest.getvalue();out=run(f);held(out)
    assert out['disposition']=='source_or_scope_unverified' and out['stage']=='ventas_libro'


def test_zero_vat_business_document_can_be_registered_or_raw_only_without_auto_exclusion():
    f=case(); rows=[(1,2,'ARS',1,100,21),(6,5,'ARS',1,25,0),(11,6,'ARS',1,35,0)]
    f['compras_libro']=book('compras',rows)
    f['compras_raw']=raw('compras',rows+[(6,7,'ARS',1,10,0)])
    report=run(f);held(report);c=report['reconciliation']['compras']
    assert c['book_rows']==3 and c['raw_rows']==4 and c['common_rows']==3
    assert c['book_native_totals']['ARS:6']['net']=='25.00' and c['book_native_totals']['ARS:6']['vat']=='0.00'
    assert c['book_native_totals']['ARS:11']['net']=='35.00' and c['raw_only_native_totals']['ARS:6']['net']=='10.00'
    assert c['raw_only']==1 and c['registered_rows_match'] and not c['exact_inventory_match'] and report['disposition']=='review_differences'


@pytest.mark.parametrize('mutate',[lambda b:b.replace(b'r="O3"',b'r="P3"'),
                                   lambda b:b.replace(b'r="O3"',b'r="N3"'),
                                   lambda b:b.replace(b'<row r="3"',b'<row r="2"'),
                                   lambda b:b.replace(b'</sheetData>',re.search(br'<row r="3".*?</row>',b).group()+b'</sheetData>')])
def test_duplicate_or_outside_physical_xml_coordinates_hold(mutate):
    f=case();dest=BytesIO()
    with zipfile.ZipFile(BytesIO(f['ventas_libro'])) as source, zipfile.ZipFile(dest,'w') as result:
        for member in source.infolist():
            content=source.read(member)
            if member.filename=='xl/worksheets/sheet1.xml':
                changed=mutate(content);assert changed!=content;content=changed
            result.writestr(member.filename,content)
    f['ventas_libro']=dest.getvalue();out=run(f);held(out);assert out['disposition']=='source_or_scope_unverified'


def test_xlsx_explicit_empty_parent_directory_entries_from_export_are_allowed():
    f=case(); dest=BytesIO()
    with zipfile.ZipFile(BytesIO(f['ventas_libro'])) as source, zipfile.ZipFile(dest,'w') as result:
        for member in source.infolist():result.writestr(member.filename,source.read(member))
        for name in ('xl/','xl/worksheets/','_rels/','docProps/'):
            result.writestr(name,b'')
    f['ventas_libro']=dest.getvalue();assert run(f)['reconciliation']['ventas']['exact_inventory_match']


def test_real_export_without_optional_dimension_and_merged_title_is_physically_bounded():
    f=case();dest=BytesIO();f['ventas_libro']=book('ventas',[(1,1,'ARS',1,100,21)],merge=True)
    with zipfile.ZipFile(BytesIO(f['ventas_libro'])) as source,zipfile.ZipFile(dest,'w') as result:
        for member in source.infolist():
            data=source.read(member)
            if member.filename=='xl/worksheets/sheet1.xml':
                data=re.sub(br'<dimension[^>]+/>',b'',data)
                assert b'<mergeCell ref="A1:O1"' in data
            result.writestr(member.filename,data)
    f['ventas_libro']=dest.getvalue();out=run(f);held(out);assert out['reconciliation']['ventas']['exact_inventory_match']


def test_source_component_residual_is_reported_without_filling_unknown_or_overclaiming():
    f=case(); rows=[(1,2,'ARS',1,100,21),(1,3,'USD',1593,200,42),(3,4,'ARS',1,50,10.5)]
    def alter(d):
        if d['Número Desde']=='2': d['Otros Tributos']='0,01'
    f['compras_raw']=raw('compras',rows,modify=alter); out=run(f);held(out);c=out['reconciliation']['compras']
    assert c['exact_inventory_match'] and not c['raw_components_reconciled'] and out['disposition']=='review_differences'
    assert c['raw_component_residuals']=={'ARS:1':{'count':1,'net':'-0.01','absolute':'0.01','max_absolute':'0.01'}}
    assert c['book_native_totals']['ARS:1']['total']==c['raw_native_totals']['ARS:1']['total']=='121.00'
