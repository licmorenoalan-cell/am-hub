from datetime import date
from hashlib import sha256
import json
import inspect
import textwrap

import pytest
from streamlit.testing.v1 import AppTest

from am_hub_fiscal_scope_export import build_prefiling_projection
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from am_hub_fiscal_operator_scope import delivery_markup
from am_hub_fiscal_iva_acquisition_plan import FORMAT,review_acquisition_plan
from am_hub_fiscal_drive_purchases import POLICY_NAME,POLICY_FORMAT
from test_fiscal_scope_export import selection,UIStore


def projection(selection,*,today=date(2026,12,26)):
    return build_prefiling_projection(selection["client"],selection["cards"][0],
                     selection["clients"],selection["profiles"],today=today)[0]


def test_projection_has_no_filed_reference_and_matches_existing_reader(selection):
    p=projection(selection)
    raw=json.dumps(p).encode()
    assert decode_prefiling_scope(raw).period=="2026-11"
    assert all(k not in p for k in ("reference","sequence","unfiled_review"))
    assert not any(v.encode() in raw for v in ("private annotation","hidden@","no exportar"))
    assert "Guardar alcance-preliquidacion.json" in delivery_markup(p)
    assert 'a.download = "alcance-preliquidacion.json"' in delivery_markup(p)


def test_open_period_and_wrong_state_and_date_block_builder(selection):
    with pytest.raises(ValueError):projection(selection,today=date(2026,11,30))
    for change in (dict(estado="Finalizada"),dict(fecha_limite="2026-12-31")):
        with pytest.raises(ValueError):build_prefiling_projection(selection["client"],dict(selection["cards"][0],**change),
                    selection["clients"],selection["profiles"],today=date(2026,12,26))


@pytest.mark.parametrize("mutation",[None,"duplicate","changed_profile","revoked"])
def test_same_single_use_authenticated_operator_grant_for_prefiling(selection,monkeypatch,mutation):
    monkeypatch.setenv("AMHUB_FISCAL_OPERATOR_EXPORT","1")
    app=AppTest.from_string(textwrap.dedent(inspect.getsource(UIStore))+'''
import streamlit as st
from am_hub_fiscal_operator_scope import render,note_login
st.session_state.setdefault("auth",True)
st.session_state.setdefault("role","admin_general")
st.session_state.setdefault("username","operator-demo")
if st.button("Login fixture"):
    note_login(st.session_state,st.session_state.username,UIStore())
def deliver(value):
    st.json(value)
'''+f"selected={selection!r}\n"+'''
render(st,row=selected["cards"][0],allowed=selected["allowed"],active_admin=lambda actor:actor=="operator-demo" and not st.session_state.get("revoked"),
       lookup=lambda client,period:selected["cards"]+([dict(selected["cards"][0],id="duplicate-card")] if st.session_state.get("duplicate") else []),
       load=lambda client:(selected["clients"],[dict(selected["profiles"][0],id="other-profile")] if st.session_state.get("changed_profile") else selected["profiles"]),
       deliver=deliver)
''').run()
    assert not app.radio and len(app.button)==1
    app.button[0].click().run()
    next(b for b in app.button if b.label=="Habilitar una exportación").click().run()
    app.radio[0].set_value("Preparación de período cerrado").run()
    assert not app.text_input
    if mutation:app.session_state[mutation]=True
    app.checkbox[0].check()
    next(b for b in app.button if b.label=="Exportar alcance privado").click().run()
    assert not app.exception
    if mutation:assert not app.json and app.warning
    else:
        assert len(app.json)==1
        p=json.loads(app.json[0].value)
        assert decode_prefiling_scope(json.dumps(p).encode()).period=="2026-11"
        assert not any(k in p for k in ("reference","sequence"))
    app.run()
    assert not app.json and not app.radio and len(app.button)==1


def private(folder,name,value):
    raw=json.dumps(value,ensure_ascii=False).encode();p=folder/name;p.write_bytes(raw);p.chmod(0o600)
    return sha256(raw).hexdigest()


@pytest.mark.parametrize("decision",["official_only","drive","pending"])
def test_real_shape_readonly_plan_separates_source_policy(selection,tmp_path,decision):
    case=tmp_path/"case";policy=tmp_path/"policy";case.mkdir(mode=0o700);policy.mkdir(mode=0o700)
    value=projection(selection)
    root=private(case,"alcance-preliquidacion.json",value)
    entry=dict(client=value["client"],profile=value["profile"],cuit=value["cuit"],decision=decision,
                folder_id="synthetic_folder" if decision=="drive" else None,
                review_sha256="a"*64 if decision!="pending" else None)
    pin=private(policy,POLICY_NAME,dict(format=POLICY_FORMAT,clients=[entry]))
    req=json.dumps(dict(format=FORMAT,scope_sha256=root,policy_sha256=pin)).encode()
    r=review_acquisition_plan(case,policy,req,today=date(2026,12,26))
    assert r["calculation"]=="HOLD" and r["external_actions"]==0
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_authorized") or k.endswith("_verified"))
    assert not any(k in str(r) for k in (value["cuit"],value["client"],value["profile"],root,pin))
    if decision=="pending":
        assert r["disposition"]=="HOLD" and r["reason"]=="purchase_source_policy"
        return
    assert r["disposition"]=="operator_plan_only" and r["steps"][0]["role"]=="unfiled_observation"
    roles={x["role"]:x for x in r["steps"]}
    assert ("drive_purchase_corroboration" in roles)==(decision=="drive")
    assert all(x["blocked_by"]=="unfiled_observation" for x in r["steps"][1:])
    assert roles["prior_deduction_use_history"]["periods"]==["2026-06","2026-07","2026-08","2026-09","2026-10"]
    assert "no_rows_not_zero" in roles["source_ret"]["validation"]
    assert "csv_zip_or_native_xlsx" in roles["ventas_raw"]["validation"]
    assert ("csv_zip_required_for_drive_crosscheck" if decision=="drive" else "csv_zip_or_native_xlsx") in roles["compras_raw"]["validation"]
    assert "iva_typed_v2_native_xlsx_inventory_and_recurrence" in r["subsequent_validators"]
    assert review_acquisition_plan(case,policy,req,today=date(2026,11,29))["reason"]=="period_open"
    assert review_acquisition_plan(case,policy,json.dumps(dict(format=FORMAT,scope_sha256="f"*64,policy_sha256=pin)).encode(),today=date(2026,12,26))["reason"]=="private_scope"


def test_open_period_has_no_prefiling_export_choice_even_with_grant(selection,monkeypatch):
    from datetime import datetime
    from am_hub_fiscal_card_schedule import TZ
    from am_hub_tax_calendar import encode_metadata
    monkeypatch.setenv("AMHUB_FISCAL_OPERATOR_EXPORT","1")
    period=datetime.now(TZ).date().isoformat()[:7]
    selected=dict(selection)
    selected["cards"]=[dict(selection["cards"][0],id_externo=encode_metadata(
        dict(impuesto="IVA",obligacion="MENSUAL",jurisdiccion="NACIONAL",periodo=period)))]
    app=AppTest.from_string(textwrap.dedent(inspect.getsource(UIStore))+'''
import streamlit as st
from am_hub_fiscal_operator_scope import render,note_login
st.session_state.setdefault("auth",True)
st.session_state.setdefault("role","admin_general")
st.session_state.setdefault("username","operator-demo")
if st.button("Login fixture"):
    note_login(st.session_state,st.session_state.username,UIStore())
def deliver(value):st.json(value)
'''+f"selected={selected!r}\n"+'''
render(st,row=selected["cards"][0],allowed=selected["allowed"],active_admin=lambda actor:True,
       lookup=lambda client,period:selected["cards"],load=lambda client:(selected["clients"],selected["profiles"]),deliver=deliver)
''').run()
    app.button[0].click().run()
    next(b for b in app.button if b.label=="Habilitar una exportación").click().run()
    assert app.radio[0].options==["Cotejo de DDJJ presentada"] and not app.json
