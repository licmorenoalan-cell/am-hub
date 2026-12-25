from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import copy
import os

import pytest
from reportlab.pdfgen import canvas

from am_hub_fiscal_iva_historical_replay import review_historical_packet,FORMAT
from am_hub_fiscal_supervised_intake import decode_scope
from am_hub_fiscal_card_schedule import plan
from am_hub_fiscal_supervised_agenda import agenda_revision
from am_hub_tax_calendar import encode_metadata
from test_fiscal_iva_documentary_replay import case as ledger,OWNER,PERIOD
from test_fiscal_iva_deduction_replay import data as deductions,xlsx,row
from test_fiscal_iva_local_check import DDJJ,ACK

TODAY=date(2027,1,24)


def pdf(text):
    stream=BytesIO();c=canvas.Canvas(stream,invariant=True);cursor=c.beginText(20,780);cursor.setFont('Courier',8)
    for line in text.splitlines():cursor.textLine(line)
    c.drawText(cursor);c.save();return stream.getvalue()


def pair(total_ded='58,25',final='63,25'):
    digest='a'*32
    detail=DDJJ.split('  Saldo técnico')[0].replace('202611','202612').replace('15/12/2026','15/01/2027')+f'''
 F.2051 V.100 {digest}
 Total del débito fiscal del período $ 31,50
 Total del crédito fiscal del período $ 66.927,00
 Saldo técnico a favor del contribuyente del período anterior $ 0,00
 Saldo técnico a favor del contribuyente $ 66.895,50
 Saldo técnico a favor de ARCA $ 0,00
 Saldo técnico a favor del contribuyente $ 66.895,50
 Saldo a favor de libre disponibilidad del periodo anterior neto de usos $ 5,00
 Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ {total_ded}
 Saldo de libre disponibilidad a favor del contribuyente del período $ {final}
'''
    ack=ACK.replace('2026-11','2026-12').replace('2026-12-15','2027-01-15')+f'Verificador de integridad (algorítmo MD5)\n[{digest}]\n'
    return pdf(detail),pdf(ack)


def projection():
    client='DEMO-ACCOUNT';profile='DEMO-FICHA';card='DEMO-CARD'
    selected=dict(id=card,cliente=client,estado='Pendiente',serie_id='DEMO-SERIE',recurrente='Sí',fecha_limite='2027-01-22',
                  id_externo=encode_metadata(dict(impuesto='IVA',obligacion='MENSUAL',jurisdiccion='NACIONAL',periodo=PERIOD)))
    clients=[dict(id=client,cliente=client,estado='Activo')];profiles=[dict(id=profile,cliente=client,cuit=OWNER)]
    mapped,blocked=plan(client,profile,[card],clients,profiles,[selected],_fixture=True)
    assert not blocked and len(mapped)==1
    pin=agenda_revision(dict(card=card,tax='IVA',jurisdiction='NACIONAL',period=PERIOD,
                             legal_due=mapped[0]['due'].isoformat(),legal_source=mapped[0]['source']))
    value=dict(client=client,profile=profile,cuit=OWNER,card=card,period=PERIOD,route=['IVA','NACIONAL'],
               reference='9999999990',sequence='original',clients=clients,profiles=profiles,cards=[selected],reviewed_agenda_revision=pin)
    return json.dumps(value).encode()


def raw_deductions():
    files=deductions()
    dates={'Fecha Ret./Perc.':'01/12/2026','Fecha Comprobante':'01/12/2026','Fecha Ingreso':'02/12/2026'}
    files['source_ret']=xlsx([row('0000000001',10.25,kind='ret',**dates)])
    files['source_perc']=xlsx([row('1',20.25,**dates),row('2',30,**dates),row('3',-2.25,doc_type='NOTA DE CREDITO',**dates)])
    for role in ('applied_ret','applied_perc'):files[role]=files[role].replace(b'2026-04-01',b'2026-12-01')
    return files


def setup_case(tmp_path,monkeypatch):
    p=tmp_path/'case';s=tmp_path/'source';p.mkdir(mode=0o700);s.mkdir(mode=0o700)
    scope=projection();(p/'alcance.json').write_bytes(scope);(p/'alcance.json').chmod(0o600)
    source=dict(ledger(extra=True),**raw_deductions());source['ddjj'],source['acuse']=pair()
    ext={r:('.xlsx' if r.endswith('_libro') or r.startswith('source_') else '.zip' if r.endswith('_raw') else '.csv' if r.startswith('applied_') else '.pdf') for r in source}
    manifest=dict(format=FORMAT,scope_sha256=sha256(scope).hexdigest(),period=PERIOD,observed_on=TODAY.isoformat(),files={})
    def save(role,raw):
        dest=(p if role in ('ddjj','acuse') else s)/(role+ext[role]);dest.write_bytes(raw);dest.chmod(0o600)
        manifest['files'][role]=dict(name=dest.name,sha256=sha256(raw).hexdigest())
    for role,data in source.items():save(role,data)
    # Production always validates real scope, never exposes a fixture flag.
    # Substitute only in synthetic tests to exercise a 00-prefixed projection.
    monkeypatch.setattr('am_hub_fiscal_iva_historical_replay.decode_scope',lambda raw:decode_scope(raw,fixture=True))
    return p,s,manifest,source,save


def run(p,s,m):return review_historical_packet(p,s,json.dumps(m).encode(),today=TODAY)


def held(r):assert r['calculation']=='HOLD' and not any(r[k] for k in ('presentacion_allowed','import_allowed','vep_allowed','draft_allowed','payment_allowed','external_actions'))


def test_exact_pinned_historical_replay_with_distinct_coverage_holds(tmp_path,monkeypatch):
    p,s,m,_,_=setup_case(tmp_path,monkeypatch);before={f.name:sha256(f.read_bytes()).hexdigest() for parent in (p,s) for f in parent.iterdir()}
    r=run(p,s,m);held(r)
    assert r['filed_pair_match'] and r['file_integrity']=='pinned_match'
    assert r['source_comparison']['compras']['raw_only']==1 and 'source_inventory_difference' in r['coverage_holds']
    assert r['debit_credit_control']['coincide_aritmetica'] and r['declared_deduction_control']['matches']
    assert r['deduction_comparison']['historical_match'] and not r['deduction_comparison']['future_deductions_ready']
    pos=r['reported_position_arithmetic'];assert pos['matches_reported'] and pos['technical_favor']==Decimal('66895.50') and pos['free_favor']==Decimal('63.25')
    assert pos['gross_prior_free']==pos['prior_uses']=='not_verified' and pos['state']=='reported_values_only'
    assert before=={f.name:sha256(f.read_bytes()).hexdigest() for parent in (p,s) for f in parent.iterdir()}
    out=json.dumps(r,default=str);assert OWNER not in out and '9999999990' not in out and 'DEMO-' not in out and 'sha256' not in out


@pytest.mark.parametrize('mutation',['wrong_scope','period','future_cutoff','before_filed','missing_role','dup_digest','traversal','wrong_pin','private_mode','symlink','hardlink','changed_file','duplicate_key','source_dir_mode','fixture_default'])
def test_docket_errors_hold_without_partial_values(tmp_path,monkeypatch,mutation):
    p,s,m,files,save=setup_case(tmp_path,monkeypatch)
    if mutation=='wrong_scope':m['scope_sha256']='b'*64
    elif mutation=='period':m['period']='2026-11'
    elif mutation=='future_cutoff':m['observed_on']='2027-01-25'
    elif mutation=='before_filed':m['observed_on']='2027-01-14'
    elif mutation=='missing_role':del m['files']['source_ret']
    elif mutation=='dup_digest':m['files']['source_ret']['sha256']=m['files']['source_perc']['sha256']
    elif mutation=='traversal':m['files']['source_ret']['name']='../source_ret.xlsx'
    elif mutation=='wrong_pin':m['files']['source_ret']['sha256']='a'*64
    elif mutation=='private_mode':(s/m['files']['source_ret']['name']).chmod(0o644)
    elif mutation in ('symlink','hardlink'):
        target=s/m['files']['source_ret']['name'];other=s/'other.xlsx';target.rename(other)
        if mutation=='symlink':target.symlink_to(other)
        else:os.link(other,target)
    elif mutation=='changed_file':(s/m['files']['source_ret']['name']).write_bytes(b'changed')
    elif mutation=='duplicate_key':
        raw=json.dumps(m).encode().replace(b'{"format"',b'{"period":"2026-12","format"',1)
        r=review_historical_packet(p,s,raw,today=TODAY);held(r);assert r['disposition']=='source_or_scope_unverified';return
    elif mutation=='source_dir_mode':s.chmod(0o755)
    elif mutation=='fixture_default':monkeypatch.setattr('am_hub_fiscal_iva_historical_replay.decode_scope',decode_scope)
    r=run(p,s,m);held(r);assert r['disposition']=='source_or_scope_unverified' and 'reported_position_arithmetic' not in r and 'source_comparison' not in r


def test_deductions_difference_or_unmatched_blocks_position_without_default_zero(tmp_path,monkeypatch):
    p,s,m,files,save=setup_case(tmp_path,monkeypatch)
    d,a=pair('58,26','63,26');save('ddjj',d);save('acuse',a)
    r=run(p,s,m);held(r);assert r['declared_deduction_control']=={'matches':False,'difference':Decimal('0.01')}
    assert 'reported_position_arithmetic' not in r
    save('applied_ret',files['applied_ret'].replace(b'10.25',b'10.26'))
    r=run(p,s,m);held(r);assert not r['deduction_comparison']['historical_match'] and 'reported_position_arithmetic' not in r


def test_cli_replay_dispatch_reads_only_stdin_and_rejects_mixed_modes(monkeypatch,capsys):
    import sys
    from io import TextIOWrapper
    from scripts import fiscal_supervised_intake as cli
    called=[]
    def review(private,source,raw):
        called.append((str(private),str(source),raw));return {'mode':'HISTORICAL_REPLAY_ONLY','calculation':'HOLD'}
    monkeypatch.setattr('am_hub_fiscal_iva_historical_replay.review_historical_packet',review)
    monkeypatch.setattr(sys,'argv',['fiscal_supervised_intake','--private-dir','/case','--iva-historical-replay','--replay-source-dir','/source'])
    monkeypatch.setattr(sys,'stdin',TextIOWrapper(BytesIO(b'{"example":"DEMO"}')))
    cli.main();assert json.loads(capsys.readouterr().out)=={'mode':'HISTORICAL_REPLAY_ONLY','calculation':'HOLD'}
    assert called==[('/case','/source',b'{"example":"DEMO"}')]
    monkeypatch.setattr(sys,'argv',['fiscal_supervised_intake','--private-dir','/case','--iva-historical-replay','--replay-source-dir','/source','--notice-review-at','2027-01-24'])
    with pytest.raises(SystemExit):cli.main()
    monkeypatch.setattr(sys,'argv',['fiscal_supervised_intake','--private-dir','/case','--replay-source-dir','/source'])
    with pytest.raises(SystemExit):cli.main()
    assert len(called)==1
