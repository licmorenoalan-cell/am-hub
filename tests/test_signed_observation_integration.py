"""Local synthetic protocol fixture only; optional crypto/no actual keys/network."""
import json
from copy import deepcopy
from datetime import datetime
import os
from pathlib import Path
import subprocess
import secrets
import sys
import pytest
from test_fiscal_acquisition_queue import snapshot,iva
from am_hub_fiscal_stage_key import ART,stage_card_key
from am_hub_signed_observation_ui import resolve_current
from am_hub_fiscal_progress_ui import render

def base():
    s=snapshot(iva()); name=s["clients"][0]["cliente"]
    key=stage_card_key(s["profiles"][0]["id"],s["tasks"][0]["id"],"IVA","MENSUAL","NACIONAL","2026-12")
    return s,name,key

class UI:
    def __init__(self,role="admin_general"):
        self.session_state={"role":role,"auth":True,"logged_in":True,"username":"fixture-admin"}
        self.text=[];self.tables=[]
    def subheader(self,x):self.text.append(x)
    def caption(self,x):self.text.append(x)
    def info(self,x):self.text.append(x)
    def warning(self,x):self.text.append(x)
    def markdown(self,x):self.text.append(x)
    def selectbox(self,label,opts,**kw):return "2026-12" if label=="Período fiscal" else "Cliente ficticio A"
    def dataframe(self,rows,**kw):self.tables.append(rows)

def test_disabled_no_keys_no_network(monkeypatch):
    import am_hub_fiscal_upcoming_store as store
    s,_,_=base();monkeypatch.setattr(store,"snapshot_upcoming",lambda _:s)
    monkeypatch.delenv("AMHUB_FISCAL_MAILBOX_VIEW",raising=False)
    monkeypatch.delenv("AMHUB_FISCAL_STATUS_LEDGER",raising=False)
    ui=UI();render(ui,object(),active_admin=lambda _:pytest.fail("disabled checked admin"))
    assert not any("Observaciones locales" in x for x in ui.text)
    assert ui.tables[0][0]["DDJJ/acuse"]=="No verificado"
    ui=UI("cliente");render(ui,object(),active_admin=lambda _:pytest.fail("wrong admin"))
    assert ui.text==[]

def test_exact_scope_and_missing_keys(monkeypatch):
    import am_hub_fiscal_upcoming_store as store
    s,name,key=base();monkeypatch.setattr(store,"snapshot_upcoming",lambda _:s)
    monkeypatch.setenv("AMHUB_FISCAL_MAILBOX_VIEW","1");monkeypatch.setenv("AMHUB_FISCAL_MAILBOX_STAGE_KEY",key)
    monkeypatch.delenv("AMHUB_FISCAL_STATUS_LEDGER",raising=False)
    monkeypatch.delenv("AMHUB_FISCAL_MAILBOX_READER_PRIVATE",raising=False)
    ui=UI();render(ui,object(),active_admin=lambda _:True)
    assert any("Observación local no verificada" in x for x in ui.text)
    assert ui.tables[0][0]["Pago"]=="No verificado"
    now=datetime(2027,1,1,10,tzinfo=ART)
    args=dict(role="admin_general",allowed={name},selected_client=name,selected_period="2026-12",now=now,key=key)
    assert resolve_current(s,**args)
    assert resolve_current(s,**dict(args,official_available=False)) is None
    assert resolve_current(s,**dict(args,role="cliente")) is None
    assert resolve_current(s,**dict(args,selected_period="2026-11")) is None
    assert resolve_current(s,**dict(args,key="f"*64)) is None
    assert resolve_current(s,**dict(args,selected_client="Otro")) is None
    for mutate in (lambda x:x["profiles"][0].update(condicion_iva="Monotributo"),lambda x:x["tasks"][0].update(fecha_limite="2027-01-31"),lambda x:x["tasks"].append(dict(x["tasks"][0],id="dup"))):
        copy=deepcopy(s);mutate(copy)
        try: result=resolve_current(copy,**args)
        except (ValueError,TypeError,PermissionError):result=None
        assert result is None

def test_actual_render_miniflare_loopback(monkeypatch):
    # Explicit local fixture only, not CI by default or a production adapter.
    if os.getenv("AMHUB_TEST_MAILBOX_LOCAL_EMULATOR")!="1":pytest.skip("review-only emulator fixture")
    crypto=pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,NoEncryption
    from am_hub_signed_observation_reader import b64,raw
    import am_hub_signed_observation_reader as mc
    import am_hub_fiscal_upcoming_store as store
    from mapping import authorize_mapping,revoke
    from client import pack_hold
    s,name,key=base();now=datetime.now(ART)
    stage,rev,day,_=resolve_current(s,role="admin_general",allowed={name},selected_client=name,selected_period="2026-12",now=now,key=key)
    I,W,R=(Ed25519PrivateKey.generate() for _ in range(3));X=X25519PrivateKey.generate();lookup=secrets.token_bytes(32)
    def priv(k):return b64(k.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
    stamp=int(now.timestamp());grant,mapping=authorize_mapping(I,W.public_key(),lookup,scope=stage,revision=rev,window=day,now=stamp,consent=True)
    packet=pack_hold(grant,I.public_key(),W,X.public_key(),observed=stamp,state="revision_requerida",now=stamp)
    env={n:b64(raw(k.public_key())) for n,k in [("ISSUER_PUBLIC",I),("WORKER_PUBLIC",W),("READER_PUBLIC",R)]}
    for n,v in dict(VIEW="1",STAGE_KEY=key,READER_PRIVATE=priv(R),RECIPIENT_PRIVATE=priv(X),LOOKUP_KEY=b64(lookup),
      ISSUER_PUBLIC=env["ISSUER_PUBLIC"],WORKER_PUBLIC=env["WORKER_PUBLIC"],ORIGIN="https://fixture.fixture.workers.dev").items():
        monkeypatch.setenv("AMHUB_FISCAL_MAILBOX_"+n,v)
    monkeypatch.delenv("AMHUB_FISCAL_STATUS_LEDGER",raising=False)
    monkeypatch.setattr(store,"snapshot_upcoming",lambda _:s)
    harness=Path(os.environ["AMHUB_TEST_MAILBOX_HARNESS"])
    seen=[]
    revoke_packet=revoke(I,mapping[0][1],mapping[0][2],stamp)
    mode={"revoke":False,"tamper":False,"stale":False}
    def local_transport(origin,request):
        assert origin=="https://fixture.fixture.workers.dev"
        seen.append(request)
        q={"env":env,"mapping":mapping,"packet":packet,"request":request,"revoke":revoke_packet if mode["revoke"] else None}
        proc=subprocess.run(["node",str(harness)],cwd=harness.parent,input=json.dumps(q),capture_output=True,text=True,env={**os.environ,"MINIFLARE_CF_FETCH":"false"})
        assert proc.returncode==0
        result=json.loads(proc.stdout)
        if mode["tamper"] and "read_nonce" in result:result["read_nonce"]="f"*64
        if mode["stale"]:s["tasks"][0]["descripcion"]="changed during read"
        return result
    monkeypatch.setattr(mc,"read_https",local_transport)
    ui=UI();render(ui,object(),active_admin=lambda _:True)
    assert any("Revisión documental requerida" in x for x in ui.text)
    assert all(key not in x and rev not in x and s["profiles"][0]["cuit"] not in x for x in ui.text)
    assert ui.tables[0][0]["DDJJ/acuse"]==ui.tables[0][0]["Pago"]=="No verificado"
    mode["revoke"]=True;ui=UI();render(ui,object(),active_admin=lambda _:True)
    assert not any("Revisión documental requerida" in x for x in ui.text)
    assert any("Observación local no verificada" in x for x in ui.text)
    mode["revoke"]=False;mode["tamper"]=True;ui=UI();render(ui,object(),active_admin=lambda _:True)
    assert not any("Revisión documental requerida" in x for x in ui.text)
    mode["tamper"]=False;mode["stale"]=True;ui=UI();render(ui,object(),active_admin=lambda _:True)
    assert not any("Revisión documental requerida" in x for x in ui.text)
    assert len(seen)==4 and len({v[0][3] for v in seen})==4
    # Exercise the real Streamlit runtime too; same tested read-only integration.
    from streamlit.testing.v1 import AppTest
    mode["stale"]=False;s["tasks"][0].pop("descripcion",None)
    at=AppTest.from_string("""import streamlit as st
from am_hub_fiscal_progress_ui import render
st.session_state.update(role='admin_general',auth=True,logged_in=True,username='fixture-admin')
render(st,object(),active_admin=lambda u:u=='fixture-admin')
""",default_timeout=15).run()
    assert not at.exception
    assert any("Revisión documental requerida" in item.value for item in at.caption)
    assert len(seen)==5 and len({v[0][3] for v in seen})==5


@pytest.mark.parametrize("state", [
    {"auth":False}, {"auth":1}, {"logged_in":False}, {"logged_in":1},
    {"username":""}, {"role":"equipo"}, {"role":"cliente"},
])
def test_rejects_unauthenticated_or_nonadmin_before_keys(monkeypatch,state):
    from am_hub_signed_observation_ui import render as observation
    from am_hub_fiscal_upcoming_store import snapshot_upcoming
    s,name,key=base()
    monkeypatch.setenv("AMHUB_FISCAL_MAILBOX_VIEW","1")
    monkeypatch.setenv("AMHUB_FISCAL_MAILBOX_STAGE_KEY",key)
    ui=UI();ui.session_state.update(state)
    observation(ui,s,active_admin=lambda _:pytest.fail("unauthenticated role lookup"),
        allowed={name},selected_client=name,selected_period="2026-12",now=datetime(2027,1,1,10,tzinfo=ART))
    assert not ui.text


def test_denied_active_admin_never_resolves_or_loads_keys(monkeypatch):
    import am_hub_signed_observation_ui as view
    s,name,key=base()
    monkeypatch.setenv("AMHUB_FISCAL_MAILBOX_VIEW","1")
    monkeypatch.setattr(view,"resolve_current",lambda *a,**kw:pytest.fail("revoked admin scope resolution"))
    ui=UI();view.render(ui,s,active_admin=lambda _:False,allowed={name},
        selected_client=name,selected_period="2026-12",now=datetime(2027,1,1,10,tzinfo=ART))
    assert not ui.text
