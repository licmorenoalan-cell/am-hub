from datetime import timedelta
import pytest
from sqlalchemy import create_engine
from am_hub_editorial import META, planned_piece, now, Conflict
from am_hub_bi import BI, analysis, save_analysis
from am_hub_bi_ui import analysis_pdf
from am_hub_content_request import request_content

@pytest.fixture
def setup(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'bi.db'));META.create_all(engine)
    state={'username':'owner','role':'admin_general','cliente':''}
    service=BI(engine,lambda:dict(state),'Client A')
    return engine,state,service

def enable(service):
    service.configure(True,[{'name':'North','members':['a']},{'name':'South','members':['b']}],0)

def test_scope_revocation_and_existing_service_isolation(setup):
    engine,state,service=setup
    assert service.sites()==[]
    enable(service)
    staff=service.repository('North')
    ident=staff.save_piece(planned_piece('Real entry',now()+timedelta(days=1),'Instagram','Placa','Shared copy'))
    staff.transition([(ident,1)],'Enviado')
    state.update(username='a',role='cliente',cliente='Client A')
    client=service.repository('North')
    assert len(client.pieces())==1
    client.transition([(ident,2)],'Aprobado')
    with pytest.raises(PermissionError):service.repository('South')
    with pytest.raises(PermissionError):BI(engine,lambda:dict(state),'Client B').repository('North')
    with pytest.raises(PermissionError):service.configure(True,[],1)
    from am_hub_editorial import Editorial,Access
    original=Editorial(engine,Access('a','cliente',('Client A',)),'Client A')
    assert original.pieces()==[]
    request_content(client,'A new request','Please review')
    state.update(username='owner',role='admin_general',cliente='')
    service.configure(False,[{'name':'North','members':['a']}],1)
    state.update(username='a',role='cliente',cliente='Client A')
    with pytest.raises(PermissionError):client.pieces()
    with pytest.raises(PermissionError):request_content(client,'No access')

def test_analysis_shared_pdf_drift_identity_and_no_fake_data(setup):
    _,state,service=setup;enable(service)
    staff=service.repository('North')
    assert analysis(staff)==(0,None)
    save_analysis(staff,'Visits','visits',10,'https://example.com/evidence','Observed evidence',0,True)
    save_analysis(staff,'Private draft','visits',25,'https://example.com/private','Not shared',1,False)
    with pytest.raises(Conflict):save_analysis(staff,'stale','n',1,'https://example.com','x',1,True)
    state.update(username='a',role='cliente',cliente='Client A')
    client=service.repository('North')
    assert analysis(client)[1]['value']==10
    assert analysis_pdf(client).startswith(b'%PDF')
    with pytest.raises(PermissionError):save_analysis(client,'no','n',2,'https://example.com','',2,True)
    state['username']='b'
    with pytest.raises(PermissionError):analysis_pdf(client)
    assert analysis(service.repository('South'))==(0,None)

def test_caught_denial_rolls_back(setup):
    _,state,service=setup;enable(service);repo=service.repository('North')
    with pytest.raises(PermissionError):
        with repo.engine.begin() as conn:
            repo._save(conn,'bi_analysis','test',0,{'shared':None})
            state['username']='other-admin'
            try:repo._read(conn,'bi_analysis','test')
            except PermissionError:pass
    state['username']='owner'
    with repo.engine.connect() as conn:assert repo._read(conn,'bi_analysis','test')==(0,None)

def test_real_portal_ui_empty_and_request(setup):
    from streamlit.testing.v1 import AppTest
    _,state,service=setup;enable(service)
    state.update(username='a',role='cliente',cliente='Client A')
    def entry():
        import streamlit as st
        from am_hub_bi_ui import render
        render(st.session_state['service'])
    app=AppTest.from_function(entry,default_timeout=30)
    app.session_state['service']=service
    app.run();assert not app.exception
    app.radio[0].set_value('Pedidos').run();assert not app.exception
    app.text_input[0].set_value('Synthetic request')
    next(b for b in app.button if b.label=='Enviar pedido al equipo').click().run();assert not app.exception
    app.radio[0].set_value('BI / Análisis').run();assert not app.exception
    assert any('Todavía no hay datos' in x.value for x in app.info)
    app.radio[0].set_value('Reportes / PDF').run();assert not app.exception
    state['username']='b'
    app.run();assert not app.exception
    assert app.selectbox[0].options==['South']

def test_actual_app_dispatch_and_host_identity(setup):
    import ast
    from pathlib import Path
    from unittest.mock import Mock
    _,state,service=setup;enable(service)
    tree=ast.parse(Path('app.py').read_text())
    definitions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('main','render_bi_portal','bi_service')]
    assert len(definitions)==3
    from sqlalchemy import text
    with service.engine.begin() as conn:
        conn.execute(text('CREATE TABLE usuarios (username TEXT, role TEXT, cliente TEXT, activo TEXT)'))
        conn.execute(text("INSERT INTO usuarios VALUES ('a','cliente','Client A','Sí')"))
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    script='''import streamlit as st
st.session_state.update(username='a',role='cliente',cliente='Client A',auth=True,logged_in=True)
from am_hub_bi import BI
service=st.session_state['service']
load_users=lambda: {'a':{'role':'cliente','cliente':'Client A'}}
valor_si=lambda v: v=='Sí'
usar_postgres=lambda: True
get_postgres_engine=lambda: service.engine
ensure_data_dir=lambda: None
seed_data=lambda: None
restaurar_sesion_persistente=lambda: None
enforce_idle_session=lambda state: None
IDLE_EXPIRED='_am_idle_expired'
sidebar=lambda: 'Business Intelligence + IA'
banner_cliente_global=lambda: None
perf_start=lambda: 0
import os
'''+ast.unparse(ast.Module(body=definitions,type_ignores=[]))+ '\nmain()\n'
    app=AppTest.from_string(script,default_timeout=30);app.session_state['service']=service
    app.run();assert not app.exception
    assert app.header[0].value=='Business Intelligence + IA'
    app.radio[0].set_value('Seguimiento').run();assert not app.exception
    app.radio[0].set_value('Reportes / PDF').run();assert not app.exception


def test_administrative_assignment_ui(setup):
    from streamlit.testing.v1 import AppTest
    _,state,service=setup
    def entry():
        import streamlit as st
        from am_hub_bi_ui import settings
        settings(st.session_state['service'], {'a':{'role':'cliente','cliente':'Client A'},'other':{'role':'cliente','cliente':'Client B'}})
    app=AppTest.from_function(entry);app.session_state['service']=service
    app.run();assert not app.exception
    assert app.multiselect[0].options==['a']
    app.checkbox[0].check();app.multiselect[0].select('a')
    next(b for b in app.button if b.label=='Guardar servicio BI + IA').click().run();assert not app.exception
    state.update(username='a',role='cliente',cliente='Client A')
    assert service.sites()==['Principal']

def test_tracking_buttons_version_and_reopen(setup):
    from am_hub_editorial_tracking_resources import save_tracking, share_tracking, list_tracking
    from am_hub_tracking_feedback import review_tracking
    _,state,service=setup;enable(service);staff=service.repository('North')
    ident=save_tracking(staff,'Review me','En revisión',None,'Visible next step','','','')
    share_tracking(staff,ident,1)
    state.update(username='a',role='cliente',cliente='Client A');client=service.repository('North')
    row=list_tracking(client)[0]
    review_tracking(client,ident,row['revision'],'Pedir cambios','Please adjust')
    assert list_tracking(client)[0]['state']=='Cambios solicitados'
    with pytest.raises(Conflict):review_tracking(client,ident,row['revision'],'Autorizar')
    state.update(username='owner',role='admin_general',cliente='')
    current=list_tracking(staff)[0]
    save_tracking(staff,'Review me updated','En revisión',None,'Adjusted step','','','',ident=ident,expected=current['revision'])
    share_tracking(staff,ident,current['revision']+1)
    state.update(username='a',role='cliente',cliente='Client A')
    current=list_tracking(client)[0]
    review_tracking(client,ident,current['revision'],'Autorizar')
    assert list_tracking(client)[0]['state']=='Autorizado'

def test_staff_ui_and_private_widget_reset(setup):
    from streamlit.testing.v1 import AppTest
    _,state,service=setup;enable(service)
    def entry():
        import streamlit as st
        from am_hub_bi_ui import render
        render(st.session_state['service'])
    app=AppTest.from_function(entry,default_timeout=30);app.session_state['service']=service
    app.run();assert not app.exception
    app.radio[0].set_value('Seguimiento').run();assert not app.exception
    app.radio[0].set_value('Reportes / PDF').run();assert not app.exception
    app.radio[0].set_value('BI / Análisis').run();assert not app.exception
    app.text_input[0].set_value('Private unsaved title').run()
    state.update(username='a',role='cliente',cliente='Client A')
    app.run();assert not app.exception
    assert all(t.value != 'Private unsaved title' for t in app.text_input)
    assert 'Private unsaved title' not in str(app)
    state.update(username='owner',role='admin_general',cliente='')
    app.run();app.radio[0].set_value('BI / Análisis').run();assert not app.exception
    assert app.text_input[0].value==''
