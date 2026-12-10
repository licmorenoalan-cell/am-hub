"""Synthetic-only local harness using the real Marketing -> Seguimiento renderer."""
import os
from pathlib import Path
import json
import streamlit as st
from sqlalchemy import create_engine
from am_hub_editorial import META, Editorial, Access
from am_hub_editorial_tracking_resources import save_tracking, list_tracking
from am_hub_editorial_workspace_requests import tracking_view
from am_hub_tracking_mail import MailPolicy, Recipient, client_destination

root = Path(os.environ['AMHUB_MAIL_TRIAL_DIR']).resolve()
if root.parent != Path('/tmp').resolve() or not root.name.startswith('amhub-mail-trial-') or not (root/'SYNTHETIC_ONLY').is_file():
    raise RuntimeError('Explicit synthetic fixture directory required')
engine = create_engine('sqlite:///'+str(root/'trial.sqlite'))
META.create_all(engine)
role=st.session_state.get('trial_role')
if not role:
    st.title('Prueba interna de AM Hub')
    with st.form('trial_login'):
        user=st.text_input('Usuario de prueba')
        password=st.text_input('Clave de prueba',type='password')
        if st.form_submit_button('Ingresar'):
            if password=='synthetic-only' and user in ('equipo-prueba','cliente-prueba'):
                st.session_state['trial_role']='staff' if user=='equipo-prueba' else 'cliente'
                st.rerun()
            else:st.error('Cuenta de prueba inválida')
    st.stop()
repo=Editorial(engine,Access('equipo-prueba' if role=='staff' else 'cliente-prueba',role,('Cuenta ficticia',)),'Cuenta ficticia')
if role=='staff' and not list_tracking(repo):
    save_tracking(repo,'Prueba interna de aviso — sin datos de clientes','En revisión',None,
                  'Actualización ficticia para verificar un único aviso.','',None,'Revisar esta prueba interna')

def capture(message,key):
    # Durable transport boundary for a one-shot host relay, not a configured production sender.
    path=root/'mail.json'
    with path.open('x') as f:json.dump(dict(message=message,key=key),f)
    return None  # held uncertain until the trusted host records connector acceptance
repo.tracking_mail=MailPolicy(lambda c,cl:[Recipient('cliente-prueba','contabilidad@amconsultora.ar',cl,True,True)],
                              capture,'http://127.0.0.1:18571',frozenset({'contabilidad@amconsultora.ar'}),True,True)
st.title('Marketing digital')
st.subheader('Seguimiento')
scope='trial_'+role
if role=='cliente':
    target=client_destination(st.query_params,repo.client)
    if target:st.session_state['track_detail_'+scope]=target
tracking_view(repo,scope,None,False)
