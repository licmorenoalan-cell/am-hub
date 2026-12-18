from datetime import datetime, timezone
from uuid import uuid4
import pytest
from sqlalchemy import create_engine
from am_hub_editorial import Access, Editorial, META
from am_hub_editorial_tracking_resources import list_tracking, save_tracking, share_tracking
from am_hub_weekly_requests import first_week, week_label, submit_weekly, own_requests, review_cards

@pytest.fixture
def repos(tmp_path, monkeypatch):
    monkeypatch.setattr('am_hub_weekly_requests.now', lambda: datetime(2026,12,18,12,tzinfo=timezone.utc))
    db = create_engine('sqlite:///' + str(tmp_path/'synthetic.db'))
    META.create_all(db)
    def client(actor, tenant):
        r=Editorial(db, Access(actor,'cliente',(tenant,)),tenant)
        r.tracking_actor_check=lambda: True
        return r
    return client('A','QA'), client('B','QA'), client('C','Other'), Editorial(db,Access('Team','staff',('QA',)),'QA')


def test_week_boundaries():
    assert first_week(datetime(2026,12,18,12,tzinfo=timezone.utc)).isoformat() == '2026-12-28'
    assert week_label('2026-12-28') == '28/12/2026 – 03/01/2027 (ART)'
    assert first_week(datetime(2026,12,21,2,59,tzinfo=timezone.utc)).isoformat() == '2026-12-28'
    assert first_week(datetime(2026,12,21,3,tzinfo=timezone.utc)).isoformat() == '2027-01-04'


def test_persistence_retry_own_scope_and_team_management(repos):
    a,b,c,staff=repos
    token=str(uuid4())
    ident=submit_weekly(a,'2026-12-28','Novedad interna','Una novedad ficticia',token)
    assert submit_weekly(a,'2026-12-28','Novedad interna','Una novedad ficticia',token)==ident
    assert len(own_requests(a))==1 and own_requests(b)==own_requests(c)==[]
    assert list_tracking(c)==[] and a.pieces()==[]
    fresh=Editorial(a.engine, a.access, a.client);fresh.tracking_actor_check=lambda:True
    assert own_requests(fresh)[0]['content_request']['detail']=='Una novedad ficticia'
    row=list_tracking(staff)[0]
    save_tracking(staff,row['title'],'En curso',None,'En evaluación','','','',ident=ident,expected=row['revision'])
    share_tracking(staff,ident,2)
    assert own_requests(a)[0]['state']=='En curso'
    assert own_requests(a)[0]['content_request']['week']=='2026-12-28'
    with pytest.raises(ValueError):
        submit_weekly(a,'2026-12-28','Otra','Distinto',token)


def test_validation_permissions_and_revocation(repos):
    a,b,c,staff=repos
    for week,category,detail in [('2026-12-21','Otra','x'),('2026-12-29','Otra','x'),
                                 ('2026-12-28','Inventada','x'),('2026-12-28','Otra',' '),
                                 ('2026-12-28','Otra','x'*2001)]:
        with pytest.raises(ValueError): submit_weekly(a,week,category,detail,str(uuid4()))
    with pytest.raises(PermissionError): submit_weekly(staff,'2026-12-28','Otra','x',str(uuid4()))
    a.tracking_actor_check=lambda:False
    with pytest.raises(PermissionError): submit_weekly(a,'2026-12-28','Otra','x',str(uuid4()))
    with pytest.raises(PermissionError): own_requests(a)
    assert list_tracking(staff)==[]


def test_attention_review_states():
    rows=[{'state':x,'id':x} for x in ('En revisión','Pendiente','En curso','Autorizado','Finalizada')]
    assert [r['id'] for r in review_cards(rows)]==['En revisión']


def test_rollback_and_permission_recheck(repos, monkeypatch):
    a,_,_,staff=repos
    original=a._save
    def fail(*args,**kwargs):
        original(*args,**kwargs)
        raise RuntimeError('synthetic failure')
    monkeypatch.setattr(a,'_save',fail)
    with pytest.raises(RuntimeError): submit_weekly(a,'2026-12-28','Otra','ficticio',str(uuid4()))
    assert list_tracking(staff)==[]
    monkeypatch.setattr(a,'_save',original)
    checks=iter([True,False])
    a.tracking_actor_check=lambda:next(checks)
    with pytest.raises(PermissionError): submit_weekly(a,'2026-12-28','Otra','ficticio',str(uuid4()))
    assert list_tracking(staff)==[]
