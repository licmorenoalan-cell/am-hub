"""Synthetic real Seguimiento previews; no live mail or production configuration."""
from dataclasses import replace
from html import escape
import pytest
from test_review_digest import setup
from am_hub_review_digest import prepare, confirm, greeting, INTRO
from am_hub_editorial import Conflict
from am_hub_review_contact import save_contact, resolve_contact

@pytest.mark.parametrize('name,expected', [('  Lucía  Prueba  ', 'Hola Lucía Prueba,'), ('', 'Hola Cliente ficticio,'), (None, 'Hola Cliente ficticio,'), ('<img src=x onerror=alert(1)> & Prueba', 'Hola <img src=x onerror=alert(1)> & Prueba,')])
def test_seguimiento_preview_greeting(setup, name, expected):
    from streamlit.testing.v1 import AppTest
    r,s,a,ids=setup
    users={'contact-test':{'role':'cliente','cliente':r.client,'name':name}}
    bindings={'contact-test':'alanmoreno@amconsultora.ar'}
    save_contact(r,bindings['contact-test'],'contact-test',0,lambda:users)
    r.tracking_mail=replace(r.tracking_mail,recipients=lambda c,cl:resolve_contact(r,c,lambda:users,bindings))
    app=AppTest.from_string('''import streamlit as st
from am_hub_editorial_workspace_requests import tracking_view
tracking_view(st.session_state.repo,'greeting',None,False)
''')
    app.session_state.repo=r;app.session_state['track_detail_greeting']=ids[0][0]
    app.run();assert not app.exception
    for cb in app.checkbox:
        if cb.label.startswith('Tarjeta ficticia'):cb.check()
    next(b for b in app.button if b.label=='Preparar vista previa').click().run()
    assert not app.exception and not s
    html=next(m.value for m in app.markdown if m.value.startswith('<p>Hola'))
    assert html.startswith('<p>'+escape(expected)+'</p><p>'+INTRO+'</p>')
    assert html.count('<h2>')==2 and '<img' not in html
    token=app.session_state['digest_greeting_'+r.client+'_'+r.access.name]
    with r.engine.connect() as c:_,doc=r._read(c,'review_digest',token)
    assert doc['payload']['text'].startswith(expected+'\n\n'+INTRO+'\n\n')
    assert next(b for b in app.button if b.label=='Enviar resumen de revisión').disabled
    users['contact-test']['name']='Otro nombre configurado'
    with pytest.raises(Conflict):confirm(r,token)
    assert not s

@pytest.mark.parametrize('contact,client,expected', [('', '', 'Hola,'), (None,None,'Hola,'), ('   ','  Estudio Ficticio  ','Hola Estudio Ficticio,'), (42,{},'Hola,')])
def test_neutral_and_client_fallback(contact,client,expected):
    assert greeting(contact,client)==expected


def test_unverified_or_other_client_name_cannot_enter_digest(setup):
    r,s,a,ids=setup
    users={'contact-test':{'role':'cliente','cliente':'Other','name':'PRIVATE OTHER'}}
    with r.engine.begin() as c:
        r._save(c,'review_contact','primary',0,{'email':'alanmoreno@amconsultora.ar','subject':'contact-test'})
    r.tracking_mail=replace(r.tracking_mail,recipients=lambda c,cl:resolve_contact(r,c,lambda:users,{'contact-test':'alanmoreno@amconsultora.ar'}))
    with pytest.raises(PermissionError):prepare(r,ids)
    users['contact-test']['cliente']=r.client
    r.tracking_mail=replace(r.tracking_mail,recipients=lambda c,cl:resolve_contact(r,c,lambda:users,{}))
    with pytest.raises(PermissionError):prepare(r,ids)
    assert not s
