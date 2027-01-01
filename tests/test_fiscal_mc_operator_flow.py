"""Synthetic observations exercise the contract, never a live driver."""
from datetime import datetime,timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo
import json
from pathlib import Path
import pytest

from am_hub_fiscal_mc_operator_flow import SupervisedMC, Action, SURFACE, BUTTONS, FILTERS, RESULTS
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME, decode_prefiling_scope
from scripts import fiscal_capture_mc_handoff as native
from test_fiscal_capture_mc_handoff import setup
from test_fiscal_iva_typed_technical import encode

NOW=datetime(2027,1,1,10,10,tzinfo=ZoneInfo("America/Argentina/Buenos_Aires"))
URL="https://fes.afip.gob.ar/mcmp/jsp/index.do"


@pytest.fixture
def case(tmp_path,monkeypatch):
    c,src,m=setup(tmp_path,monkeypatch)
    monkeypatch.setattr("am_hub_fiscal_mc_operator_flow.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    return c,src,m


def make(case,**kw):
    c,src,m=case
    args=dict(scope_pin=sha256((c/SCOPE_NAME).read_bytes()).hexdigest(),
              approved_windows=m["approved_windows"],operator_role="admin_general",
              surface=SURFACE,now=NOW)
    args.update(kw)
    return SupervisedMC(c,src,**args)


def obs(flow,kind,**kw):
    return dict(surface=SURFACE,tab="fixture-tab",url=URL,at=NOW.isoformat(),
                session_state="authenticated_observed",authenticated_owner=flow.owner,
                represented_owner=flow.owner,version="2.2.7",kind=kind,**kw)


def menu(flow,side):
    return obs(flow,"menu",controls={BUTTONS[side]:1})


def filters(flow,side,**kw):
    fields=dict(controls={k:1 for k in FILTERS},view="Comprobantes Emitidos" if side=="ventas" else "Comprobantes Recibidos",
        owner_filter="Emisor" if side=="ventas" else "Receptor",owner_filter_value=flow.owner,
        extra_filters=False,from_date="01/12/2026",through_date="31/12/2026")
    fields.update(kw)
    return obs(flow,"filters",**fields)


def results(flow,side,**kw):
    f=filters(flow,side)
    f.update(kind="results",controls={k:1 for k in RESULTS},total_text="Mostrando registros 1 al 1 de un total de 1",
             availability_text="Información disponible hasta el día de ayer inclusive",visible_excel_count=1)
    f.update(kw)
    return f


def download(flow,case,side,**kw):
    _,src,m=case
    name=m["sources"][side]["name"]
    fields=dict(download_status="downloaded_native_excel",name=name,native_event_observed=True,
                event_at=NOW.isoformat(),path_available=False,new_local_file_observed=True,
                original_size=(src/name).stat().st_size,sha256=sha256((src/name).read_bytes()).hexdigest())
    fields.update(kw)
    return obs(flow,"download",**fields)


def drive_side(flow,case,side,picker=False):
    assert flow.observe(menu(flow,side),now=NOW)==Action("click",BUTTONS[side])
    if picker:
        assert flow.observe(filters(flow,side,from_date="01/01/2027",through_date="01/01/2027"),now=NOW)==Action("click","#fechaEmision")
        assert flow.observe(obs(flow,"picker",visible_mes_pasado_count=1),now=NOW)==Action("click_visible_label",label="Mes Pasado")
    assert flow.observe(filters(flow,side),now=NOW)==Action("click","#buscarComprobantes")
    assert flow.observe(results(flow,side),now=NOW)==Action("click_visible_button",label="Excel")
    return flow.observe(download(flow,case,side),now=NOW)


def test_closed_native_pair_through_existing_handoff(case):
    flow=make(case)
    assert drive_side(flow,case,"ventas",picker=True)==Action("observe_official_menu")
    assert drive_side(flow,case,"compras") is None
    assert flow.status()["stage"]=="native_pair_ready_for_handoff"
    r=flow.finish(now=NOW)
    assert r["stage"]=="native_full_month_capture_reviewed" and r["disposition"]=="HOLD"
    assert r["inventories"]["ventas"]["row_count"]==1 and r["inventories"]["compras"]["row_count"]==1
    assert not r["presentacion_allowed"] and not r["source_completeness_verified"] and r["external_actions"]==0
    assert flow.owner not in json.dumps(r)
    assert not list(case[0].glob("mc-capture-*"))


@pytest.mark.parametrize("kw",[{"surface":"playwright"},{"operator_role":"equipo"},{"scope_pin":"bad"}])
def test_unsupported_or_unapproved_scope_has_no_action(case,kw):
    flow=make(case,**kw)
    assert flow.observe({},now=NOW) is None and flow.status()["disposition"]=="HOLD"


@pytest.mark.parametrize("changed",[
    {"represented_owner":"00000000019"},{"tab":"other-tab"},{"url":"https://other.example/mcmp/"},{"version":"unknown"},
    {"url":"https://fes.afip.gob.ar/elsewhere"},{"controls":{"#fechaEmision":2,"#cuitConsultada":1,"#buscarComprobantes":1}},
    {"owner_filter":"Receptor"},{"extra_filters":True},{"owner_filter_value":"00000000019"},
])
def test_wrong_scope_or_controls_stop(case,changed):
    flow=make(case)
    assert flow.observe(menu(flow,"ventas"),now=NOW)
    o=filters(flow,"ventas");o.update(changed)
    # Fixture owner can be 00000000019; choose other owner if needed.
    for k in ("represented_owner","owner_filter_value"):
        if k in changed and o[k]==flow.owner:o[k]="00000000027"
    assert flow.observe(o,now=NOW) is None and flow.phase=="stopped"


def test_session_block_read_window_and_wrong_range_after_picker(case):
    flow=make(case); assert flow.observe(menu(flow,"ventas"),now=NOW)
    o=filters(flow,"ventas");o["session_state"]="mfa"
    assert flow.observe(o,now=NOW) is None and flow.status()["stage"]=="session_paused_operator_reported"
    flow=make(case);assert flow.observe(menu(flow,"ventas"),now=NOW)
    assert flow.observe(filters(flow,"ventas"),now=NOW+timedelta(minutes=10)) is None
    flow=make(case);assert flow.observe(menu(flow,"ventas"),now=NOW)
    assert flow.observe(filters(flow,"ventas",from_date="01/01/2027"),now=NOW)
    assert flow.observe(obs(flow,"picker",visible_mes_pasado_count=1),now=NOW)
    assert flow.observe(filters(flow,"ventas",through_date="30/12/2026"),now=NOW) is None


@pytest.mark.parametrize("bad",[
    {"total_text":"Mostrando registros 1 al 5"}, {"visible_excel_count":0},
    {"availability_text":"No availability confirmed"},{"controls":{RESULTS[0]:1,RESULTS[1]:1,RESULTS[2]:2}},
    {"through_date":"30/12/2026"},
])
def test_figures_or_excel_control_invalid_holds(case,bad):
    flow=make(case);assert flow.observe(menu(flow,"ventas"),now=NOW)
    assert flow.observe(filters(flow,"ventas"),now=NOW)
    assert flow.observe(results(flow,"ventas",**bad),now=NOW) is None
    assert flow.phase=="stopped"


@pytest.mark.parametrize("bad",[
    {"download_status":"blocked"},{"download_status":"unsupported"},{"download_status":"cancelled"},
    {"name":"fake.csv"},{"sha256":"a"*64},{"name":"../ventas.xlsx"},
    {"native_event_observed":False},{"path_available":False,"new_local_file_observed":False},
    {"original_size":1},{"event_at":"2027-01-01T10:09:00-03:00"},
])
def test_blocked_or_wrong_native_original_no_retry(case,bad):
    flow=make(case);assert flow.observe(menu(flow,"ventas"),now=NOW)
    assert flow.observe(filters(flow,"ventas"),now=NOW)
    assert flow.observe(results(flow,"ventas"),now=NOW)
    assert flow.observe(download(flow,case,"ventas",**bad),now=NOW) is None and flow.phase=="stopped"
    assert flow.observe(menu(flow,"compras"),now=NOW) is None
    assert flow.finish(now=NOW)["disposition"]=="HOLD"
    assert not list(case[0].glob("mc-capture-*"))


def test_count_mismatch_with_native_excel_holds(case):
    flow=make(case);assert flow.observe(menu(flow,"ventas"),now=NOW)
    assert flow.observe(filters(flow,"ventas"),now=NOW)
    assert flow.observe(results(flow,"ventas",total_text="Mostrando registros 1 al 2 de un total de 2"),now=NOW)
    assert flow.observe(download(flow,case,"ventas"),now=NOW) is None and flow.phase=="stopped"


def test_original_change_after_both_exports_holds(case):
    flow=make(case);drive_side(flow,case,"ventas");drive_side(flow,case,"compras")
    (case[1]/case[2]["sources"]["ventas"]["name"]).write_bytes(b"modified")
    r=flow.finish(now=NOW,retain=True)
    assert r["stage"]=="invalid_or_unavailable_operator_handoff" and not list(case[0].glob("mc-capture-*"))


def test_native_receiver_rejects_expected_observed_pin(case):
    c,src,m=case
    result=native.receive(c,src,encode(m),now=NOW,retain=True,
                          expected_original_pins={"ventas":"a"*64,"compras":"b"*64})
    assert result["stage"]=="invalid_or_unavailable_handoff"
    assert not list(c.glob("mc-capture-*"))


def test_total_is_full_query_not_visible_page():
    from am_hub_fiscal_mc_operator_flow import _total
    assert _total("Mostrando registros 1 al 5 de un total de 96")==96
    assert _total("Mostrando registros 1 al 5 de un total de 85")==85
    assert _total("Mostrando registros del 1 al 5 de un total de 1.234 registros")==1234
    assert _total("Mostrando registros 0 al 0 de un total de 0")==0
    for bad in ("Mostrando registros 1 al 5","Mostrando registros 1 al 5 de un total de 2",
                "Mostrando registros 1 al 5 de un total de 20.001"):
        with pytest.raises(ValueError):_total(bad)


def test_console_real_protocol_outputs_only_actions_and_aggregate(case,monkeypatch,capsys):
    from io import BytesIO
    from types import SimpleNamespace
    from scripts import fiscal_mc_operator_console as console
    c,src,m=case
    flow=make(case)
    init=dict(scope_pin=sha256((c/SCOPE_NAME).read_bytes()).hexdigest(),
              approved_windows=m["approved_windows"],operator_role="admin_general",surface=SURFACE)
    records=[init]
    for side in ("ventas","compras"):
        records.extend({"observation":o} for o in (menu(flow,side),filters(flow,side),results(flow,side),download(flow,case,side)))
    records.append({"finish":True,"retain":False})
    class FixtureClock:
        def __init__(self,*a,**kw):self.inner=make(case)
        @property
        def phase(self):return self.inner.phase
        def status(self):return self.inner.status()
        def observe(self,o):return self.inner.observe(o,now=NOW)
        def finish(self,retain=False):return self.inner.finish(now=NOW,retain=retain)
    monkeypatch.setattr(console,"SupervisedMC",FixtureClock)
    monkeypatch.setattr(console.sys,"stdin",SimpleNamespace(buffer=BytesIO(b"\n".join(encode(r) for r in records)+b"\n")))
    assert console.main(["--private-case-dir",str(c),"--source-dir",str(src)])==2
    raw=capsys.readouterr().out
    assert flow.owner not in raw and str(c) not in raw and str(src) not in raw
    values=[json.loads(line) for line in raw.splitlines()]
    assert values[-1]["status"]["stage"]=="native_full_month_capture_reviewed"
    assert values[1]["next"]["selector"]=="#btnEmitidos"
    assert any(v["next"] and v["next"]["label"]=="Excel" for v in values)


def test_native_event_path_available_requires_actual_bytes(case):
    flow=make(case);assert flow.observe(menu(flow,"ventas"),now=NOW)
    assert flow.observe(filters(flow,"ventas"),now=NOW)
    assert flow.observe(results(flow,"ventas"),now=NOW)
    assert flow.observe(download(flow,case,"ventas",path_available=True,new_local_file_observed=False),now=NOW)==Action("observe_official_menu")
