import pytest
from test_review_digest import setup
from am_hub_review_links import shared_links
from am_hub_review_digest import prepare, confirm, shared_version
from am_hub_editorial import Conflict,Editorial,Access

VIEW='https://www.canva.com/design/FAKE/VIEWONLY/view?utm_source=synthetic'
def res(url,label='Diseño <ficticio>',visible=True):
    return dict(id='rsc-fake',url=url,label=label,client_visible=visible)

def test_projection_multiple_empty_and_unshared():
    doc={'draft_resources':[res('https://example.com/private')], 'shared_resources':[
        res(VIEW),res('https://example.com/public.pdf'),res('https://example.com/unshared',visible=False),res(''),res(VIEW)]}
    links=shared_links(doc)
    assert len(links)==2 and links[0]['view_only'] and not links[1]['view_only']
    assert shared_links({})==[]

@pytest.mark.parametrize('url',['javascript:alert(1)','http://example.com/a','https://127.0.0.1/a',
 'https://u:p@example.com/a','https://example.internal/a','https://www.canva.com/design/FAKE/KEY/edit',
 'https://example.com/%65dit','https://example.com/a?mode=edit','https://example.com/a?token=internal',
 'https://example.com/a#access_token=private','https://example.com/a\nBcc:x','https://www.canva.com/design/FAKE/unknown'])
def test_unsafe_or_edit_links_omitted(url):
    assert shared_links({'shared_resources':[res(url)]})==[]

def add_shared(r,ident,resources):
    with r.engine.begin() as c:
        rev,d=r._read(c,'tracking',ident);d['shared_resources']=resources
        d['draft_resources']=[res('https://example.com/PRIVATE')]
        r._save(c,'tracking',ident,rev,d)
    return ident,rev+1

def test_content_dedup_stale_and_tenants(setup):
    r,s,a,ids=setup;ids[0]=add_shared(r,ids[0][0],[res(VIEW)])
    token,p=prepare(r,ids)
    assert VIEW.replace('&','&amp;') in p['html'] and 'PRIVATE' not in p['html']
    assert 'Diseño &lt;ficticio&gt;' in p['html'] and p['html'].count('Enlaces compartidos')==1
    assert p['html'].count('Ver y responder en AM Hub')==2
    other=Editorial(r.engine,Access('other','staff',('Other',)),'Other')
    other.tracking_mail=r.tracking_mail;other.review_actor_check=lambda:True
    with pytest.raises(PermissionError):prepare(other,ids)
    ids[0]=add_shared(r,ids[0][0],[res('https://example.com/new.pdf')])
    with pytest.raises(Conflict):confirm(r,token)
    assert not s
    new,p2=prepare(r,ids);assert 'new.pdf' in p2['html'];confirm(r,new)
    retry,_=prepare(r,ids)
    with pytest.raises(Conflict):confirm(r,retry)
    assert len(s)==1
    ids[0]=add_shared(r,ids[0][0],[res('https://example.com/changed.pdf')])
    newer,p3=prepare(r,[ids[0]]);confirm(r,newer);assert len(s)==2

def test_normal_preview_entrypoint_shows_shared_links_without_sending(setup):
    from streamlit.testing.v1 import AppTest
    r,s,a,ids=setup;ids[0]=add_shared(r,ids[0][0],[res(VIEW)])
    app=AppTest.from_string('''import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
tracking_view(st.session_state.repo,'links',None,False)
''');app.session_state.repo=r;app.session_state['track_detail_links']=ids[0][0]
    app.run();assert not app.exception
    for cb in app.checkbox:
        if cb.label.startswith('Tarjeta ficticia'):cb.check()
    next(b for b in app.button if b.label=='Preparar vista previa').click().run()
    assert not app.exception and not s
    html='\n'.join(x.value for x in app.markdown)
    assert VIEW in html and 'Enlaces compartidos' in html
    assert next(b for b in app.button if b.label=='Enviar resumen de revisión').disabled


def test_draft_link_waits_for_explicit_share(setup):
    from am_hub_editorial_tracking_resources import save_tracking,share_tracking,list_tracking
    r,s,a,ids=setup;ident,rev=ids[0]
    save_tracking(r,'Tarjeta ficticia 1','En revisión',None,'Paso','',None,'Revisar',ident,rev,
                  resource_additions=[('Diseño',VIEW,None)])
    with r.engine.connect() as c:
        rev,d=r._read(c,'tracking',ident)
    rid=d['draft_resources'][0]['id']
    save_tracking(r,'Tarjeta ficticia 1','En revisión',None,'Paso','',None,'Revisar',ident,rev,
                  resource_edits={rid:('Diseño',True,VIEW)})
    old,p=prepare(r,[(ident,rev+1)])
    assert 'Enlaces compartidos' not in p['html']
    share_tracking(r,ident,rev+1,confirm_resources=True)
    with pytest.raises(Conflict):confirm(r,old)
    client=Editorial(r.engine,Access('client','cliente',(r.client,)),r.client)
    row=next(x for x in list_tracking(client) if x['id']==ident)
    assert row['resources'][0]['url']==VIEW
    _,p=prepare(r,[(ident,rev+2)])
    assert VIEW in p['html'] and not s
