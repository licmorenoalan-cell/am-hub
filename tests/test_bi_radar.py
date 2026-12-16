import io
import json
from uuid import uuid4
from unittest.mock import Mock
import pytest
from sqlalchemy import create_engine
from am_hub_editorial import META, Conflict
from am_hub_bi import BI
from am_hub_bi_radar import Radar, ZONES, TOPICS
from am_hub_bi_radar_provider import OpenAIResearch, configured_provider


def result():
    return {'findings':[{'kind':'Hecho citado','text':'Public aggregate evidence','url':'https://example.com/report'},
                        {'kind':'Inferencia','text':'Inference pending review','url':'https://example.org/research'}],
            'citations':['https://example.com/report','https://example.org/research']}

@pytest.fixture
def setup(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'radar.db'));META.create_all(engine)
    user={'username':'internal','role':'admin_general','cliente':''}
    service=BI(engine,lambda:dict(user),'PRIVATE_CLIENT_DO_NOT_SEND')
    service.configure(True,[{'name':'PRIVATE_SITE_DO_NOT_SEND','members':['client']},{'name':'Site B','members':['client']}],0)
    provider=Mock();provider.research.return_value=result()
    return service,user,provider,Radar(service,provider,True)


def test_public_only_request_idempotency_and_quota(setup):
    service,user,provider,radar=setup;site='PRIVATE_SITE_DO_NOT_SEND';command=uuid4().hex
    doc=radar.run(site,ZONES[0],TOPICS[0],command)
    assert len(doc['findings'])==2
    provider.research.assert_called_once_with(zone=ZONES[0],topic=TOPICS[0])
    assert 'PRIVATE' not in str(provider.mock_calls)
    assert radar.run(site,ZONES[0],TOPICS[0],command)==doc
    assert provider.research.call_count==1
    with pytest.raises(Conflict):radar.run(site,ZONES[1],TOPICS[0],command)
    radar.run('Site B',ZONES[0],TOPICS[0],uuid4().hex)
    radar.run(site,ZONES[0],TOPICS[0],uuid4().hex)
    with pytest.raises(PermissionError):radar.run('Site B',ZONES[0],TOPICS[0],uuid4().hex)
    assert provider.research.call_count==3


def test_permissions_revocation_and_host_disabled(setup):
    service,user,provider,radar=setup;site='PRIVATE_SITE_DO_NOT_SEND'
    with pytest.raises(PermissionError):Radar(service,provider,False).run(site,ZONES[0],TOPICS[0],uuid4().hex)
    with pytest.raises(ValueError):radar.run(site,'someone@example.com',TOPICS[0],uuid4().hex)
    with pytest.raises(ValueError):radar.run(site,ZONES[0],'private student details',uuid4().hex)
    user.update(username='client',role='cliente',cliente=service.client)
    with pytest.raises(PermissionError):radar.drafts(site)
    with pytest.raises(PermissionError):radar.run(site,ZONES[0],TOPICS[0],uuid4().hex)
    assert not provider.research.called
    user.update(username='internal',role='admin_general',cliente='')
    def revoke(**kwargs):
        service.configure(False,[{'name':site,'members':['client']}],1)
        return result()
    provider.research.side_effect=revoke
    with pytest.raises(PermissionError):radar.run(site,ZONES[0],TOPICS[0],uuid4().hex)
    with pytest.raises(PermissionError):radar.drafts(site)
    service.configure(True,[{'name':site,'members':['client']}],2)
    assert radar.drafts(site)[0][2]['findings']==[]


@pytest.mark.parametrize('answer',[
 {'findings':[],'citations':[]},
 {'findings':[result()['findings'][0]],'citations':result()['citations']},
 {'findings':[dict(result()['findings'][0],url='https://invented.example.com')], 'citations':result()['citations']},
 {'findings':[dict(result()['findings'][0],text='Write to person@example.com')], 'citations':result()['citations']},
 {'findings':[dict(result()['findings'][0],url='http://127.0.0.1')], 'citations':['http://127.0.0.1']},
])
def test_missing_unsafe_or_unverified_sources_not_presented_as_research(setup,answer):
    _,_,provider,radar=setup;provider.research.return_value=answer
    output=radar.run('PRIVATE_SITE_DO_NOT_SEND',ZONES[0],TOPICS[0],uuid4().hex)
    assert output['findings']==[]


def test_timeout_consumed_no_blind_retry(setup):
    _,_,provider,radar=setup;provider.research.side_effect=TimeoutError('sensitive error never persisted')
    command=uuid4().hex
    doc=radar.run('PRIVATE_SITE_DO_NOT_SEND',ZONES[0],TOPICS[0],command)
    assert 'sensitive' not in str(doc) and doc['findings']==[]
    radar.run('PRIVATE_SITE_DO_NOT_SEND',ZONES[0],TOPICS[0],command)
    assert provider.research.call_count==1


def test_provider_contract_no_secret_on_disabled_gate():
    class Config(dict):
        def get(self,key,*args):
            if key=='api_key':raise AssertionError('credential must not be accessed')
            return super().get(key,*args)
    assert configured_provider(Config(enabled=False)) is None
    response=Mock();response.read.return_value=json.dumps({'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':json.dumps({'findings':result()['findings']}),'annotations':[{'type':'url_citation','url':u} for u in result()['citations']]}]}]}).encode()
    opener=Mock();opener.open.return_value.__enter__=Mock(return_value=response);opener.open.return_value.__exit__=Mock(return_value=False)
    provider=OpenAIResearch('synthetic-not-a-key','synthetic-model',opener)
    assert provider.research(zone=ZONES[0],topic=TOPICS[0])==result()
    request=opener.open.call_args.args[0];body=json.loads(request.data)
    assert request.full_url=='https://api.openai.com/v1/responses'
    assert body['store'] is False and body['max_tool_calls']==2
    assert body['tools']==[{'type':'web_search'}] and opener.open.call_args.kwargs['timeout']==30
    assert 'no confiables' in body['instructions']
    assert json.loads(body['input'])=={'zone':ZONES[0],'topic':TOPICS[0]}


def test_ui_default_off_and_simulated_review_pdf(setup):
    from streamlit.testing.v1 import AppTest
    service,_,provider,_=setup
    def entry():
        import streamlit as st
        from am_hub_bi_radar_ui import render_radar
        render_radar(st.session_state['service'],'PRIVATE_SITE_DO_NOT_SEND',st.session_state.get('provider'),st.session_state.get('enabled',False))
    app=AppTest.from_function(entry);app.session_state['service']=service
    app.run();assert not app.exception
    assert next(b for b in app.button if b.label=='Investigar ahora').disabled
    app.session_state['provider']=provider;app.session_state['enabled']=True
    app.run();next(b for b in app.button if b.label=='Investigar ahora').click().run()
    assert not app.exception and provider.research.call_count==1
    assert any('Descargar borrador PDF' in m.value for m in app.markdown)
    next(b for b in app.button if b.label=='Marcar revisión interna').click().run()
    assert not app.exception and provider.research.call_count==1
    assert 'Revisado internamente' in ' '.join(c.value for c in app.caption)

def test_real_bi_entry_radar_closed_and_tenant_site_isolation(setup):
    from streamlit.testing.v1 import AppTest
    from unittest.mock import patch
    service,_,provider,radar=setup
    radar.run('PRIVATE_SITE_DO_NOT_SEND',ZONES[0],TOPICS[0],uuid4().hex)
    assert radar.drafts('Site B')==[]
    other=BI(service.engine,service.identity,'Another client')
    other.configure(True,[{'name':'Site B','members':[]}],0)
    assert Radar(other,provider,True).drafts('Site B')==[]
    def entry():
        import streamlit as st
        from am_hub_bi_ui import render
        render(st.session_state['service'])
    app=AppTest.from_function(entry);app.session_state['service']=service
    with patch('streamlit.secrets',{}):
        app.run();app.radio[0].set_value('Radar de entorno').run()
        assert not app.exception
        assert next(b for b in app.button if b.label=='Investigar ahora').disabled
    assert provider.research.call_count==1

def test_inflight_duplicate_never_starts_second_provider_call(setup):
    import threading
    _,_,provider,radar=setup
    entered=threading.Event();release=threading.Event();failures=[]
    def pending(**kwargs):
        entered.set()
        if not release.wait(5):raise TimeoutError()
        return result()
    provider.research.side_effect=pending
    command=uuid4().hex;site='PRIVATE_SITE_DO_NOT_SEND'
    def first():
        try:radar.run(site,ZONES[0],TOPICS[0],command)
        except Exception as exc:failures.append(type(exc).__name__)
    worker=threading.Thread(target=first);worker.start()
    try:
        assert entered.wait(5)
        duplicate=radar.run(site,ZONES[0],TOPICS[0],command)
        assert 'incierto' in duplicate['status'] and duplicate['findings']==[]
        assert provider.research.call_count==1
    finally:release.set();worker.join(5)
    assert not worker.is_alive() and not failures
