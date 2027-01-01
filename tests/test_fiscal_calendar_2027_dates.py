"""Exact public dates reviewed 2027-01-01; no automatic future extrapolation."""
from collections import Counter
from am_hub_tax_calendar import load_calendar, encode_metadata, resolve, shift_period
from am_hub_fiscal_calendar_publications import _expand
from fiscal_calendar_legacy_fixture import legacy_calendar

AGIP = ('2027-02-15 2027-02-16 2027-02-17 2027-02-18',
        '2027-03-15 2027-03-16 2027-03-17 2027-03-18',
        '2027-04-15 2027-04-16 2027-04-19 2027-04-20',
        '2027-05-14 2027-05-17 2027-05-18 2027-05-19',
        '2027-06-15 2027-06-16 2027-06-17 2027-06-18',
        '2027-07-15 2027-07-16 2027-07-19 2027-07-20',
        '2027-08-17 2027-08-18 2027-08-19 2027-08-20',
        '2027-09-15 2027-09-16 2027-09-17 2027-09-20',
        '2027-10-15 2027-10-18 2027-10-19 2027-10-20',
        '2027-11-16 2027-11-17 2027-11-18 2027-11-19',
        '2027-12-15 2027-12-16 2027-12-17 2027-12-20',
        '2028-01-18 2028-01-19 2028-01-20 2028-01-21')
# Each actual anonymous official month: 5 ordinary IVA CUIT groups,
# 3 ordinary Autónomos groups, one current monthly Monotributo quota.
ARCA = {
    "2027-02": ('18', '19', '22', '23', '24', '05', '10', '11', '22'),
    "2027-03": ('18', '19', '22', '23', '29', '05', '08', '09', '22'),
    "2027-04": ('19', '20', '21', '22', '23', '05', '06', '07', '20'),
    "2027-05": ('18', '19', '20', '21', '24', '05', '06', '07', '20'),
    "2027-06": ('18', '22', '23', '24', '25', '07', '08', '09', '22'),
    "2027-07": ('19', '20', '21', '22', '23', '05', '06', '07', '20'),
    "2027-08": ('18', '19', '20', '23', '24', '05', '06', '09', '20'),
    "2027-09": ('20', '21', '22', '23', '24', '06', '07', '08', '20'),
    "2027-10": ('18', '19', '20', '21', '22', '05', '06', '07', '20'),
    "2027-11": ('18', '19', '22', '23', '24', '05', '08', '09', '22'),
    "2027-12": ('20', '21', '22', '23', '24', '06', '07', '09', '20'),
}


def deadline(tax, obligation, jurisdiction, period, digit):
    return resolve({'id_externo':encode_metadata(dict(impuesto=tax,obligacion=obligation,
        jurisdiccion=jurisdiction,periodo=period,terminacion=digit))})


def test_append_only_and_all_exact_source_date_pairs():
    rows=load_calendar();base=legacy_calendar(); assert rows[:140]==base and len(rows)==287
    prior,actual=_expand(base),_expand(rows)
    assert len(prior)==378 and len(actual)==828 and all(actual[k]==v for k,v in prior.items())
    new={k:v for k,v in actual.items() if k not in prior}; assert len(new)==450
    assert Counter(r["source_id"] for r in new.values())=={'agip':120,'arca_agenda':330}
    expected={}
    for period,dates in enumerate(AGIP,1):
        for ds,due in zip(((0,1,2),(3,4,5),(6,7),(8,9)),dates.split()):
            for digit in ds:expected[('IIBB','MENSUAL','CABA',f'2027-{period:02d}',digit)]=due
    for dm,dates in ARCA.items():
        groups=[('IVA',tuple(range(n,n+2))) for n in range(0,10,2)]+[
            ('AUTONOMOS',tuple(range(4))),('AUTONOMOS',(4,5,6)),('AUTONOMOS',(7,8,9)),
            ('MONOTRIBUTO',tuple(range(10)))]
        for (tax,ds),d in zip(groups,dates):
            period=dm if tax=='MONOTRIBUTO' else shift_period(dm,-1)
            for digit in ds:expected[(tax,'MENSUAL','NACIONAL',period,digit)]=dm+'-'+d
    assert {k:r['vencimiento'] for k,r in new.items()}==expected
    for key,due in expected.items():
        result=deadline(*key)
        assert result['fecha']==due and result['contexto']['estado']=='verificado'
        assert new[key]['verificado_el']=='2027-01-01'
        assert new[key]['evidence_sha256'] and new[key]['publication_sha256']
        assert new[key]['fuente'].startswith('https://www.agip.gob.ar/filemanager/source/') if key[2]=='CABA' else new[key]['fuente']=='https://seti.afip.gob.ar/av/viewVencimientos.do'


def test_unknown_dates_remain_hold_no_inference_or_future_annual_or_feria():
    for tax,obligation,jurisdiction,period in (('IVA','MENSUAL','NACIONAL','2027-12'),
        ('AUTONOMOS','MENSUAL','NACIONAL','2027-12'),('MONOTRIBUTO','MENSUAL','NACIONAL','2028-01'),
        ('MONOTRIBUTO','RECATEGORIZACION','NACIONAL','2027-H1'),('IIBB','MENSUAL','BUENOS AIRES','2027-01')):
        result=deadline(tax,obligation,jurisdiction,period,8)
        assert result['fecha']=='' and result['motivo']=='Calendario oficial no disponible'
