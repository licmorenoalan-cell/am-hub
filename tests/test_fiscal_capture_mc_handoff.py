"""Local operator handoff uses real-format native original reader, no portal fixture."""
from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from scripts import fiscal_capture_mc_handoff as cli
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME, decode_prefiling_scope
from test_fiscal_iva_one_card_cli import fixture
from test_fiscal_iva_typed_technical import OWNER, OTHER, encode, pin
from test_fiscal_mc_capture_review import packet, row, save

NOW = datetime(2027,1,1,10,10,tzinfo=ZoneInfo("America/Argentina/Buenos_Aires"))


def setup(tmp_path, monkeypatch):
    f = fixture(tmp_path,monkeypatch)
    monkeypatch.setattr(cli,"decode_prefiling_scope",lambda raw:decode_prefiling_scope(raw,fixture=True))
    scope = (f[0]/SCOPE_NAME).read_bytes()
    owner = decode_prefiling_scope(scope,fixture=True).owner
    src = tmp_path/"mc-originals";src.mkdir(mode=0o700)
    # Source helper uses the synthetic valid CUIT from its own fixture;
    # create exact owner titles and receiver identity to match this scope.
    from test_fiscal_mc_capture_review import OWNER as MC_OWNER
    rows = {"ventas":[row("ventas")], "compras":[row("compras",**{"Tipo Doc. Receptor":"CUIT","Nro. Doc. Receptor":owner})]}
    p=packet(src,owner=owner,observed="2027-01-01",through="2026-12-31",
             rows=rows,bookmods={r:{"owner":owner} for r in rows})
    # If the two fixtures use different synthetic CUITs, avoid a self-row.
    if owner == "00000000027":
        for side in rows:
            party="Emisor" if side=="compras" else "Receptor"
            rows[side][0][f"Nro. Doc. {party}"]="00000000019"
        p=packet(src,owner=owner,observed="2027-01-01",through="2026-12-31",
                 rows=rows,bookmods={r:{"owner":owner} for r in rows})
    m=dict(format=cli.FORMAT,scope_sha256=pin(scope),period="2026-12",
           operator_role="admin_general",
           approved_windows={r:{"from":"2027-01-01T10:00:00-03:00","until":"2027-01-01T10:15:00-03:00"} for r in ("read","download")},
           session_observation=dict(state="authenticated_observed",observed_at="2027-01-01T10:01:00-03:00",
                                    authenticated_owner=owner,represented_owner=owner),
           sources={s:dict(name=p["captures"][s]["workbook"]["name"],
                    query=json.loads((src/p["captures"][s]["query"]["name"]).read_bytes()),
                    queried_at="2027-01-01T10:03:00-03:00",downloaded_at="2027-01-01T10:05:00-03:00")
                    for s in ("ventas","compras")})
    return f[0],src,m


def safe(r):
    assert r["disposition"]=="HOLD" and r["external_actions"]==0
    assert not any(v for k,v in r.items() if k.endswith(("_verified","_allowed","_authorized")))
    assert OWNER not in json.dumps(r) and OTHER not in json.dumps(r)
    assert "stage_key" not in r and "sha256" not in json.dumps(r)


def test_actual_entrypoint_native_pair_auto_packet_and_idempotent_receipt(tmp_path,monkeypatch,capsys):
    case,src,m=setup(tmp_path,monkeypatch)
    real=cli.receive
    monkeypatch.setattr(cli,"receive",lambda *a,**kw:real(*a,**kw,now=NOW))
    def run():
        monkeypatch.setattr(cli.sys,"stdin",SimpleNamespace(buffer=BytesIO(encode(m))))
        assert cli.main(["--private-case-dir",str(case),"--source-dir",str(src),"--retain-private-bundle"])==2
        output=capsys.readouterr();assert not output.err
        r=json.loads(output.out);safe(r);return r
    result=run()
    assert result["stage"]=="native_full_month_capture_reviewed",result
    assert result["retained_private_bundle"] and result["queried_through"]=="2026-12-31"
    assert result["inventories"]["ventas"]["row_count"]==1
    dirs=list(case.glob("mc-capture-*"));assert len(dirs)==1
    dest=dirs[0]
    assert dest.stat().st_mode&0o777==0o700
    assert all(p.stat().st_mode&0o777==0o600 for p in dest.iterdir())
    assert (dest/"ventas.xlsx").read_bytes()==(src/"ventas.xlsx").read_bytes()
    assert (dest/"compras.xlsx").read_bytes()==(src/"compras.xlsx").read_bytes()
    receipt=json.loads((dest/"stage-receipt.json").read_bytes())
    assert receipt["stage_key"]==cli._stage_key((case/SCOPE_NAME).read_bytes())
    before={p.name:p.read_bytes() for p in dest.iterdir()}
    assert run()==result and len(list(case.glob("mc-capture-*")))==1
    assert before=={p.name:p.read_bytes() for p in dest.iterdir()}


@pytest.mark.parametrize("mode,stage",[
    ("expired","session_paused_operator_reported"),("permission","operator_approval_window_inactive"),
    ("absent","capture_missing"),("partial","capture_incomplete"),
    ("other_owner","invalid_or_unavailable_handoff"),("date","native_capture_unverified"),
    ("row_count","native_capture_unverified"),("bad_pin","invalid_or_unavailable_handoff"),
    ("unsafe_file","invalid_or_unavailable_handoff"),("out_of_window","invalid_or_unavailable_handoff"),
])
def test_stop_before_receipt(tmp_path,monkeypatch,mode,stage):
    case,src,m=setup(tmp_path,monkeypatch)
    if mode=="expired":
        m["session_observation"].update(state="expired",represented_owner=None,authenticated_owner=None);m["sources"]=None
    elif mode=="permission":m["approved_windows"]["download"]["until"]="2027-01-01T10:08:00-03:00"
    elif mode=="absent":m["sources"]=None
    elif mode=="partial":m["sources"]["compras"]=None
    elif mode=="other_owner":m["session_observation"]["represented_owner"]=OTHER
    elif mode=="date":m["sources"]["ventas"]["query"]["through_date"]="2026-12-28"
    elif mode=="row_count":m["sources"]["ventas"]["query"]["row_count"]=2
    elif mode=="bad_pin":m["scope_sha256"]="a"*64
    elif mode=="unsafe_file":(src/"ventas.xlsx").chmod(0o644)
    elif mode=="out_of_window":m["sources"]["compras"]["downloaded_at"]="2027-01-01T10:11:00-03:00"
    r=cli.receive(case,src,encode(m),now=NOW,retain=True);safe(r)
    assert r["stage"]==stage,r
    assert not list(case.glob("mc-capture-*"))


def test_no_retention_unless_explicit(tmp_path,monkeypatch):
    case,src,m=setup(tmp_path,monkeypatch)
    r=cli.receive(case,src,encode(m),now=NOW);safe(r)
    assert r["stage"]=="native_full_month_capture_reviewed",r
    assert not r["retained_private_bundle"] and not list(case.glob("mc-capture-*"))


def test_existing_bundle_mismatch_not_replaced(tmp_path,monkeypatch):
    case,src,m=setup(tmp_path,monkeypatch)
    first=cli.receive(case,src,encode(m),now=NOW,retain=True)
    assert first["retained_private_bundle"]
    dest=next(case.glob("mc-capture-*"));p=dest/"stage-receipt.json"
    p.write_bytes(b"changed")
    second=cli.receive(case,src,encode(m),now=NOW,retain=True)
    assert second["stage"]=="invalid_or_unavailable_handoff" and p.read_bytes()==b"changed"


def test_source_mutation_after_verification_blocks_retention(tmp_path,monkeypatch):
    case,src,m=setup(tmp_path,monkeypatch)
    real=cli.review_capture
    def change(*args,**kw):
        r=real(*args,**kw);assert r["disposition"]=="observed_query_inventory_matched"
        (src/"ventas.xlsx").write_bytes(b"changed")
        return r
    monkeypatch.setattr(cli,"review_capture",change)
    r=cli.receive(case,src,encode(m),now=NOW,retain=True)
    assert r["stage"]=="invalid_or_unavailable_handoff"
    assert not list(case.glob("mc-capture-*"))


def test_exact_stage_v1_contract(tmp_path,monkeypatch):
    from hashlib import sha256
    from am_hub_tax_calendar import metadata
    case,_,_=setup(tmp_path,monkeypatch)
    raw=(case/SCOPE_NAME).read_bytes();o=json.loads(raw);m=metadata(o["cards"][0])
    expected=sha256(json.dumps(["AMHUB_STAGE_CARD_V1",o["profile"],o["card"],
          m["impuesto"],m["obligacion"],m["jurisdiccion"],m["periodo"]],
          ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    from am_hub_fiscal_stage_key import stage_card_key
    assert cli._stage_key(raw)==stage_card_key(o["profile"],o["card"],m["impuesto"],m["obligacion"],m["jurisdiccion"],m["periodo"])==expected
