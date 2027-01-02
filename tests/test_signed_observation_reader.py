"""Synthetic keys/data only; no app scope, network or real endpoint."""
import copy
import hashlib
import secrets
import time
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import am_hub_signed_observation_reader as r


@pytest.fixture
def synthetic():
    issuer, worker, reader = (Ed25519PrivateKey.generate() for _ in range(3))
    recipient, ephemeral = X25519PrivateKey.generate(), X25519PrivateKey.generate()
    scope, revision, job = (r.token() for _ in range(3))
    lookup = secrets.token_bytes(32)
    now = int(time.time())
    window = "2030-01-01"  # synthetic opaque window, not a live app scope
    slot = r.slot_for(lookup, scope, revision, window)
    p = ["AMHUB-PERMIT-OUTER-V1", job, now, now+180, hashlib.sha256(r.raw(worker.public_key())).hexdigest(), "hold-only"]
    i = ["AMHUB-PERMIT-INNER-V1", job, scope, revision, now, now+180, "read"]
    obs = ["AMHUB-OBSERVATION-HOLD-V1", job, scope, revision, now, "read", "revision_requerida", ""]
    envelope = ["AMHUB-ENVELOPE-V1", job, now+180, r.b64(r.raw(ephemeral.public_key()))]
    nonce = secrets.token_bytes(12)
    envelope += [r.b64(nonce), r.b64(AESGCM(r.key(ephemeral.exchange(recipient.public_key()), job)).encrypt(
        nonce, r.canon([i, r.sign(issuer, i), obs, r.sign(worker, obs)]), r.canon(envelope)))]
    mapping = ["AMHUB-JOB-MAP-V1", slot, job, hashlib.sha256(r.canon(p)).hexdigest(), *p[2:5]]
    def response(q):
        return {"status":"OBSERVATION_ONLY", "mapping":mapping, "mapping_signature":r.sign(issuer,mapping),
                "packet":[p,r.sign(issuer,p),envelope,r.sign(worker,envelope)], "received":now, "read_nonce":q[0][3]}
    return dict(role="admin_general",scope=scope,revision=revision,window=window,lookup_key=lookup,
                reader=reader,issuer=issuer.public_key(),worker=worker.public_key(),recipient=recipient,
                transport=response,enabled=True)


def test_read_is_fresh_and_only_observation(synthetic):
    seen=[]
    def response(q):
        seen.append(q[0][3]); return synthetic["transport"](q)
    for _ in range(2):
        row=r.read_current(**dict(synthetic,transport=response))
        assert set(row)=={"label","state","observed","stale"}
        assert row["state"]=="revision_requerida" and not row["stale"]
    assert len(set(seen))==2


@pytest.mark.parametrize("overrides",[{"enabled":False},{"role":"cliente"},{"scope":None},
                                     {"revision":"wrong"},{"window":"2030-99-99"}])
def test_denies_before_transport(synthetic,overrides):
    transport=Mock()
    assert r.read_current(**dict(synthetic,transport=transport,**overrides)) is None
    transport.assert_not_called()


@pytest.mark.parametrize("change",["nonce","signature","ciphertext","job","scope","revision","recipient","cached","unavailable","historical"])
def test_fail_closed_or_historical(synthetic,change,monkeypatch):
    f=synthetic["transport"]
    if change=="scope": synthetic["scope"]=r.token()
    if change=="revision": synthetic["revision"]=r.token()
    if change=="recipient": synthetic["recipient"]=X25519PrivateKey.generate()
    cached=f(r.read_slot(synthetic["reader"],r.slot_for(synthetic["lookup_key"],synthetic["scope"],synthetic["revision"],synthetic["window"]),int(time.time())))
    def response(q):
        x=copy.deepcopy(f(q))
        if change=="nonce":x["read_nonce"]=r.token()
        if change=="signature":x["mapping_signature"]=r.b64(secrets.token_bytes(64))
        if change=="ciphertext":x["packet"][2][5]=r.b64(secrets.token_bytes(32))
        if change=="job":x["mapping"][2]=r.token()
        if change=="cached":return cached
        if change=="unavailable":return {"status":"HOLD"}
        return x
    if change=="historical":
        now=int(time.time())+181;monkeypatch.setattr(r.time,"time",lambda:now)
        assert r.read_current(**dict(synthetic,transport=response))["stale"] is True
    else:
        assert r.read_current(**dict(synthetic,transport=response)) is None


def test_keys_are_distinct(synthetic):
    transport=Mock()
    assert r.read_current(**dict(synthetic,transport=transport,issuer=synthetic["worker"])) is None
    assert r.read_current(**dict(synthetic,transport=transport,lookup_key=synthetic["reader"].private_bytes_raw())) is None
    transport.assert_not_called()


@pytest.mark.parametrize("origin",["http://fixture.invalid","https://fixture.invalid","https://fixture.fixture.workers.dev/extra",
                                    "https://fixture.fixture.workers.dev@fixture.invalid"])
def test_invalid_origin_no_network(origin,monkeypatch):
    opener=Mock()
    monkeypatch.setattr(r.urllib.request,"build_opener",opener)
    assert r.read_https(origin,[])=={"status":"HOLD"}
    opener.assert_not_called()

def test_https_declares_api_user_agent_keeps_strict_transport(monkeypatch):
    origin="https://fixture.fixture.workers.dev"
    response=Mock()
    response.__enter__=Mock(return_value=response)
    response.__exit__=Mock(return_value=False)
    response.read.return_value=b'{"status":"HOLD"}'
    response.geturl.return_value=origin+"/v1/read"
    opener=Mock(); opener.open.return_value=response
    factory=Mock(return_value=opener)
    monkeypatch.setattr(r.urllib.request,"build_opener",factory)
    assert r.read_https(origin,[])=={"status":"HOLD"}
    handlers=factory.call_args.args
    assert len(handlers)==3
    assert isinstance(handlers[0],r.NoRedirect)
    assert handlers[0].redirect_request(None,None,None,None,None,None) is None
    assert isinstance(handlers[1],r.urllib.request.HTTPSHandler)
    assert handlers[1]._context.check_hostname
    assert handlers[1]._context.verify_mode==r.ssl.CERT_REQUIRED
    assert isinstance(handlers[2],r.urllib.request.ProxyHandler)
    assert handlers[2].proxies=={}
    req=opener.open.call_args.args[0]
    assert req.get_method()=="POST" and req.full_url==origin+"/v1/read"
    assert req.get_header("User-agent")=="AMHub-observation/1.0"
    assert req.get_header("Cache-control")=="no-store"
    assert req.data==b"[]"
    assert opener.open.call_args.kwargs=={"timeout":8}
    response.geturl.return_value="https://other.fixture.workers.dev/v1/read"
    response.read.return_value=b'{"status":"OBSERVATION_ONLY"}'
    assert r.read_https(origin,[])=={"status":"HOLD"}
