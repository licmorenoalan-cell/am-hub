"""Exercise the actual WSGI entry point using only synthetic DB/host/transport."""
import io
import json
from datetime import timedelta
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
import pytest
from test_review_digest import setup
from am_hub_editorial import now, Editorial, Access
from am_hub_review_gateway import ReviewGateway, Operator
from am_hub_tracking_mail import Recipient
from am_hub_editorial_tracking_resources import save_tracking

CLIENT='00000000-0000-4000-8000-000000000001'
OTHER='00000000-0000-4000-8000-000000000002'

@pytest.fixture
def gateway(setup):
    r,s,a,ids=setup
    state={'active':True, 'send':True, 'expires':now()+timedelta(minutes=30)}
    def auth(header):
        return Operator(r.access.name,state['expires']) if header=='Bearer fictional-operator' and state['active'] else None
    def permits(subject,client,action):
        return subject==r.access.name and client==CLIENT and (action!='review.send' or state['send'])
    g=ReviewGateway(auth,permits,lambda subject,client:r if client==CLIENT else None)
    return g,state,r,s,a,ids


def call(g,path,data,auth='Bearer fictional-operator'):
    raw=json.dumps(data).encode();seen=[]
    result=g({'REQUEST_METHOD':'POST','PATH_INFO':'/review/'+path,'CONTENT_TYPE':'application/json',
        'CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw),'HTTP_AUTHORIZATION':auth},
        lambda status,headers:seen.append((status,headers)))
    assert ('Cache-Control','no-store') in seen[0][1]
    return int(seen[0][0][:3]),json.loads(b''.join(result))


def preview(g,key='request-fictional-0001'):
    code,p=call(g,'preview',dict(client_id=CLIENT,request_id=key));assert code==200,p
    return p


def confirm(g,p,**overrides):
    data=dict(client_id=CLIENT,preview_id=p['preview_id'],fingerprint=p['fingerprint'],confirm=True)
    data.update(overrides)
    return call(g,'confirm',data)


def test_http_preview_confirm_recovery_and_restart(gateway):
    g,state,r,s,a,ids=gateway
    p=preview(g);assert not s and len(p['preview']['cards'])==2
    assert preview(g)==p
    assert confirm(g,p)==(200,{'preview_id':p['preview_id'],'status':'sent'})
    # New gateway instance, same persistent DB; lost HTTP response never duplicates.
    restarted=ReviewGateway(g.authenticate,g.permitted,g.repository)
    assert confirm(restarted,p)[1]['status']=='sent' and len(s)==1
    assert call(restarted,'outcome',dict(client_id=CLIENT,preview_id=p['preview_id']))[1]['status']=='sent'
    assert call(g,'preview',dict(client_id=CLIENT,request_id='new-request-00000002'))[0]==400
    with r.engine.connect() as c:
        _,doc=r._read(c,'review_digest',p['preview_id'])
    assert doc['actor']==r.access.name and doc['host_client_id']==CLIENT
    assert doc['origin']=='review-gateway-v1' and doc['prepared_at']
    assert 'fictional-operator' not in json.dumps(doc)


@pytest.mark.parametrize('auth',['', 'Bearer wrong', '{"verified":true,"actor":"internal-test"}'])
def test_forged_identity_never_reads(gateway,auth):
    g,*_=gateway
    g.repository=lambda *args:pytest.fail('unauthenticated repository access')
    assert call(g,'preview',dict(client_id=CLIENT,request_id='request-0000000001'),auth)[0]==403


def test_unconfigured_host_closed():
    assert call(ReviewGateway(),'preview',dict(client_id=CLIENT,request_id='request-0000000001'))[0]==403


def test_scope_actor_and_permission_revocation(gateway):
    g,state,r,s,a,ids=gateway;p=preview(g)
    assert confirm(g,p,client_id=OTHER)[0]==403
    state['send']=False;assert confirm(g,p)[0]==403
    state['send']=True;state['active']=False;assert confirm(g,p)[0]==403
    state['active']=True;state['expires']=now()-timedelta(seconds=1);assert confirm(g,p)[0]==403
    state['expires']=now()+timedelta(minutes=1)
    # Another authenticated operator with read/send permissions still cannot use A's preview.
    g.authenticate=lambda _:Operator('second-operator',state['expires'])
    g.permitted=lambda *args:True
    other=Editorial(r.engine,Access('second-operator','staff',(r.client,)),r.client)
    other.tracking_mail=r.tracking_mail;other.review_actor_check=lambda:True
    g.repository=lambda *args:other
    assert confirm(g,p)[0]==403 and not s


@pytest.mark.parametrize('change',['text','recipient','contact_name','link','state','expiry'])
def test_drift_rejected_without_send(gateway,change):
    g,state,r,s,a,ids=gateway;p=preview(g)
    if change=='recipient':a.clear()
    elif change=='contact_name':a[0]=replace(a[0],name='Different')
    else:
        with r.engine.begin() as c:
            if change=='expiry':
                v,d=r._read(c,'review_digest',p['preview_id']);d['expires']=(now()-timedelta(seconds=1)).isoformat()
                r._save(c,'review_digest',p['preview_id'],v,d)
            else:
                i=ids[0][0];v,d=r._read(c,'tracking',i)
                if change=='text':d['shared']['title']='Changed title'
                elif change=='state':d['draft']['state']='Borrador'
                else:d['shared_resources']=[{'url':'https://example.com/view','label':'Changed'}]
                r._save(c,'tracking',i,v,d)
    assert confirm(g,p)[0] in (403,409) and not s


@pytest.mark.parametrize('overrides',[{'fingerprint':None},{'fingerprint':'0'*64},{'confirm':False},{'to':'stranger@example.com'},{'actor':'admin'}])
def test_exact_confirmation_contract(gateway,overrides):
    g,state,r,s,a,ids=gateway;p=preview(g)
    assert confirm(g,p,**overrides)[0] in (400,409) and not s


def test_shared_only_and_no_contact_no_send(gateway):
    g,state,r,s,a,ids=gateway
    with r.engine.begin() as c:
        v,d=r._read(c,'tracking',ids[0][0]);d['draft']['title']='PRIVATE';d['private_notes']='SECRET'
        r._save(c,'tracking',ids[0][0],v,d)
    save_tracking(r,'UNSHARED','En revisión',None,'private update','',None,'private action')
    p=preview(g);assert 'PRIVATE' not in json.dumps(p) and 'SECRET' not in json.dumps(p)
    assert 'UNSHARED' not in json.dumps(p) and len(p['preview']['cards'])==2
    a.append(Recipient('other','other@example.com','Other',True,True))
    assert preview(g)==p
    a.clear()
    assert call(g,'preview',dict(client_id=CLIENT,request_id='request-0000000002'))[0]==403 and not s


def test_uncertain_no_retry_and_parallel_confirm(gateway):
    g,state,r,s,a,ids=gateway
    def lost(payload,key):s.append(key);raise TimeoutError('do not log')
    r.tracking_mail=replace(r.tracking_mail,sender=lost)
    p=preview(g)
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:confirm(g,p),range(2)))
    assert len(s)==1
    assert confirm(g,p)[1]['status']=='uncertain'
    assert call(g,'outcome',dict(client_id=CLIENT,preview_id=p['preview_id']))[1]['status']=='uncertain'


def test_failure_before_claim_rolls_back(gateway,monkeypatch):
    g,state,r,s,a,ids=gateway;p=preview(g)
    original=Editorial._save
    def fail(self,conn,kind,ident,rev,body):
        if kind=='review_digest' and body['status']=='sending':raise RuntimeError('synthetic failure')
        return original(self,conn,kind,ident,rev,body)
    monkeypatch.setattr(Editorial,'_save',fail)
    assert confirm(g,p)[0]==503 and not s
    assert r._list('digest_mark')==[]
    assert call(g,'outcome',dict(client_id=CLIENT,preview_id=p['preview_id']))[1]['status']=='preview'


def test_ambiguous_verified_contact_denied(gateway):
    g,state,r,s,a,ids=gateway
    a.append(replace(a[0],subject='another-linked-account'))
    assert call(g,'preview',dict(client_id=CLIENT,request_id='request-0000000001'))[0]==403
    assert not s and r._list('review_digest')==[]


def test_concurrent_preview_recovers_same_request(gateway):
    g,state,r,s,a,ids=gateway
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda _:call(g,'preview',dict(client_id=CLIENT,request_id='request-0000000001')),range(2)))
    assert any(code==200 for code,p in results)
    p=preview(g,'request-0000000001')
    assert len(r._list('review_digest'))==1 and not s
    assert all(x['preview_id']==p['preview_id'] for code,x in results if code==200)


def test_http_loopback_actual_entrypoint(gateway):
    """Real HTTP parser + WSGI app; temporary loopback, mock auth/mail, synthetic DB."""
    import http.client
    from threading import Thread
    from wsgiref.simple_server import make_server, WSGIRequestHandler
    g,state,r,s,a,ids=gateway
    class QuietHandler(WSGIRequestHandler):
        def log_message(self,*args):pass
    server=make_server('127.0.0.1',0,g,handler_class=QuietHandler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    client=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    def request(path,data):
        raw=json.dumps(data)
        client.request('POST','/review/'+path,raw,{'Content-Type':'application/json','Authorization':'Bearer fictional-operator'})
        response=client.getresponse();return response.status,json.loads(response.read())
    try:
        code,p=request('preview',dict(client_id=CLIENT,request_id='http-request-000001'))
        assert code==200 and len(p['preview']['cards'])==2 and not s
        command=dict(client_id=CLIENT,preview_id=p['preview_id'],fingerprint=p['fingerprint'],confirm=True)
        assert request('confirm',command)[1]['status']=='sent'
        assert request('confirm',command)[1]['status']=='sent' and len(s)==1
        state['active']=False
        assert request('outcome',dict(client_id=CLIENT,preview_id=p['preview_id']))[0]==403
    finally:
        client.close();server.shutdown();server.server_close();thread.join(5)
    assert not thread.is_alive()


def test_revocation_during_request_before_repository_reads(gateway):
    g,state,r,s,a,ids=gateway
    def resolve(subject,client):
        state['active']=False
        return r
    g.repository=resolve
    assert call(g,'preview',dict(client_id=CLIENT,request_id='request-0000000001'))[0]==403
    assert r._list('review_digest')==[] and not s


def test_production_default_gate_still_closed(gateway):
    g,state,r,s,a,ids=gateway
    r.tracking_mail=replace(r.tracking_mail,enabled=False)
    assert call(g,'preview',dict(client_id=CLIENT,request_id='request-0000000001'))[0]==403
    assert not s and r._list('review_digest')==[]
