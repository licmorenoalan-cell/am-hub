"""Opt-in OpenAI Responses adapter. No SDK dependency, redirects or automatic retries."""
import json
import urllib.request
from am_hub_bi_radar import POLICY, ZONES, TOPICS


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError('Redirect refused')


class OpenAIResearch:
    def __init__(self, key, model, opener=None):
        if not key or not model:raise ValueError('Proveedor sin configurar.')
        self._key,self.model=key,model
        self._opener=opener or urllib.request.build_opener(NoRedirect())

    def research(self, *, zone, topic):
        if zone not in ZONES or topic not in TOPICS:raise ValueError('Consulta fuera del catálogo público.')
        payload=dict(model=self.model,store=False,instructions=POLICY,
                     input=json.dumps({'zone':zone,'topic':topic},ensure_ascii=False),
                     tools=[{'type':'web_search'}],tool_choice='required',max_tool_calls=2,max_output_tokens=2400,
                     include=['web_search_call.action.sources'])
        request=urllib.request.Request('https://api.openai.com/v1/responses',
            data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+self._key,'Content-Type':'application/json'},method='POST')
        with self._opener.open(request,timeout=30) as response:
            raw=response.read(1_000_001)
        if len(raw)>1_000_000:raise ValueError('Respuesta demasiado grande.')
        value=json.loads(raw)
        if value.get('status')!='completed':raise ValueError('Respuesta incompleta.')
        citations=[];texts=[]
        for item in value.get('output',[]):
            if item.get('type')=='web_search_call':
                citations.extend(s['url'] for s in item.get('action',{}).get('sources',[]) if isinstance(s,dict) and 'url' in s)
            if item.get('type')=='message':
                for part in item.get('content',[]):
                    if part.get('type')=='output_text':
                        texts.append(part['text'])
                        citations.extend(a['url'] for a in part.get('annotations',[]) if a.get('type')=='url_citation')
        doc=json.loads(''.join(texts))
        return {'findings':doc.get('findings',[]),'citations':citations}


def configured_provider(config):
    """Called by the app with its own secure config, never by an API caller.
    No credential is accessed until every non-sensitive activation gate is explicit.
    """
    if (config.get('enabled') is not True or config.get('budget_approved') is not True
            or config.get('public_research_only') is not True or config.get('provider')!='openai'
            or not config.get('model')):
        return None
    return OpenAIResearch(config.get('api_key',''),config['model'])
