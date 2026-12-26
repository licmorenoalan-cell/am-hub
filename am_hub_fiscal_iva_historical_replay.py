"""Unified private historical IVA packet review. No present-day eligibility or writes."""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import os
import re
import stat

from am_hub_fiscal import calcular_iva
from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_documentary_replay import compare_declared_totals
from am_hub_fiscal_iva_deduction_replay import review_historical_deductions
from am_hub_fiscal_iva_local_check import normalized, field
from am_hub_fiscal_supervised_intake import decode_scope

FORMAT='AMHUB-IVA-HISTORICAL-REPLAY-1'
SOURCE_ROLES=('ventas_libro','compras_libro','ventas_raw','compras_raw')
DEDUCTION_ROLES=('source_ret','source_perc','applied_ret','applied_perc')
PAIR=('ddjj','acuse')
SCT_MOVEMENT='sct_movement'
ROLES=SOURCE_ROLES+DEDUCTION_ROLES+PAIR
MAX_BYTES=10_000_000


def _require(ok):
    if not ok:raise ValueError('Expediente histórico no verificable.')


def read_private(folder, name, *, limit=MAX_BYTES):
    """One private regular file, no traversal/symlink/device/hardlink."""
    folder=Path(folder)
    _require(folder.is_absolute() and folder.resolve()==folder and type(name) is str and
             0<len(name)<=255 and Path(name).name==name and name not in ('.','..') and
             '\\' not in name and not any(ord(ch)<32 or ord(ch)==127 for ch in name))
    fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        metadata=os.fstat(fd)
        _require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid==os.getuid() and not metadata.st_mode&0o077)
        item=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        with os.fdopen(item,'rb') as stream:
            before=os.fstat(stream.fileno())
            _require(stat.S_ISREG(before.st_mode) and before.st_uid==os.getuid() and not before.st_mode&0o077
                     and before.st_nlink==1 and 0<before.st_size<=limit)
            raw=stream.read(limit+1);after=os.fstat(stream.fileno())
            _require(len(raw)==before.st_size==after.st_size and before.st_mtime_ns==after.st_mtime_ns and
                     before.st_ctime_ns==after.st_ctime_ns and before.st_ino==after.st_ino)
            return raw
    finally:os.close(fd)


def _digest(raw):return sha256(raw).hexdigest()


def _sha(value):return type(value) is str and re.fullmatch(r'[0-9a-f]{64}',value) is not None


def _manifest(raw, *, today):
    _require(type(raw) is bytes and 0<len(raw)<=65536)
    obj=read_unique_json(raw)
    _require(type(obj) is dict and set(obj)=={'format','scope_sha256','period','observed_on','files'} and
             obj['format']==FORMAT and _sha(obj['scope_sha256']) and type(obj['period']) is str and
             re.fullmatch(r'20[0-9]{2}-(0[1-9]|1[0-2])',obj['period']) and type(obj['observed_on']) is str)
    observed=date.fromisoformat(obj['observed_on'])
    _require(observed.isoformat()==obj['observed_on'] and observed<=today and obj['period']<observed.isoformat()[:7])
    files=obj['files'];_require(type(files) is dict and set(files) in (set(ROLES),set(ROLES)|{SCT_MOVEMENT}))
    by_ext={'ventas_libro':'.xlsx','compras_libro':'.xlsx','ventas_raw':'.zip','compras_raw':'.zip',
            'source_ret':'.xlsx','source_perc':'.xlsx','applied_ret':'.csv','applied_perc':'.csv','ddjj':'.pdf','acuse':'.pdf',SCT_MOVEMENT:'.pdf'}
    for role,spec in files.items():
        _require(type(spec) is dict and set(spec)=={'name','sha256'} and type(spec['name']) is str and
                 spec['name'].lower().endswith(by_ext[role]) and _sha(spec['sha256']))
    _require(len({spec['sha256'] for spec in files.values()})==len(files) and obj['scope_sha256'] not in {spec['sha256'] for spec in files.values()})
    _require(len({spec['name'].casefold() for spec in files.values()})==len(files))
    return obj,observed


def _filed_on(receipt):
    from pypdf import PdfReader
    pdf=PdfReader(BytesIO(receipt));_require(not pdf.is_encrypted and 1<=len(pdf.pages)<=8)
    text=normalized('\n'.join(page.extract_text(extraction_mode='layout') or '' for page in pdf.pages))
    filed=field(r'^[ \t]*fecha (?:de )?presentacion[ \t]*:[ \t]*([0-9]{4}-[0-9]{2}-[0-9]{2})(?:[ \t]+(?:hora[ \t]*:[ \t]*)?[0-9]{2}:[0-9]{2}:[0-9]{2})?[ \t]*$',text)
    return date.fromisoformat(filed)


def _declared(detail):
    """Extract the exact expanded panel after the existing pair validator."""
    from pypdf import PdfReader
    pdf=PdfReader(BytesIO(detail));_require(not pdf.is_encrypted and 1<=len(pdf.pages)<=8)
    text=normalized('\n'.join(page.extract_text(extraction_mode='layout') or '' for page in pdf.pages))
    def cash(label):
        value=field(r'^[ \t]*'+label+r'[ \t]*\$[ \t]*((?:0|[1-9][0-9]{0,15}|[1-9][0-9]{0,2}(?:\.[0-9]{3})+),[0-9]{2})[ \t]*$',text)
        return Decimal(value.replace('.','').replace(',','.'))
    labels={
        'debito':'total del debito fiscal del periodo','credito':'total del credito fiscal del periodo',
        'tecnico_anterior':'saldo tecnico a favor del contribuyente del periodo anterior',
        'libre_anterior_neto':'saldo a favor de libre disponibilidad del periodo anterior neto de usos',
        'deducciones':'total de retenciones, percepciones y pagos a cuenta neto de restituciones',
    }
    values={role:cash(label) for role,label in labels.items()}
    # The exact existing compare() has already verified the technical/final
    # panels, including repeated identical technical rows where applicable.
    tech=values['debito']-values['credito']-values['tecnico_anterior']
    values['tecnico_favor']=max(-tech,Decimal(0))
    payable=bool(re.search(r'^[ \t]*saldo de impuesto a favor de arca\b',text,re.M))
    is_credit=bool(re.search(r'^[ \t]*saldo de libre disponibilidad a favor del contribuyente del periodo\b',text,re.M))
    _require(payable!=is_credit)
    values['saldo_pagar']=cash('saldo de impuesto a favor de arca') if payable else Decimal(0)
    values['libre_favor']=cash('saldo de libre disponibilidad a favor del contribuyente del periodo') if is_credit else Decimal(0)
    return values


def _flags():return dict(calculation='HOLD',presentacion_allowed=False,import_allowed=False,vep_allowed=False,
                         draft_allowed=False,payment_allowed=False,external_actions=0)


def review_historical_packet(private_dir,source_dir,manifest_bytes,*,today=None):
    """Read a one-case approved local docket; pins bind bytes, not authority.

    No output file, login, portal, DB, source auth, current deduction eligibility
    or future-period approval. All values returned are aggregate historical
    observations, not source identities or record values.
    """
    if today is None:today=datetime.now(TZ).date()
    result=dict(mode='HISTORICAL_REPLAY_ONLY',disposition='source_or_scope_unverified',**_flags())
    try:
        _require(type(today) is date)
        manifest,observed=_manifest(manifest_bytes,today=today)
        scope_bytes=read_private(private_dir,'alcance.json',limit=65536)
        _require(_digest(scope_bytes)==manifest['scope_sha256'])
        case,_=decode_scope(scope_bytes)
        _require(case.route==('IVA','NACIONAL') and case.sequence=='original' and case.period==manifest['period'])
        files={}
        for role,spec in manifest['files'].items():
            folder=private_dir if role in PAIR+(SCT_MOVEMENT,) else source_dir
            raw=read_private(folder,spec['name'])
            _require(_digest(raw)==spec['sha256'])
            files[role]=raw
        pair=compare_declared_totals(case=case,files={k:files[k] for k in SOURCE_ROLES},ddjj=files['ddjj'],receipt=files['acuse'])
        _require(pair.get('declared_pair_matched') is True)
        filed_on=_filed_on(files['acuse'])
        _require(case.period<filed_on.isoformat()[:7] and filed_on<=observed)
        ded=review_historical_deductions({k:files[k] for k in DEDUCTION_ROLES},
              {k:manifest['files'][k]['sha256'] for k in DEDUCTION_ROLES},period=case.period,observed_on=observed)
        exported=pair['exported']['reconciliation']
        result.update(disposition='historical_documentary_comparison',scope='archived_projection_only',
                      source_provenance='external_operator_review_required',file_integrity='pinned_match',
                      filed_pair_match=True,source_comparison=exported,deduction_comparison=ded,
                      debit_credit_control=pair['declared_control'],
                      coverage_holds=['source_owner_authority_not_proven','computability_not_proven','prior_balances_and_uses_not_independently_verified',
                                      'current_source_not_proven'])
        if any(not v['exact_inventory_match'] for v in exported.values()):result['coverage_holds'].append('source_inventory_difference')
        if any(not v['raw_components_reconciled'] for v in exported.values()):result['coverage_holds'].append('raw_component_residual')
        if not pair['declared_control']['coincide_aritmetica']:result['coverage_holds'].append('debit_credit_arithmetic_difference')
        values=_declared(files['ddjj'])
        # Optional actual SCT movement is documentary corroboration of
        # filing-recorded figures only. It cannot promote current balance
        # availability or override any of the existing verification holds.
        sct=None
        if SCT_MOVEMENT in files:
            from am_hub_fiscal_iva_sct_movement import review_sct_filed_movement
            sct=review_sct_filed_movement(files[SCT_MOVEMENT],files['ddjj'],files['acuse'],
                owner=case.cuit,period=case.period,expected_reference=case.reference,observed_on=observed,today=today,
                pins={k:manifest['files'][k]['sha256'] for k in (SCT_MOVEMENT,)+PAIR})
            result['sct_movement_corroboration']=sct
            if not sct['contextual_corroboration']:
                result['coverage_holds'].append('sct_movement_context_or_rubric_conflict')
            elif ded.get('historical_match') is True:
                signed_match=(ded['ret']['gross']+ded['perc']['gross']==sct['gross_ret_perc']
                              and ded['ret']['restitution']+ded['perc']['restitution']==sct['reported_restitutions']
                              and sct['reported_payments_on_account']==Decimal(0)
                              and ded['total_net']==sct['deductions_net'])
                result['sct_deduction_gross_restitution_control']={'matches':signed_match}
                if not signed_match:result['coverage_holds'].append('sct_deduction_gross_or_restitution_conflict')
        if ded.get('historical_match') is not True:
            result['coverage_holds'].append('deductions_unmatched');return result
        matched_ded=ded['total_net']==values['deducciones']
        result['declared_deduction_control']=dict(matches=matched_ded,difference=values['deducciones']-ded['total_net'])
        if not matched_ded:
            result['coverage_holds'].append('declared_deduction_difference');return result
        if not pair['declared_control']['coincide_aritmetica']:return result
        # Arithmetic reconstruction of the *reported* historical values,
        # including the declared free balance already net of prior uses. No
        # missing gross/use amount is reconstructed or deemed zero. The
        # maximal application is a math step, not observed payment/compensation.
        debit,credit=values['debito'],values['credito'];technical=values['tecnico_anterior'];free=values['libre_anterior_neto']
        requested=max(debit-credit-technical,Decimal(0))
        calc=calcular_iva(debito=debit,credito=credit,saldo_tecnico_anterior=technical,saldo_libre_anterior=free,
                          percepciones_retenciones=ded['total_net'],ajustes=Decimal(0),uso_libre_disponibilidad=requested)
        actual=(calc['saldo_tecnico_favor'],calc['saldo_libre_favor'],calc['saldo_pagar'])
        expected=(values['tecnico_favor'],values['libre_favor'],values['saldo_pagar'])
        result['reported_position_arithmetic']={'state':'reported_values_only','prior_technical_reported':technical,
            'prior_free_net_reported':free,'gross_prior_free':'not_verified','prior_uses':'not_verified',
            'mathematical_application_only':calc['uso_libre_disponibilidad'],'technical_favor':actual[0],
            'free_favor':actual[1],'payable':actual[2],'matches_reported':actual==expected}
        if sct and sct['contextual_corroboration']:
            result['reported_position_arithmetic'].update(
                gross_prior_free_reported_sct=sct['gross_prior_free'],prior_uses_reported_sct=sct['prior_uses'],
                sct_recorded_contextual_only=True)
        if actual!=expected:result['coverage_holds'].append('declared_position_difference')
        return result
    except Exception:
        # Do not emit raw provider/OS/parser errors or partial monetary values.
        return dict(mode='HISTORICAL_REPLAY_ONLY',disposition='source_or_scope_unverified',**_flags())
