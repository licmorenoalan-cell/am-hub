"""Entrypoint regression with synthetic independently scoped local evidence."""
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import fiscal_review_iva_queue as queue
from scripts import fiscal_review_iva_one_card as one
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope, SCOPE_NAME
from am_hub_fiscal_operator_scope import card_revision
from test_fiscal_iva_one_card_cli import fixture, packet, triage_fixture
from test_fiscal_iva_typed_technical import encode, pin, TODAY, OWNER, OTHER, CLIENT, FICHA
from test_fiscal_iva_historical_replay import plan, agenda_revision


def manifest(rows, *, today=TODAY, period='2026-12'):
    return encode(dict(format=queue.FORMAT, reviewed_on=today.isoformat(), period=period, cases=rows))


def row(f):
    return dict(case_dir=str(f[0]), source_dir=str(f[1]), policy_dir=str(f[2]), scope_sha256=pin((f[0]/SCOPE_NAME).read_bytes()))


def fixture_scope(monkeypatch):
    monkeypatch.setattr(queue, 'decode_prefiling_scope', lambda raw: decode_prefiling_scope(raw, fixture=True))


def independent_incomplete(tmp_path, f, *, owner=OTHER):
    d=tmp_path.resolve();d.mkdir(mode=0o700)
    sc=json.loads((f[0]/SCOPE_NAME).read_bytes())
    client='DEMO-QUEUE-2'; profile='DEMO-QUEUE-FICHA2'; card='DEMO-QUEUE-CARD2'
    sc.update(client=client,profile=profile,card=card,cuit=owner)
    sc['clients'][0].update(cliente=client,id=client)
    sc['profiles'][0].update(cliente=client,id=profile,cuit=owner)
    sc['cards'][0].update(cliente=client,id=card)
    # Canonical fixture-only planning, not a forged production authority.
    mapped,blocked=plan(client,profile,[card],sc['clients'],sc['profiles'],sc['cards'],_fixture=True)
    assert not blocked and len(mapped)==1
    sc['cards'][0]['fecha_limite']=mapped[0]['due'].isoformat()
    sc['reviewed_card_revision']=card_revision(sc['cards'][0])
    sc['reviewed_agenda_revision']=agenda_revision(dict(card=card,tax='IVA',jurisdiction='NACIONAL',period=sc['period'],
        legal_due=mapped[0]['due'].isoformat(),legal_source=mapped[0]['source']))
    raw=encode(sc); p=d/SCOPE_NAME;p.write_bytes(raw);p.chmod(0o600)
    assert decode_prefiling_scope(raw,fixture=True).owner==owner
    return dict(case_dir=str(d),policy_dir=str(d),scope_sha256=pin(raw))


def invoke(raw, monkeypatch,capsys):
    original=queue.review_queue
    monkeypatch.setattr(queue,'review_queue',lambda data:original(data,today=TODAY))
    monkeypatch.setattr(queue.sys,'stdin',SimpleNamespace(buffer=BytesIO(raw)))
    assert queue.main([])==2
    out=capsys.readouterr();assert not out.err
    for secret in (OWNER,OTHER,CLIENT,FICHA,'DEMO-','SYNTHETIC','scope_sha256','/private/','31.50','57.75'):
        assert secret not in out.out
    result=json.loads(out.out);assert result['disposition']=='HOLD' and not result['writer_enabled']
    assert result['external_actions']==0 and not result['calculation_authorized']
    return result


def test_cli_independent_scope_incomplete_and_complete_continue(tmp_path,monkeypatch,capsys):
    f,h,_=triage_fixture(tmp_path,monkeypatch);packet(f);fixture_scope(monkeypatch)
    complete=dict(row(f),history_dir=str(h))
    incomplete=independent_incomplete(tmp_path/'second',f)
    invalid=dict(complete,scope_sha256='a'*64)
    before={str(p):pin(p.read_bytes()) for p in tmp_path.rglob('*') if p.is_file()}
    r=invoke(manifest([invalid,incomplete,complete]),monkeypatch,capsys)
    assert [x['status'] for x in r['rows']]==['invalid_or_unavailable_exact_scope','reviewed_documentary_hold','reviewed_documentary_hold']
    assert r['rows'][1]['review']['checkpoint']=='packet'
    assert r['rows'][1]['documentary_status']=='pending_documentary_capture_or_review'
    assert r['rows'][2]['documentary_status']=='technical_candidates_reviewed_independent_controls_pending'
    final=r['rows'][2]['review'];assert final['checkpoint']=='technical_complete' and final['technical_candidates_documentary_only']
    assert final['current_triage_checkpoint']=='documentary_triage' and final['current_triage_documentary_only']
    assert before=={str(p):pin(p.read_bytes()) for p in tmp_path.rglob('*') if p.is_file()}


@pytest.mark.parametrize('same_pin',[True,False])
def test_duplicate_all_occurrences_held_before_review(tmp_path,monkeypatch,capsys,same_pin):
    f=fixture(tmp_path,monkeypatch);packet(f);fixture_scope(monkeypatch)
    first=row(f); duplicate=first if same_pin else independent_incomplete(tmp_path/'dup',f,owner=OWNER)
    monkeypatch.setattr(queue,'review_one_card',lambda **kw:pytest.fail('duplicate not read'))
    out=invoke(manifest([first,duplicate]),monkeypatch,capsys)
    assert [x['status'] for x in out['rows']]==['duplicate_scope_or_owner_period']*2


def test_unexpected_error_suppressed_other_case_continues(tmp_path,monkeypatch,capsys):
    f=fixture(tmp_path,monkeypatch);packet(f);fixture_scope(monkeypatch)
    first=independent_incomplete(tmp_path/'second',f)
    second=row(f); original=queue.review_one_card
    def fail_then_continue(**kw):
        if kw['case_dir']==Path(first['case_dir']):
            print('SYNTHETIC confidential path')
            raise RuntimeError('SYNTHETIC private evidence')
        return original(**kw)
    monkeypatch.setattr(queue,'review_one_card',fail_then_continue)
    out=invoke(manifest([first,second]),monkeypatch,capsys)
    assert out['rows'][0]['status']=='review_failed_closed'
    assert out['rows'][1]['review']['checkpoint']=='technical_complete'


@pytest.mark.parametrize('raw',[b'{"format":"A","format":"B"}',manifest([],period='2027-01'),manifest([{}],today=TODAY.replace(day=3))])
def test_bad_manifest_rejected_without_discovery(raw,monkeypatch,capsys):
    monkeypatch.setattr(queue,'_descriptor',lambda *a:pytest.fail('invalid manifest must not read'))
    out=invoke(raw,monkeypatch,capsys)
    assert out['status']=='invalid_or_stale_manifest' and out['rows']==[]


def test_exact_scope_pin_passed_into_existing_reviewer(tmp_path,monkeypatch):
    f=fixture(tmp_path,monkeypatch);packet(f)
    assert one.review_one_card(f[0],source_dir=f[1],policy_dir=f[2],today=TODAY,
        expected_scope_sha256='a'*64)['checkpoint']=='scope'


def test_scope_mutation_after_review_discards_checkpoint(tmp_path,monkeypatch,capsys):
    f=fixture(tmp_path,monkeypatch);packet(f);fixture_scope(monkeypatch)
    original=queue.review_one_card
    def mutate(**kw):
        report=original(**kw)
        assert report['checkpoint']=='technical_complete'
        (f[0]/SCOPE_NAME).write_bytes(b'{"mutated":true}')
        return report
    monkeypatch.setattr(queue,'review_one_card',mutate)
    out=invoke(manifest([row(f)]),monkeypatch,capsys)
    assert out['rows']==[dict(slot=1,status='scope_changed_during_review',disposition='HOLD',external_actions=0)]


def test_duplicate_pin_with_invalid_descriptor_blocks_valid_copy(tmp_path,monkeypatch,capsys):
    f=fixture(tmp_path,monkeypatch);packet(f);fixture_scope(monkeypatch)
    valid=row(f);invalid=dict(valid,case_dir=str(tmp_path/'absent'))
    monkeypatch.setattr(queue,'review_one_card',lambda **kw:pytest.fail('duplicate pin must not be reviewed'))
    out=invoke(manifest([valid,invalid]),monkeypatch,capsys)
    assert [x['status'] for x in out['rows']]==['duplicate_scope_or_owner_period','invalid_or_unavailable_exact_scope']
