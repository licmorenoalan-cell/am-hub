"""Optional signed observation reader.
Only trusted server code may supply authorized opaque scope, current revision,
independent keys and fixed transport. No key loading, scope derivation, write,
issuance, scheduling, application integration or live endpoint configuration.
"""
import hmac
from datetime import date
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
import json, re, hashlib, time, secrets, base64, ssl, urllib.request
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey,X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from cryptography.exceptions import InvalidSignature,InvalidTag
MAX=16384; RETAIN=7*86400; STATES={'revision_requerida','sesion_pausada'}
def canon(x): return json.dumps(x,separators=(',',':'),ensure_ascii=True).encode('ascii')
def b64(x): return base64.urlsafe_b64encode(x).rstrip(b'=').decode('ascii')
def unb(x,n=None):
    if type(x) is not str or not re.fullmatch(r'[-_A-Za-z0-9]+',x): raise ValueError('HOLD')
    a=base64.urlsafe_b64decode(x+'='*((-len(x))%4))
    if b64(a)!=x or (n is not None and len(a)!=n): raise ValueError('HOLD')
    return a
def raw(k): return k.public_bytes(Encoding.Raw,PublicFormat.Raw)
def hexv(x): return type(x) is str and re.fullmatch(r'[a-f0-9]{64}',x) is not None
def key(shared,jti): return HKDF(algorithm=hashes.SHA256(),length=32,salt=bytes.fromhex(jti),info=b'AMHUB-RECEIPT-ENVELOPE-V1').derive(shared)
def sign(k,v): return b64(k.sign(canon(v)))
def check(k,v,s): k.verify(unb(s,64),canon(v))
def token(): return secrets.token_hex(32)

def validate_grant(grant,issuer,worker_public,now):
    p,ps,i,ips=grant
    if (type(p) is not list or len(p)!=6 or p[0]!='AMHUB-PERMIT-OUTER-V1' or not hexv(p[1])
        or type(p[2]) is not int or type(p[3]) is not int or not p[2]<=now<=p[3] or not 0<p[3]-p[2]<=180
        or p[4]!=hashlib.sha256(raw(worker_public)).hexdigest() or p[5]!='hold-only'
        or type(i) is not list or len(i)!=7 or i[0]!='AMHUB-PERMIT-INNER-V1' or i[1]!=p[1]
        or not hexv(i[2]) or not hexv(i[3]) or i[4:6]!=p[2:4] or i[6]!='read'):
        raise ValueError('HOLD')
    check(issuer,p,ps);check(issuer,i,ips)
    return p,ps,i,ips
def verify_observation(response,*,issuer,worker,recipient,role,allowed_scope,current_revision,expected_job,now):
    """Return only non-ledger HOLD observation. Caller derives scope/revision/job from full authenticated inventory."""
    if role!='admin_general' or not all(hexv(x) for x in (allowed_scope,current_revision,expected_job)): return None
    try:
        if set(response)!={'status','packet','received'} or response['status']!='OBSERVATION_ONLY':return None
        t=response['received'];p,ps,e,es=response['packet']
        if type(t) is not int or not now-RETAIN<=t<=now or p[1]!=expected_job or type(e) is not list or len(e)!=6 or e[:3]!=['AMHUB-ENVELOPE-V1',expected_job,p[3]]:return None
        check(issuer,p,ps);check(worker,e,es)
        ep=X25519PublicKey.from_public_bytes(unb(e[3],32))
        inner=json.loads(AESGCM(key(recipient.exchange(ep),expected_job)).decrypt(unb(e[4],12),unb(e[5]),canon(e[:4])))
        i,ips,r,rs=inner
        validate_grant([p,ps,i,ips],issuer,worker,t)
        check(worker,r,rs)
        if (type(r) is not list or len(r)!=8 or r[:4]!=['AMHUB-OBSERVATION-HOLD-V1',expected_job,allowed_scope,current_revision]
            or i[2:4]!=[allowed_scope,current_revision] or type(r[4]) is not int or not p[2]<=r[4]<=min(t,p[3])
            or r[5]!='read' or r[6] not in STATES or r[7]!=''):return None
        return {'label':'Observación local firmada · pendiente revisión','state':r[6],'observed':r[4],'stale':now-r[4]>86400}
    except (ValueError,TypeError,KeyError,IndexError,InvalidSignature,InvalidTag,OverflowError):return None

def slot_for(lookup_key,scope,revision,window):
    if type(lookup_key) is not bytes or len(lookup_key)!=32 or not hexv(scope) or not hexv(revision) or type(window) is not str or len(window)!=10:raise ValueError("HOLD")
    if date.fromisoformat(window).isoformat()!=window:raise ValueError("HOLD")
    return hmac.new(lookup_key,canon(["AMHUB-MAILBOX-SLOT-V1",scope,revision,window]),hashlib.sha256).hexdigest()

def read_slot(reader,slot,now):
    if not hexv(slot) or type(now) is not int:raise ValueError("HOLD")
    a=["AMHUB-READ-SLOT-V1",slot,now,token()]
    return [a,sign(reader,a)]

def _verify_fresh_response(response,*,issuer,worker,recipient,lookup_key,role,scope,revision,window,now,read_request,reader_public,enabled=False):
    # Caller must derive current exact scope from full authenticated server inventory.
    if enabled is not True or role!="admin_general":return None
    try:
        slot=slot_for(lookup_key,scope,revision,window)
        if set(response)!={"status","mapping","mapping_signature","packet","received","read_nonce"}:return None
        q,qs=read_request
        if (type(q) is not list or len(q)!=4 or q[:2]!=["AMHUB-READ-SLOT-V1",slot] or type(q[2]) is not int
                or not 0<=now-q[2]<=30 or not hexv(q[3]) or response["read_nonce"]!=q[3]):return None
        check(reader_public,q,qs)
        m=response["mapping"];p=response["packet"][0]
        if type(m) is not list or len(m)!=7 or m[:2]!=["AMHUB-JOB-MAP-V1",slot] or not hexv(m[2]):return None
        check(issuer,m,response["mapping_signature"])
        if m[2]!=p[1] or m[3]!=hashlib.sha256(canon(p)).hexdigest() or m[4:7]!=p[2:5]:return None
        result=verify_observation({k:response[k] for k in ("status","packet","received")},issuer=issuer,worker=worker,recipient=recipient,role=role,allowed_scope=scope,current_revision=revision,expected_job=m[2],now=now)
        if result is not None and now>m[5]:
            result.update(label="Observación local histórica firmada · pendiente revisión",stale=True)
        return result
    except Exception:return None

def read_current(*, role, scope, revision, window, lookup_key, reader, issuer,
                 worker, recipient, transport, enabled=False):
    """One fresh read only. Future trusted adapter must use exact approved TLS endpoint.
    Never pass cached responses. No public UI caller may supply transport or scope.
    """
    if enabled is not True or role!="admin_general":return None
    try:
        # Keep independent reader/recipient/lookup secrets and issuer/worker keys.
        if len({reader.private_bytes_raw(),recipient.private_bytes_raw(),lookup_key})!=3:return None
        if len({raw(reader.public_key()),raw(issuer),raw(worker)})!=3:return None
        slot=slot_for(lookup_key,scope,revision,window)
        request=read_slot(reader,slot,int(time.time()))
        response=transport(request) # fixed trusted no-cache TLS POST adapter; fixture injection only
        return _verify_fresh_response(response,issuer=issuer,worker=worker,recipient=recipient,
            lookup_key=lookup_key,role=role,scope=scope,revision=revision,window=window,
            now=int(time.time()),read_request=request,reader_public=reader.public_key(),enabled=True)
    except Exception:return None

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def read_https(origin,request):
    """One exact private, configured workers.dev origin, POST read only.
    No redirects, proxies, UI URLs, caching or fallback. TLS system verification.
    """
    if not isinstance(origin,str) or not re.fullmatch(r"https://[a-z0-9][a-z0-9-]{0,62}\.[a-z0-9][a-z0-9-]{0,62}\.workers\.dev",origin):
        return {"status":"HOLD"}
    data=canon(request)
    if len(data)>MAX:return {"status":"HOLD"}
    opener=urllib.request.build_opener(NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()),urllib.request.ProxyHandler({}))
    try:
        req=urllib.request.Request(origin+"/v1/read",data=data,headers={"Content-Type":"application/json","Cache-Control":"no-store","User-Agent":"AMHub-observation/1.0"},method="POST")
        with opener.open(req,timeout=8) as response:
            body=response.read(MAX+1)
            if len(body)>MAX or response.geturl()!=origin+"/v1/read":return {"status":"HOLD"}
            return json.loads(body)
    except Exception:return {"status":"HOLD"}
