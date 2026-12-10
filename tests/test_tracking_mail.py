import pytest
from sqlalchemy import create_engine
from am_hub_editorial import META, Editorial, Access
from am_hub_editorial_tracking_resources import save_tracking,share_tracking
from am_hub_tracking_mail import dispatch,enqueue


def test_share_never_sends_or_backfills(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'test.db'));META.create_all(engine)
    r=Editorial(engine,Access('staff','staff',('Synthetic',)),'Synthetic')
    i=save_tracking(r,'Ficticia','En revisión',None,'Visible','',None,'Revisar')
    share_tracking(r,i,1,notify=True)
    assert not r._list('tracking_mail') and not r._list('review_digest')
    with r.engine.begin() as c:r._save(c,'tracking_mail','old',0,dict(status='queued'))
    dispatch(r,'old')
    assert r._list('tracking_mail')[0][2]['status']=='queued'
    with pytest.raises(RuntimeError):enqueue(r,None,i,2,{})
