"""Synthetic-only harness: real Seguimiento renderer, captured transport only."""
import os,json
from pathlib import Path
import streamlit as st
from sqlalchemy import create_engine
from am_hub_editorial import META,Editorial,Access
from am_hub_editorial_tracking_resources import save_tracking,share_tracking
from am_hub_tracking_mail import MailPolicy
from am_hub_review_contact import save_contact,resolve_contact,read_contact
from am_hub_editorial_workspace_requests import tracking_view
root=Path(os.environ['AMHUB_DIGEST_TRIAL_DIR']).resolve()
if root.parent!=Path('/tmp').resolve() or not root.name.startswith('amhub-digest-') or not (root/'SYNTHETIC_ONLY').is_file():
    raise RuntimeError('Synthetic directory required')
e=create_engine('sqlite:///'+str(root/'trial.sqlite'));META.create_all(e)
r=Editorial(e,Access('internal-test','staff',('Cliente ficticio',)),'Cliente ficticio')
users=lambda:{'recipient-test':dict(role='cliente',cliente=r.client)}
bindings={'recipient-test':'alanmoreno@amconsultora.ar'}
if not read_contact(r)[1]:save_contact(r,'alanmoreno@amconsultora.ar','recipient-test',0,users)
if not r._list('tracking'):
    for n in (1,2):
        i=save_tracking(r,f'Tarjeta ficticia {n}','En revisión',None,f'Actualización de prueba {n}.','',None,
                        'Revisar y responder en AM Hub.',ident='trk-'+str(n).zfill(32))
        share_tracking(r,i,1)
def captured(payload,key):
    with (root/(key+'.json')).open('x') as f:json.dump(payload,f)
    return key
r.tracking_mail=MailPolicy(lambda c,cl:resolve_contact(r,c,users,bindings),captured,'https://amconsultora.streamlit.app',
                          frozenset({'alanmoreno@amconsultora.ar'}),True)
r.review_actor_check=lambda:True
st.title('Marketing digital · prueba ficticia')
st.caption('Transporte capturado; no envía correos. Los enlaces contienen IDs ficticios y no abren tarjetas productivas.')
st.session_state['track_detail_digest-test']='trk-'+str(1).zfill(32)
tracking_view(r,'digest-test',None,False)
