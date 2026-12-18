from streamlit.testing.v1 import AppTest

# Execute the exact production home function, without importing app.py/bootstrap.
APP = '''
import ast, html
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
import pandas as pd
import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access, Editorial, META, planned_piece
from am_hub_editorial_tracking_resources import list_tracking, save_tracking, share_tracking
from am_hub_role_views import attention
FIXED = datetime(2026,12,18,12,tzinfo=timezone.utc)
st.set_page_config(layout="wide")
st.caption("ENSAYO · Cliente ficticio · Sin conexiones externas")
@st.cache_resource
def fixture():
    db=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    META.create_all(db)
    staff=Editorial(db,Access('Team','staff',('QA',)),'QA')
    client=Editorial(db,Access('Persona QA','cliente',('QA',)),'QA')
    client.tracking_actor_check=lambda: True
    p=staff.save_piece(planned_piece('Pieza QA',FIXED+timedelta(days=10),'Instagram','Feed','texto'))
    staff.transition([(p,1)],'Enviado')
    card=save_tracking(staff,'Tarjeta QA','En revisión',None,'','','','')
    share_tracking(staff,card,1)
    save_tracking(staff,'Borrador secreto','En revisión',None,'','','','')
    return client
repo_fixture=fixture()
clientes_visibles_para_usuario=lambda:['QA']
servicios_activos_cliente=lambda c:{'digital':True}
editorial_para_cliente=lambda c:True
editorial_repo=lambda *a,**k:repo_fixture
editorial_now=lambda:FIXED
service_card=lambda r:(0,{})
service_summary_html=lambda *a:''
load_materiales=lambda c:pd.DataFrame()
read_csv_cliente=lambda *a:pd.DataFrame()
CLIENTES_PATH='UNUSED_SYNTHETIC'
class EditorialUnavailable(Exception):pass
source=Path('app.py').read_text()
nodes=[n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='render_inicio_cliente_ejecutivo']
assert len(nodes)==1
exec(compile(ast.Module(body=nodes,type_ignores=[]),'app.py:render_inicio_cliente_ejecutivo','exec'))
with patch('am_hub_weekly_requests.now',lambda:FIXED):
    render_inicio_cliente_ejecutivo('QA',show_balance=False,preview=False)
'''


def button(app,name):return next(x for x in app.button if x.label==name)


def test_actual_home_submit_and_navigation():
    app=AppTest.from_string(APP).run(timeout=15)
    assert not app.exception
    text='\n'.join(x.value for x in app.markdown)
    assert 'Piezas por aprobar' in text and 'Tarjetas en revisión' in text
    assert 'Borrador secreto' not in str(app)
    week=next(x for x in app.selectbox if x.label=='Semana objetivo')
    assert week.value=='2026-12-28' and week.options[0]=='28/12/2026 – 03/01/2027 (ART)'
    button(app,'Enviar solicitud').click().run()
    assert app.error
    app.text_area[0].set_value('Novedad <script>ficticia</script>')
    button(app,'Enviar solicitud').click().run()
    assert not app.exception and app.success
    assert not [b for b in app.button if b.label=='Enviar solicitud']
    assert '&lt;script&gt;' in '\n'.join(x.value for x in app.markdown)
    app.run()
    assert len(app.success)==1
    button(app,'Ver tarjeta').click().run()
    assert app.session_state['menu_cliente_destino']=='Seguimiento'
    assert app.session_state['client_tracking_destination'][0]=='QA'
    button(app,'Revisar piezas').click().run()
    assert app.session_state['menu_cliente_destino']=='Aprobaciones'


def test_readonly_preview_and_revoked_actor():
    app=AppTest.from_string(APP.replace('preview=False','preview=True')).run(timeout=15)
    assert not app.exception
    assert not app.text_area
    assert button(app,'Ver tarjeta').disabled and button(app,'Revisar piezas').disabled
    app=AppTest.from_string(APP.replace('client.tracking_actor_check=lambda: True','client.tracking_actor_check=lambda: False')).run(timeout=15)
    assert not app.exception and app.warning
    assert not app.text_area


def test_team_sees_and_can_open_weekly_request_in_existing_tracking():
    script=APP.replace("    render_inicio_cliente_ejecutivo('QA',show_balance=False,preview=False)", '''
    from uuid import uuid4
    from am_hub_weekly_requests import submit_weekly
    from am_hub_editorial_workspace_requests import tracking_view
    if not st.session_state.get('seeded'):
        submit_weekly(repo_fixture,'2026-12-28','Novedad institucional','Detalle ficticio',str(uuid4()))
        st.session_state['seeded']=True
    staff=Editorial(repo_fixture.engine,Access('Team','staff',('QA',)),'QA')
    tracking_view(staff,'qa',None,False)
''')
    app=AppTest.from_string(script).run(timeout=15)
    assert not app.exception
    assert any('Pedidos de contenido para revisar' in x.value for x in app.markdown)
    assert any('Semana objetivo: 28/12/2026' in x.value for x in app.caption)
    assert any('Solicitado por: Persona QA' in x.value for x in app.caption)
    assert [b for b in app.button if b.label=='Editar']
