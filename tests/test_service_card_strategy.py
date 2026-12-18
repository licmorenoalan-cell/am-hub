from pathlib import Path
import ast
import runpy
from streamlit.testing.v1 import AppTest

BASE = runpy.run_path(str(Path(__file__).with_name('test_client_home_requests_ui.py')))['APP']
SEED = '''    shared = dict(plan='Plan ficticio QA', description='Alcance compartido', goals=[dict(channel='Instagram', formats=['Feed'], label='Publicaciones de feed', target=3, mode='Fija', window='Semanal')])
    with db.begin() as conn:
        staff._save(conn,'service_card','service',0,dict(shared=shared,draft=dict(shared,plan='BORRADOR PRIVADO')))
    other=Editorial(db,Access('Other','staff',('Other',)),'Other')
    with db.begin() as conn:
        other._save(conn,'service_card','service',0,dict(shared=dict(shared,plan='OTRO CLIENTE'),draft={}))
    return client'''
APP = BASE.replace('    return client',SEED).replace("    render_inicio_cliente_ejecutivo('QA',show_balance=False,preview=False)", '''
    from am_hub_editorial_workspace_requests import calendar_view
    section=st.radio('Sección de ensayo', ['Inicio','Estrategia'])
    if section=='Inicio':
        render_inicio_cliente_ejecutivo('QA',show_balance=False,preview=False)
    else:
        calendar_view(repo_fixture,client_section='Estrategia',activity='Actividad ficticia')
''')


def test_real_home_to_strategy_once_and_shared_only():
    app=AppTest.from_string(APP).run(timeout=15)
    assert not app.exception
    text='\n'.join(x.value for x in app.markdown)
    assert 'Contenido contratado' not in text and 'Plan ficticio QA' not in text
    assert 'Piezas por aprobar' in text and 'Tarjetas en revisión' in text
    assert any(x.label=='Enviar solicitud' for x in app.button)
    app.radio[0].set_value('Estrategia').run()
    assert not app.exception
    text='\n'.join(x.value for x in app.markdown)
    assert text.count('aria-label="Contenido contratado"')==1
    assert text.index('Plan ficticio QA') < text.index('## Estrategia')
    assert 'Actividad ficticia' in text and 'Alcance compartido' in text
    assert 'BORRADOR PRIVADO' not in text and 'OTRO CLIENTE' not in text
    app.radio[0].set_value('Inicio').run()
    assert not any('Contenido contratado' in x.value for x in app.markdown)


def test_unshared_card_is_not_exposed():
    app=AppTest.from_string(APP.replace('dict(shared=shared,draft=dict(shared,plan=', 'dict(shared=None,draft=dict(shared,plan=')).run(timeout=15)
    app.radio[0].set_value('Estrategia').run()
    assert not app.exception
    text='\n'.join(x.value for x in app.markdown)
    assert 'Todavía no hay cantidades contratadas compartidas.' in text
    assert 'BORRADOR PRIVADO' not in text and 'Alcance compartido' not in text


def test_tenant_scope_still_denied():
    app=AppTest.from_string(APP.replace("repo_fixture=fixture()", "repo_fixture=fixture()\nrepo_fixture=Editorial(repo_fixture.engine,repo_fixture.access,'Other')")).run(timeout=15)
    assert app.exception  # repository rejects a tenant absent from the authenticated scope
    assert 'OTRO CLIENTE' not in '\n'.join(x.value for x in app.markdown)


def test_production_strategy_passes_existing_activity_lookup():
    nodes=ast.parse(Path('app.py').read_text()).body
    function=next(n for n in nodes if isinstance(n,ast.FunctionDef) and n.name=='render_editorial_module')
    source=ast.unparse(function)
    assert "marketing or client_section == 'Estrategia'" in source
    assert 'activity=activity' in source
