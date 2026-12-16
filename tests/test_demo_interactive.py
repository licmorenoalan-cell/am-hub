"""Run the real app entrypoint with synthetic credentials and deny production imports."""
import builtins
import hashlib
import io
from unittest.mock import patch
import pytest
from pypdf import PdfReader
from streamlit.testing.v1 import AppTest
from am_hub_demo_interactive import DATA, GRANT, MODE, fresh, pdf_bytes

CFG={'username':'demo','key_sha256':hashlib.sha256(b'synthetic-test-only').hexdigest(),'expires_utc':'2099-01-01T00:00:00Z'}

def button(app,label):return next(b for b in app.button if b.label==label)

def login(app):
    app.text_input[0].set_value('demo');app.text_input[1].set_value('synthetic-test-only')
    button(app,'Entrar a la demo').click().run()
    assert not app.exception


def test_actual_entrypoint_isolated_interactions_and_reset():
    original=builtins.__import__
    def guarded(name,*args,**kwargs):
        if name.startswith('am_hub') and name not in ('am_hub_demo_interactive','am_hub_demo_data'):
            raise AssertionError('Production import blocked: '+name)
        return original(name,*args,**kwargs)
    with patch('am_hub_demo_interactive.config',return_value=CFG),patch('builtins.__import__',side_effect=guarded),patch('smtplib.SMTP_SSL',side_effect=AssertionError('no mail')),patch('sqlalchemy.create_engine',side_effect=AssertionError('no database')):
        app=AppTest.from_file('app.py',default_timeout=20)
        app.session_state['auth']=True;app.session_state['role']='admin_general'
        app.query_params['demo']='interactive';app.query_params['tracking_client']='REAL-CLIENT-NOT-ALLOWED'
        app.run();assert not app.exception and 'auth' not in app.session_state and 'role' not in app.session_state
        assert not app.radio
        login(app)
        app.radio[0].set_value('Tarjetas').run()
        next(b for b in app.button if b.label=='Autorizar' and not b.disabled).click().run()
        assert app.session_state[DATA]['cards'][1]['state']=='Autorizado'
        next(b for b in app.button if b.label=='Simular nueva revisión').click().run()
        assert app.session_state[DATA]['cards'][0]['state']=='En revisión'
        app.text_area[0].set_value('Cambio ficticio');button(app,'Pedir cambios').click().run()
        assert app.session_state[DATA]['cards'][0]['state']=='Cambios solicitados'
        app.radio[0].set_value('Pedidos').run();app.text_input[0].set_value('Pedido ficticio');button(app,'Simular pedido').click().run()
        assert len(app.session_state[DATA]['requests'])==1
        app.radio[0].set_value('Calendario').run();app.text_input[0].set_value('Título temporal');button(app,'Guardar en mi sesión').click().run()
        assert app.session_state[DATA]['pieces'][0]['title']=='Título temporal'
        app.radio[0].set_value('BI / Análisis').run();app.slider[0].set_value(50).run();assert app.metric[0].value=='207'
        app.radio[0].set_value('Reportes / PDF').run();assert not app.exception and app.get('download_button')
        app.query_params.clear();app.run();assert not app.exception and app.session_state[MODE]
        button(app,'Reiniciar ejemplo').click().run();assert app.session_state[DATA]==fresh()
        button(app,'Salir de la demo').click().run();assert GRANT not in app.session_state and DATA not in app.session_state
        assert app.session_state[MODE] and not app.radio
        login(app);assert app.session_state[DATA]==fresh()
        other=AppTest.from_file('app.py');other.query_params['demo']='interactive';other.run();assert not other.radio
        with patch('am_hub_demo_interactive.config',return_value=None):
            app.run();assert not app.radio and DATA not in app.session_state and GRANT not in app.session_state


def test_pdf_uses_only_session_and_filter():
    data=fresh();data['cards'][0]['title']='Only in this session'
    text=''.join(p.extract_text() for p in PdfReader(io.BytesIO(pdf_bytes(data,'Colegio Demo Norte'))).pages)
    assert 'Only in this session' in text and 'Datos ficticios' in text
    assert 'Preguntas frecuentes para el pase' not in text
    assert fresh()['cards'][0]['title']!='Only in this session'


def test_no_demo_falls_through_to_existing_entrypoint():
    import ast
    from pathlib import Path
    src=Path('app.py').read_text();tree=ast.parse(src)
    gate=tree.body[1]
    assert isinstance(gate,ast.If)
    from types import SimpleNamespace
    for query,state,expected in [({}, {}, False),({'demo':'interactive'},{},True),({}, {MODE:True},True),({'demo':'read-only'}, {},False)]:
        condition=eval(compile(ast.Expression(gate.test),'<route>','eval'),{'_demo_st':SimpleNamespace(query_params=query,session_state=state)})
        assert bool(condition)==expected
