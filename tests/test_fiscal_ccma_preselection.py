"""Exact reference-free CCMA scope; all observations are fictional."""
from copy import deepcopy
from datetime import date,datetime,timedelta
from hashlib import sha256
import io
import json
import sys
import pytest

from am_hub_fiscal_card_schedule import demo_config,plan
from am_hub_fiscal_operator_scope import card_revision
from am_hub_fiscal_supervised_agenda import agenda_revision
from am_hub_tax_calendar import metadata
from am_hub_fiscal_ccma_preselection import FORMAT,SCOPE_FORMAT,SCOPE_NAME,OBS_FORMAT,ROLES,review_preselection,build_scope

DAY=date(2026,12,29)
OWNER="00000000019"
PERIOD="2026-12"


def raw(value):return json.dumps(value,sort_keys=True,separators=(",",":")).encode()
def pin(value):return sha256(value).hexdigest()


def put(folder,name,value):
    data=value if type(value) is bytes else raw(value)
    p=folder/name;p.write_bytes(data);p.chmod(0o600)
    return dict(name=name,sha256=pin(data))


def setup(tmp_path):
    folder=tmp_path/"private";folder.mkdir(mode=0o700)
    d=demo_config()
    card=next(row for row in d["cards"] if metadata(row)["impuesto"]=="MONOTRIBUTO")
    rows,blocked=plan(d["client_id"],d["profile_id"],[card["id"]],d["clients"],d["profiles"],[card],_fixture=True)
    assert not blocked and len(rows)==1
    legal=rows[0]["due"].isoformat();card["fecha_limite"]=legal
    scope=build_scope(client=d["client_id"],profile=d["profile_id"],cuit=OWNER,card=card["id"],
        period=PERIOD,clients=d["clients"],profiles=d["profiles"],cards=d["cards"],today=DAY,fixture=True)
    s=put(folder,SCOPE_NAME,scope)["sha256"]
    context=dict(owner=OWNER,period=PERIOD,legal_due=legal,scope_sha256=s,observed_on=DAY.isoformat())
    # Fictional amounts, not a copy of any real selection; no tax mapping is assumed.
    selected=[dict(tax="020",concept="019",subconcept="019",amount="123.00"),
              dict(tax="020",concept="019",subconcept="051",amount="4.50")]
    content={
      "ccma_review":dict(source="CCMA",query_from=PERIOD,query_to=PERIOD,coverage="exact_month_visible_selection_only",
                         rows=selected,selected_total="127.50"),
      "seti_review":dict(source="SETI / Consulta de VEP",query_month=PERIOD,coverage="exact_month_visible_query_only",
                         state="no_rows_observed",row_count=0),
      "payment_review":dict(source="CCMA / movimientos e imputaciones",state="no_payment_movement_observed",query_month=PERIOD),
      "selection_review":dict(source="CCMA / preseleccion",screen="before_entity_selection",rows=deepcopy(selected),
                              selected_total="127.50",entity_selected=False,vep_reference=None)}
    request=dict(format=FORMAT,scope_sha256=s,files={})
    for role in ROLES:
        content[role].update(format=OBS_FORMAT,scope=deepcopy(context),role=role,
            evidence=put(folder,role+".txt",("SYNTHETIC separate evidence "+role).encode()))
        request["files"][role]=put(folder,role+".json",content[role])
    return folder,scope,request,content


def change(f,role):
    folder,_,request,content=f
    request["files"][role]=put(folder,role+".json",content[role])


def run(f,day=DAY):
    return review_preselection(f[0],raw(f[2]),today=day,fixture=True)


def safe(r):
    assert r["disposition"]=="HOLD" and r["external_actions"]==0 and not r["vep_generated"] and not r["writer_enabled"]
    assert not any(v for k,v in r.items() if k.endswith(("_allowed","_authorized","_verified")))
    out=json.dumps(r)
    assert not any(v in out for v in (OWNER,"DEMO-","SYNTHETIC","127.50","123.00","4.50",".txt",".json","sha256"))


def snapshot(folder):
    return {p.name:pin(p.read_bytes()) for p in folder.iterdir()}


def test_no_reference_preselection_exact_groups_no_issuance(tmp_path):
    f=setup(tmp_path);before=snapshot(f[0]);r=run(f);safe(r)
    assert r["stage"]=="preselection_documentary_match" and r["selection_groups"]==2
    assert r["period"]==PERIOD and r["period_context"]=="current_month"
    assert r["documentary_status"]["seti_review"]=="no_rows_observed" and not r["vep_absence_verified"]
    assert r["component_coverage"]=="visible_selected_rows_only_no_exemption_or_debt_inferred"
    assert before==snapshot(f[0]) and r==run(f)


@pytest.mark.parametrize("missing",ROLES)
def test_missing_role_blocks_later_sources(tmp_path,monkeypatch,missing):
    f=setup(tmp_path)
    f[2]["files"][missing]=None
    # Later selected originals can be unavailable; must not read them.
    import am_hub_fiscal_ccma_preselection as m
    original=m._observation;seen=[]
    def observed(directory,pins,spec,role,*args):
        seen.append(role);return original(directory,pins,spec,role,*args)
    monkeypatch.setattr(m,"_observation",observed)
    r=run(f);safe(r);assert r["stage"]==missing and "selection_groups" not in r
    assert seen==list(ROLES[:ROLES.index(missing)])


@pytest.mark.parametrize("role,state,count",[("seti_review","existing_observed",1),("seti_review","uncertain",None),
    ("payment_review","bank_pending",None),("payment_review","imputed_observed",None),("payment_review","uncertain",None)])
def test_existing_voucher_or_payment_observation_never_opens_selection(tmp_path,role,state,count):
    f=setup(tmp_path);f[3][role]["state"]=state
    if role=="seti_review":f[3][role]["row_count"]=count
    change(f,role);(f[0]/"selection_review.txt").unlink()
    r=run(f);safe(r);assert r["stage"]==role and "selection_groups" not in r
    assert r["documentary_status"][role]==state


@pytest.mark.parametrize("mutation",["amount_same_total","duplicate_code","other_tax","wrong_period","stale","entity","reference",
    "proof_reuse","tax_scope","other_owner","future_scope","ambiguous_card","wrong_due","expired_day","wrong_scope_pin","duplicate_keys"])
def test_mutations_fail_closed(tmp_path,mutation):
    f=setup(tmp_path);folder,scope,req,content=f
    selected=content["selection_review"]
    if mutation=="amount_same_total":
        selected["rows"][0]["amount"]="124.00";selected["rows"][1]["amount"]="3.50"
    elif mutation=="duplicate_code":selected["rows"][1].update(tax="020",concept="019",subconcept="019")
    elif mutation=="other_tax":selected["rows"][0]["tax"]="021"
    elif mutation=="wrong_period":selected["scope"]["period"]="2026-11"
    elif mutation=="stale":selected["scope"]["observed_on"]="2026-12-28"
    elif mutation=="entity":selected["entity_selected"]=True
    elif mutation=="reference":selected["vep_reference"]="9999999"
    elif mutation=="proof_reuse":selected["evidence"]=content["seti_review"]["evidence"]
    elif mutation=="tax_scope":scope["route"]=["AUTONOMOS","NACIONAL"]
    elif mutation=="other_owner":selected["scope"]["owner"]="00000000027"
    elif mutation=="future_scope":scope["period"]="2027-01"
    elif mutation=="ambiguous_card":scope["cards"].append(dict(scope["cards"][0]))
    elif mutation=="wrong_due":scope["cards"][0]["fecha_limite"]=(date.fromisoformat(scope["cards"][0]["fecha_limite"])+timedelta(days=1)).isoformat();scope["reviewed_card_revision"]=card_revision(scope["cards"][0])
    elif mutation=="wrong_scope_pin":req["scope_sha256"]="f"*64
    elif mutation=="duplicate_keys":
        r=review_preselection(folder,b'{"format":"A","format":"B"}',today=DAY,fixture=True);safe(r)
        assert r["stage"]=="request";return
    if mutation in ("tax_scope","future_scope","ambiguous_card","wrong_due"):
        req["scope_sha256"]=put(folder,SCOPE_NAME,scope)["sha256"]
    change(f,"selection_review")
    r=run(f,DAY+timedelta(days=1) if mutation=="expired_day" else DAY);safe(r)
    assert r["stage"]!="preselection_documentary_match" and "selection_groups" not in r


def test_mutation_after_read_holds(tmp_path,monkeypatch):
    import am_hub_fiscal_ccma_preselection as m
    f=setup(tmp_path);original=m._observation
    def change_after(*args,**kwargs):
        r=original(*args,**kwargs)
        if r["role"]=="selection_review":(f[0]/"seti_review.txt").write_bytes(b"changed")
        return r
    monkeypatch.setattr(m,"_observation",change_after)
    r=run(f);safe(r);assert r["stage"]=="final_recheck" and "selection_groups" not in r


def test_supervised_cli_mode_no_reference_no_private_output(tmp_path,monkeypatch,capsys):
    import am_hub_fiscal_ccma_preselection as m
    from scripts import fiscal_supervised_intake as cli
    f=setup(tmp_path);original=m.review_preselection
    monkeypatch.setattr(m,"review_preselection",lambda *a,**kw:original(*a,**kw,today=DAY,fixture=True))
    monkeypatch.setattr(sys,"argv",["fiscal_supervised_intake","--private-dir",str(f[0]),"--ccma-preselection"])
    monkeypatch.setattr(sys,"stdin",io.TextIOWrapper(io.BytesIO(raw(f[2])),encoding="utf-8"))
    before=snapshot(f[0]);cli.main();out=capsys.readouterr()
    r=json.loads(out.out);safe(r);assert not out.err and r["stage"]=="preselection_documentary_match"
    assert before==snapshot(f[0])


def test_builder_rejects_duplicate_closed_card_and_other_period():
    d=demo_config();card=next(row for row in d["cards"] if metadata(row)["impuesto"]=="MONOTRIBUTO")
    rows,_=plan(d["client_id"],d["profile_id"],[card["id"]],d["clients"],d["profiles"],[card],_fixture=True)
    card["fecha_limite"]=rows[0]["due"].isoformat()
    args=dict(client=d["client_id"],profile=d["profile_id"],cuit=OWNER,card=card["id"],period=PERIOD,
              clients=d["clients"],profiles=d["profiles"],cards=d["cards"],today=DAY,fixture=True)
    assert build_scope(**args)["period"]==PERIOD
    with pytest.raises(ValueError):
        build_scope(**dict(args,cards=[*d["cards"],dict(card,id="DEMO-DUP",estado="Finalizada")]))
    with pytest.raises(ValueError):build_scope(**dict(args,period="2026-11"))


def test_historical_month_not_mixed_with_current_quota(tmp_path):
    f=setup(tmp_path)
    as_of=date(2027,1,2)
    for role in ROLES:
        f[3][role]["scope"]["observed_on"]=as_of.isoformat()
        change(f,role)
    r=run(f,as_of);safe(r)
    assert r["stage"]=="preselection_documentary_match" and r["period"]=="2026-12"
    assert r["period_context"]=="historical_month_review_separately" and r["due_context"]=="past_legal_due_refresh_current_interest"


def test_unknown_code_even_when_both_visible_selections_match_holds(tmp_path):
    f=setup(tmp_path)
    for role in ("ccma_review","selection_review"):
        f[3][role]["rows"][0]["tax"]="021"
        change(f,role)
    r=run(f);safe(r);assert r["stage"]=="ccma_review" and "selection_groups" not in r


def test_live_midnight_recheck_blocks_preselection(tmp_path,monkeypatch):
    import am_hub_fiscal_ccma_preselection as m
    f=setup(tmp_path);calls=0
    class Clock:
        @staticmethod
        def now(tz):
            nonlocal calls
            calls+=1
            return datetime.combine(DAY if calls==1 else DAY+timedelta(days=1),datetime.min.time(),tzinfo=tz)
    monkeypatch.setattr(m,"datetime",Clock)
    r=m.review_preselection(f[0],raw(f[2]),fixture=True);safe(r)
    assert calls>=2 and r["stage"]=="final_recheck" and "selection_groups" not in r


def test_cli_preselection_never_combines_archived_or_existing_reference_mode(tmp_path,monkeypatch,capsys):
    from scripts import fiscal_supervised_intake as cli
    import am_hub_fiscal_ccma_preselection as m
    monkeypatch.setattr(m,"review_preselection",lambda *a,**kw:pytest.fail("conflicting mode must not run"))
    monkeypatch.setattr(sys,"argv",["fiscal_supervised_intake","--private-dir",str(tmp_path),
        "--ccma-preselection","--observation"])
    with pytest.raises(SystemExit) as exc:cli.main()
    assert exc.value.code==2 and "Expediente no verificable" in capsys.readouterr().err
