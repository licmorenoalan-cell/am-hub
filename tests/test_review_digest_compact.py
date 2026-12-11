from html import escape
import pytest
from test_review_digest import setup
from test_review_links import add_shared, res, VIEW
from am_hub_review_digest import prepare, confirm
from am_hub_tracking_mail import message, brief_description
from am_hub_editorial import Conflict

@pytest.mark.parametrize('description,links', [('', []), ('Descripción visible.', []), ('', [res(VIEW)]), ('Descripción visible.', [res(VIEW),res('https://example.com/second.pdf')])])
def test_real_tracking_preview_compact(setup, description, links):
    from streamlit.testing.v1 import AppTest
    r,s,a,ids=setup
    ident,rev=add_shared(r,ids[0][0],links)
    with r.engine.begin() as c:
        rev,d=r._read(c,'tracking',ident)
        d['shared']['content_request']={'detail':description,'ideal':None}
        d['draft']['content_request']={'detail':'PRIVATE draft','ideal':None}
        d['private_notes']='PRIVATE note'
        r._save(c,'tracking',ident,rev,d)
    app=AppTest.from_string("""import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
tracking_view(st.session_state.repo,'compact',None,False)
""")
    app.session_state.repo=r;app.session_state['track_detail_compact']=ident
    app.run();assert not app.exception
    next(cb for cb in app.checkbox if cb.label=='Tarjeta ficticia 1').check()
    next(b for b in app.button if b.label=='Preparar vista previa').click().run()
    assert not app.exception and not s
    html=next(m.value for m in app.markdown if m.value.startswith('<p>Hola Cliente ficticio,</p>'))
    assert '<h2>Tarjeta ficticia 1</h2>' in html
    assert ('<p>Descripción visible.</p>' in html)==bool(description)
    assert ('<ul>' in html)==bool(links)
    assert html.count('<li>')==len(links)
    assert not any(x in html for x in ['PRIVATE','En revisión','Actualización','Acción esperada','vista de lectura','Enlaces compartidos'])
    assert html.count('Ver y responder en AM Hub')==1
    token=app.session_state['digest_compact_'+r.client+'_'+r.access.name]
    with r.engine.connect() as c:_,doc=r._read(c,'review_digest',token)
    plain=doc['payload']['text']
    assert description in plain and 'PRIVATE' not in plain and 'En revisión' not in plain
    for link in links:assert link['url'] in plain and escape(link['url'],quote=True) in html
    assert next(b for b in app.button if b.label=='Enviar resumen de revisión').disabled


def test_brief_escaped_no_invented_description():
    text='Texto compartido '+('largo '*100)+'<script>fin</script>'
    short=brief_description(text)
    assert len(short)<=280 and short.endswith('…')
    assert brief_description('  Uno\n dos  ')=='Uno dos'
    p=message({'title':'<T>','description':'<script>x</script>','step':'NO','request_text':'NO'},'unused','unused')
    assert '&lt;T&gt;' in p['html'] and '&lt;script&gt;' in p['html'] and 'NO' not in p['html']
    assert message({'title':'T'},'unused','unused')['html']=='<section><h2>T</h2></section>'


def test_hidden_tail_change_invalidates_confirmation(setup):
    r,s,a,ids=setup
    with r.engine.begin() as c:
        v,d=r._read(c,'tracking',ids[0][0]);d['shared']['content_request']={'detail':'Long '*100}
        r._save(c,'tracking',ids[0][0],v,d)
    ids[0]=(ids[0][0],v+1);token,p=prepare(r,ids)
    with r.engine.begin() as c:
        v,d=r._read(c,'tracking',ids[0][0]);d['shared']['content_request']['detail']+='changed tail'
        r._save(c,'tracking',ids[0][0],v,d)
    with pytest.raises(Conflict):confirm(r,token)
    assert not s
