from dataclasses import replace
from unittest.mock import patch
import pytest
from sqlalchemy import event
from streamlit.testing.v1 import AppTest
from am_hub_editorial import Editorial, Access, Conflict
from am_hub_review_digest import readonly_preview, readonly_choices, build, confirm
from test_review_digest import setup


def forbid_writes(engine):
    def check(conn, cursor, statement, parameters, context, executemany):
        assert statement.lstrip().split()[0].upper() in ('SELECT', 'PRAGMA'), statement
    event.listen(engine, 'before_cursor_execute', check)
    return check


def test_off_shared_projection_no_dml_secrets_or_recipients(setup):
    repo,sent,allowed,ids=setup
    with repo.engine.begin() as c:
        v,d=repo._read(c,'tracking',ids[0][0])
        d['shared']['content_request']={'detail':'Visible <text>'}
        d['draft']['step']='PRIVATE DRAFT';d['private_notes']='PRIVATE NOTE'
        d['shared_resources']=[{'client_visible':True,'label':'View','url':'https://www.canva.com/design/ABC/DEF/view'},
                               {'client_visible':True,'label':'EDIT','url':'https://www.canva.com/design/ABC/edit'}]
        repo._save(c,'tracking',ids[0][0],v,d);ids[0]=(ids[0][0],v+1)
    def forbidden(*a):raise AssertionError('No configuration/recipient/transport lookup')
    repo.tracking_mail=replace(repo.tracking_mail,enabled=False,recipients=forbidden,sender=forbidden,ready=forbidden)
    guard=forbid_writes(repo.engine)
    try:
        result=readonly_preview(repo,ids)
        assert len(readonly_choices(repo))==2
        assert 'to' not in result and 'recipient_subject' not in result
        assert 'Visible &lt;text&gt;' in result['html']
        assert 'PRIVATE' not in str(result) and 'EDIT' not in str(result)
        with pytest.raises(PermissionError):confirm(repo,'anything')
        assert not sent and not repo._list('review_digest') and not repo._list('digest_mark')
    finally:event.remove(repo.engine,'before_cursor_execute',guard)


def test_equivalent_renderer_and_no_description_links(setup):
    r,s,a,ids=setup
    with r.engine.connect() as c:existing=build(r,c,ids)
    result=readonly_preview(r,ids)
    for key in ('html','text','cards'):assert result[key]==existing[key]
    assert '<ul>' not in result['html']


def test_scope_revocation_and_versions(setup):
    r,s,a,ids=setup
    other=Editorial(r.engine,Access('other','staff',('Other',)),'Other');other.review_actor_check=lambda:True
    with pytest.raises(Conflict):readonly_preview(other,ids)
    for selection in ([],ids+ids,[(ids[0][0],999)]):
        with pytest.raises(ValueError):readonly_preview(r,selection)
    r.review_actor_check=lambda:False
    with pytest.raises(PermissionError):readonly_choices(r)
    r.review_actor_check=lambda:True
    r.access=Access('client','cliente',(r.client,))
    with pytest.raises(PermissionError):readonly_preview(r,ids)


def test_revalidation_after_read(setup):
    r,s,a,ids=setup;original=r._read
    def revoke(*args):
        result=original(*args);r.review_actor_check=lambda:False;return result
    r._read=revoke
    with pytest.raises(PermissionError):readonly_preview(r,[ids[0]])


def test_current_and_shared_status_required(setup):
    r,s,a,ids=setup
    with r.engine.begin() as c:
        v,d=r._read(c,'tracking',ids[0][0]);d['draft']['state']='Pendiente';r._save(c,'tracking',ids[0][0],v,d)
        v,d=r._read(c,'tracking',ids[1][0]);d['shared']['state']='Pendiente';r._save(c,'tracking',ids[1][0],v,d)
    assert readonly_choices(r)==[]
    for i,v in ids:
        with pytest.raises(Conflict):readonly_preview(r,[(i,v+1)])


def test_normal_tracking_apptest_off_rerun_and_identity(setup):
    r,s,a,ids=setup;r.tracking_mail=None;r.review_mail_status='OFF'
    app=AppTest.from_string('''import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
tracking_view(st.session_state.repo,'readonly-ui',None,False)
''')
    app.session_state.repo=r
    app.session_state["track_detail_readonly-ui"]=ids[0][0]
    guard=forbid_writes(r.engine)
    try:
        with patch('smtplib.SMTP_SSL',side_effect=AssertionError('SMTP forbidden')):
            app.run();assert not app.exception
            assert not any(b.label=='Enviar resumen de revisión' for b in app.button)
            for c in app.checkbox:
                if c.label.startswith('Tarjeta ficticia'):c.check()
            next(b for b in app.button if b.label=='Ver vista previa sin envío').click().run()
            assert not app.exception and any('Te compartimos las principales' in m.value for m in app.markdown)
            assert not any(c.label=='Confirmo enviar exactamente este resumen' for c in app.checkbox)
            app.run();assert not any('Te compartimos las principales' in m.value for m in app.markdown)
            r.access=Access('second-operator','staff',(r.client,));app.run()
            assert not any(c.value for c in app.checkbox if c.label.startswith('Tarjeta ficticia'))
            r.review_actor_check=lambda:False;app.run()
            assert not any('Te compartimos las principales' in m.value for m in app.markdown)
            assert not s and not r._list('review_digest') and not r._list('digest_mark')
    finally:event.remove(r.engine,'before_cursor_execute',guard)
