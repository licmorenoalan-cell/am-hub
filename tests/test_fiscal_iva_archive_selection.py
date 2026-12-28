"""Archived exact-name composition, no real portal, mail or tax actions."""
import copy
import json
import pytest
from scripts import fiscal_review_iva_one_card as cli
from am_hub_fiscal_iva_archive_selection import FORMAT, assemble_archive_selection
from test_fiscal_iva_capture_selection import names, run, snapshot, NAME
from test_fiscal_iva_documentary_lifecycle import fixture, archive
from test_fiscal_iva_typed_technical import save, TODAY, pin
from test_fiscal_iva_one_card_cli import safe

ARCHIVE_NAME="synthetic-archive-selection.json"


def select(f, a):
    d,o=a
    ar=copy.deepcopy(o)
    ar['format']=FORMAT
    ar['files']={k:v['name'] for k,v in o['files'].items()}
    if ar['mail']:
        for k in ('file','folder_review'):
            ar['mail'][k]=o['mail'][k]['name']
    save(f[0],ARCHIVE_NAME,ar)
    return ar


@pytest.mark.parametrize('mail',[None,'sent','drafts'])
def test_already_filed_archive_selection_matches_legacy_without_writes(tmp_path,monkeypatch,mail):
    f=fixture(tmp_path,monkeypatch)
    names(f,monkeypatch,status='already_filed')
    d,o=archive(f,mail=mail)
    select(f,(d,o))
    save(f[0],'legacy.json',o)
    before=snapshot(tmp_path)
    r=run(f,source=False,recurrence=None,archive_dir=d,archive_name=ARCHIVE_NAME)
    legacy=run(f,source=False,recurrence=None,archive_dir=d,archive_name='legacy.json')
    safe(r);safe(legacy)
    assert r==legacy, (r,legacy)
    assert r['checkpoint']=='archived_documentary_only' and r['archived_original_pair_matched']
    assert r['archived_payment_receipt_matched'] and r['archived_vep_observed']
    assert not any(x in str(r) for x in (ARCHIVE_NAME,'ddjj.pdf','message.eml',str(d),o['scope_sha256']))
    assert snapshot(tmp_path)==before


@pytest.mark.parametrize('status',['unfiled_observed','uncertain'])
def test_unfiled_or_uncertain_never_opens_archive(tmp_path,monkeypatch,status):
    f=fixture(tmp_path,monkeypatch);names(f,monkeypatch,status=status)
    d,o=archive(f,mail='sent');select(f,(d,o))
    def forbidden(*a,**k):
        raise AssertionError('archive path must not be entered')
    monkeypatch.setattr(cli,'assemble_archive_selection',forbidden)
    r=run(f,source=status=='unfiled_observed',archive_dir=d,archive_name=ARCHIVE_NAME)
    safe(r)
    assert r['checkpoint']==('contradictory_archive' if status=='unfiled_observed' else 'uncertain')


@pytest.mark.parametrize('bad',['duplicate','samebytes','scope','date','missing','role','extension','private_alias','mail_wrong'])
def test_bad_selection_or_archive_held(tmp_path,monkeypatch,bad):
    f=fixture(tmp_path,monkeypatch);names(f,monkeypatch,status='already_filed')
    d,o=archive(f,mail='sent');ar=select(f,(d,o))
    if bad=='duplicate':ar['files']['acuse']=ar['files']['ddjj']
    elif bad=='samebytes':save(d,'copy.pdf',(d/ar['files']['ddjj']).read_bytes());ar['files']['acuse']='copy.pdf'
    elif bad=='scope':ar['scope_sha256']='0'*64
    elif bad=='date':ar['observed_on']='2027-01-05'
    elif bad=='missing':ar['files']['acuse']='missing.pdf'
    elif bad=='role':ar['files']['other']='unrelated.pdf'
    elif bad=='extension':ar['files']['ddjj']='other.txt'
    elif bad=='private_alias':
        save(d,'alias.pdf',(f[0]/NAME).read_bytes());ar['files']['ddjj']='alias.pdf'
    elif bad=='mail_wrong':ar['mail']['recipient']='other@example.test'
    save(f[0],ARCHIVE_NAME,ar)
    before=snapshot(tmp_path)
    r=run(f,source=False,recurrence=None,archive_dir=d,archive_name=ARCHIVE_NAME)
    safe(r)
    assert r['checkpoint']!='archived_documentary_only',r
    assert not r.get('archived_original_pair_matched')
    assert snapshot(tmp_path)==before


def test_modified_archive_during_final_readback_returns_hold(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);names(f,monkeypatch,status='already_filed')
    d,o=archive(f);select(f,(d,o))
    original=cli.review_documentary_lifecycle
    def modified(*a,**k):
        r=original(*a,**k)
        save(d,'ddjj.pdf',b'changed after review')
        return r
    monkeypatch.setattr(cli,'review_documentary_lifecycle',modified)
    r=run(f,source=False,recurrence=None,archive_dir=d,archive_name=ARCHIVE_NAME)
    safe(r)
    assert r['checkpoint']=='input_recheck' and not r.get('archived_original_pair_matched')


def test_archive_selection_exact_optional_sct(tmp_path,monkeypatch):
    from test_fiscal_iva_documentary_lifecycle import archive_credit_sct
    f=fixture(tmp_path,monkeypatch);names(f,monkeypatch,status='already_filed')
    d,o=archive_credit_sct(f);select(f,(d,o))
    r=run(f,source=False,recurrence=None,archive_dir=d,archive_name=ARCHIVE_NAME)
    safe(r)
    assert r['archived_sct_context_matched'] and r['archived_declared_position']=='reported_credit',r


def test_archive_sct_mutation_after_lifecycle_returns_hold(tmp_path,monkeypatch):
    from test_fiscal_iva_documentary_lifecycle import archive_credit_sct
    f=fixture(tmp_path,monkeypatch);names(f,monkeypatch,status='already_filed')
    d,o=archive_credit_sct(f);select(f,(d,o))
    original=cli.review_documentary_lifecycle
    def modified(*args,**kwargs):
        reviewed=original(*args,**kwargs)
        assert reviewed.get('archived_sct_context_matched') is True
        save(d,'sct_movement.pdf',b'SYNTHETIC mutation')
        return reviewed
    monkeypatch.setattr(cli,'review_documentary_lifecycle',modified)
    r=run(f,source=False,recurrence=None,archive_dir=d,archive_name=ARCHIVE_NAME)
    safe(r);assert r['checkpoint']=='input_recheck' and not r.get('archived_sct_context_matched'),r
