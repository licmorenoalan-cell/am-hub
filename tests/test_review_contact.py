from dataclasses import replace
import pytest
from sqlalchemy import create_engine
from am_hub_editorial import Editorial, Access, META, Conflict
from am_hub_review_contact import save_contact, read_contact, resolve_contact, render_contact
from am_hub_tracking_mail import MailPolicy
from am_hub_editorial_tracking_resources import save_tracking, share_tracking

@pytest.fixture
def setup(tmp_path):
    e=create_engine('sqlite:///'+str(tmp_path/'synthetic.sqlite'));META.create_all(e)
    r=Editorial(e,Access('admin-test','staff',('Synthetic',)),'Synthetic')
    users={'client-test':{'role':'cliente','cliente':'Synthetic'}, 'other':{'role':'cliente','cliente':'Other'}}
    return r,users,{}


def test_pending_binding_and_revocation(setup):
    r,u,b=setup
    save_contact(r,'alanmoreno@amconsultora.ar','client-test',0,lambda:u)
    with r.engine.connect() as c:
        assert resolve_contact(r,c,lambda:u,b)==[]
        b['client-test']='alanmoreno@amconsultora.ar'
        assert len(resolve_contact(r,c,lambda:u,b))==1
        del u['client-test']
        assert resolve_contact(r,c,lambda:u,b)==[]


def test_rejects_cross_client_invalid_and_stale(setup):
    r,u,b=setup
    with pytest.raises(PermissionError):save_contact(r,'a@example.test','other',0,lambda:u)
    for address in ('a@example.test,b@example.test','A <a@example.test>','x\r\nBcc: x@y.test','bad'):
        with pytest.raises(ValueError):save_contact(r,address,'',0,lambda:u)
    save_contact(r,'a@example.test','',0,lambda:u)
    with pytest.raises(Conflict):save_contact(r,'b@example.test','',0,lambda:u)
    other=Editorial(r.engine,Access('admin-test','staff',('Other',)),'Other')
    assert read_contact(other)==(0,None)
    client=Editorial(r.engine,Access('client-test','cliente',('Synthetic',)),'Synthetic')
    with pytest.raises(PermissionError):read_contact(client)


def test_form_to_share_captured_transport(setup):
    from streamlit.testing.v1 import AppTest
    r,u,b=setup;sent=[]
    app=AppTest.from_string('''import streamlit as st
from am_hub_review_contact import render_contact
render_contact(st,st.session_state.r,lambda:st.session_state.users,st.session_state.bindings)
''')
    app.session_state.r=r;app.session_state.users=u;app.session_state.bindings=b
    app.run()
    app.text_input[0].set_value('alanmoreno@amconsultora.ar')
    app.selectbox[0].select('client-test')
    app.button[0].click().run()
    assert not app.exception and any('Falta vincular' in w.value for w in app.warning)
    b['client-test']='alanmoreno@amconsultora.ar';app.run();assert not app.warning
    r.tracking_mail=MailPolicy(lambda c,cl:resolve_contact(r,c,lambda:u,b),lambda m,k:sent.append(m) or k,
                              'https://synthetic.example.test',frozenset({'alanmoreno@amconsultora.ar'}),True)
    i=save_tracking(r,'Synthetic','En revisión',None,'Visible','',None,'Review')
    share_tracking(r,i,1);share_tracking(r,i,2)
    from am_hub_review_digest import prepare,confirm
    r.review_actor_check=lambda:True
    token,_=prepare(r,[(i,2)]);confirm(r,token);confirm(r,token)
    assert len(sent)==1 and sent[0]['to']=='alanmoreno@amconsultora.ar'

@pytest.mark.parametrize('entrypoint',['render_onboarding_cliente','render_ficha_maestra_cliente'])
def test_normal_entrypoint_reaches_private_form(setup,entrypoint):
    """Run actual entrypoint AST up to new form; unrelated fiscal operations stubbed/stopped."""
    import ast
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    tree=ast.parse(Path('app.py').read_text())
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in (entrypoint,'render_review_contact_settings')]
    assert len(nodes)==2
    source='\n\n'.join(ast.get_source_segment(Path('app.py').read_text(),n) for n in nodes)
    r,u,b=setup
    script='''import streamlit as st
import json, os
from am_hub_review_contact import render_contact
st.session_state['role']='admin'
header=lambda *a:None
clientes_visibles_para_usuario=lambda:['Synthetic']
editorial_para_cliente=lambda c:c=='Synthetic'
editorial_repo=lambda c:st.session_state.r
load_users=lambda:st.session_state.users
# Stop after the tested contact form, before unrelated fiscal/bootstrap operations.
def cargar_perfil_fiscal(*a): st.stop()
_original_radio=st.radio
def trial_radio(*a,**k): st.stop()
from unittest.mock import patch
'''+source+'\nwith patch.object(st, \"radio\", trial_radio):\n    '+entrypoint+'()'
    app=AppTest.from_string(script);app.session_state.r=r;app.session_state.users=u
    app.run();assert not app.exception
    field=next(t for t in app.text_input if t.label=='Correo para avisos de revisión')
    field.set_value('alanmoreno@amconsultora.ar')
    next(t for t in app.selectbox if t.label=='Cuenta con acceso vigente').select('client-test')
    next(t for t in app.button if t.label=='Guardar correo de revisión').click().run()
    assert not app.exception
    assert read_contact(r)[1]['email']=='alanmoreno@amconsultora.ar'
