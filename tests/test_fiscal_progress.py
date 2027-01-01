import json
from copy import deepcopy
import pytest
from am_hub_fiscal_progress import build_board, select_period, EVIDENCE
from am_hub_tax_calendar import encode_metadata


def cuit(prefix):
    check = 11 - sum(int(n)*w for n,w in zip(prefix,(5,4,3,2,7,6,5,4,3,2)))%11
    return prefix+str(0 if check==11 else 9 if check==10 else check)


def card(id, client, period, state="Pendiente", tax="IVA", obligation="MENSUAL", jurisdiction="NACIONAL"):
    return dict(id=id, cliente=client, estado=state, tarea="private text 12345678901", categoria="Impuestos",
                id_externo=encode_metadata(dict(impuesto=tax, obligacion=obligation, jurisdiccion=jurisdiction, periodo=period)))


@pytest.fixture
def snapshot():
    return dict(clients=[dict(cliente="Prueba A",estado="Activo"),dict(cliente="Prueba B",estado="Activo"),
                         dict(cliente="Privado C",estado="Activo")],
                profiles=[dict(id="secret-profile-1",cliente="Prueba A",cuit=cuit("3012345678")),
                          dict(id="secret-profile-2",cliente="Prueba B",cuit=cuit("3012345679")),
                          dict(id="secret-profile-3",cliente="Privado C",cuit=cuit("3012345680"))],
                tasks=[card("secret-card-1","Prueba A","2026-11","Finalizada"),
                       card("secret-card-2","Prueba A","2026-12"),
                       card("secret-card-3","Prueba B","2026-11"),
                       card("secret-card-4","Privado C","2026-12")],
                # A caller cannot bind arbitrary evidence, even from the same period.
                events=[dict(source="fixture",state="pago_verificado"),dict(source="authorized_reader",state="acuse_verificado")])


def test_role_exact_and_no_access_expansion(snapshot):
    for role in ("admin", "contador", "equipo", "cliente", ""):
        with pytest.raises(PermissionError):
            build_board(snapshot,role=role,allowed=["Prueba A"])
    rows, holds = build_board(snapshot,role="admin_general",allowed=["Prueba A","Prueba B"])
    assert not holds and {r["Cliente"] for r in rows} == {"Prueba A","Prueba B"}
    output=json.dumps([rows,holds],ensure_ascii=False)
    assert all(x not in output for x in ("Privado C","secret-profile","secret-card","12345678901",cuit("3012345678"),"acuse_verificado"))
    assert all(row[k] == "No verificado" for row in rows for k in EVIDENCE)
    assert all(row["Última observación"]=="No verificado" for row in rows)


def test_exact_period_and_previous_never_current(snapshot):
    rows, holds = build_board(snapshot,role="admin_general",allowed=["Prueba A","Prueba B"])
    selected, blocked, previous=select_period(rows,holds,"2026-12")
    assert len(selected)==1 and selected[0]["Cliente"]=="Prueba A" and selected[0]["Estado tarjeta"]=="Sin iniciar"
    assert not blocked and len(previous)==1 and previous[0]["Cliente"]=="Prueba B" and previous[0]["Período anterior"]=="2026-11"
    assert "Período" not in previous[0] and "Pago" not in previous[0]
    nov, _, _=select_period(rows,holds,"2026-11")
    assert len(nov)==2 and {r["Estado tarjeta"] for r in nov}=={"Finalizada","Sin iniciar"}
    assert all(r["DDJJ/acuse"]=="No verificado" for r in nov)


def test_duplicate_route_and_duplicate_id_held(snapshot):
    snapshot["tasks"].append(card("another-secret","Prueba A","2026-12"))
    rows, holds=build_board(snapshot,role="admin_general",allowed=["Prueba A"])
    assert len(rows)==1 and rows[0]["Período"]=="2026-11"
    assert holds[0]["Tarjetas"]==2 and "Más de una" in holds[0]["Motivo"]
    snapshot["tasks"].pop()
    snapshot["tasks"].append(card("secret-card-2","Privado C","2026-12"))
    rows, holds=build_board(snapshot,role="admin_general",allowed=["Prueba A"])
    assert len(rows)==1 and "duplicada" in holds[0]["Motivo"]
    assert "Privado C" not in str(holds)


def test_missing_invalid_and_repeated_json_metadata_held(snapshot):
    snapshot["tasks"][1]["id_externo"]='fiscal:v1:{"impuesto":"IVA","obligacion":"MENSUAL","jurisdiccion":"NACIONAL","periodo":"2026-11","periodo":"2026-12"}'
    snapshot["tasks"].append(card("extra","Prueba A","2026-13"))
    rows, holds=build_board(snapshot,role="admin_general",allowed=["Prueba A"])
    assert len(rows)==1 and holds[0]["Período"]=="Sin período verificable" and holds[0]["Tarjetas"]==2
    assert "2026-13" not in str(holds)


def test_missing_or_duplicate_profile_and_alias_held(snapshot):
    snapshot["profiles"].append(dict(snapshot["profiles"][0], id="duplicate-identity", cliente="Otro nombre"))
    rows, holds=build_board(snapshot,role="admin_general",allowed=["Prueba A"])
    assert not rows and len(holds)==2 and all("duplicada" in h["Motivo"] for h in holds)
    assert "Otro nombre" not in str(holds)
    snapshot["profiles"].pop();snapshot["profiles"].pop(0)
    rows, holds=build_board(snapshot,role="admin_general",allowed=["Prueba A"])
    assert not rows and all("ausente" in h["Motivo"] for h in holds)


def test_unknown_state_and_incompatible_person_route_held(snapshot):
    snapshot["tasks"][1]["estado"]="Personal identifier 12345678901"
    snapshot["tasks"].append(card("new","Prueba A","2026-12",tax="AUTONOMOS"))
    rows, holds=build_board(snapshot,role="admin_general",allowed=["Prueba A"])
    assert len(rows)==1 and len(holds)==2 and "12345678901" not in str(holds)


def test_previous_december_on_january(snapshot):
    rows, holds=build_board(snapshot,role="admin_general",allowed=["Prueba A"])
    selected, blocked, previous=select_period(rows,holds,"2027-01")
    assert not selected and not blocked and previous[0]["Período anterior"]=="2026-12"


def test_ui_never_reads_for_non_admin(monkeypatch):
    from am_hub_fiscal_progress_ui import render
    from types import SimpleNamespace
    # A non-administrator receives no UI call and no read, even with an engine.
    render(SimpleNamespace(session_state={"role":"equipo"}),object())


def test_ui_admin_actual_snapshot_not_fixture(monkeypatch, snapshot):
    from am_hub_fiscal_progress_ui import render
    import am_hub_fiscal_upcoming_store as store
    seen=[]
    def read(engine):
        seen.append(engine)
        return snapshot
    monkeypatch.setattr(store,"snapshot_upcoming",read)
    class UI:
        session_state={"role":"admin_general"}
        tables=[]
        def subheader(self,*_): pass
        def caption(self,*_): pass
        def info(self,*_): pass
        def markdown(self,*_): pass
        def warning(self,*_): pytest.fail("Unexpected read error")
        def selectbox(self, label, opts, **kw): return "2026-12" if label=="Período fiscal" else "Prueba A"
        def dataframe(self, rows, **kw): self.tables.append(rows)
    engine=object(); ui=UI();render(ui,engine)
    assert seen==[engine] and len(ui.tables)==1 and len(ui.tables[0])==1
    assert ui.tables[0][0]["DDJJ/acuse"]=="No verificado"
    assert ui.tables[0][0]["Cliente"]=="Prueba A"


@pytest.mark.parametrize("invalid", [None, 202612, [], {}, "", "2026-13", "untrusted"])
def test_select_period_invalid_widget_value_fails_closed(snapshot, invalid):
    rows, holds=build_board(snapshot,role="admin_general",allowed=["Prueba A","Prueba B"])
    assert select_period(rows,holds,invalid)==([],[],[])


def test_transient_none_and_stale_client_ui_fallback(monkeypatch, snapshot):
    from datetime import datetime, timezone
    import am_hub_fiscal_progress_ui as ui
    import am_hub_fiscal_upcoming_store as store
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None): return datetime(2027,1,1,12,tzinfo=timezone.utc).astimezone(tz)
    monkeypatch.setattr(ui,"datetime",Clock)
    monkeypatch.setattr(store,"snapshot_upcoming",lambda engine: snapshot)
    monkeypatch.delenv("AMHUB_FISCAL_STATUS_LEDGER",raising=False)
    class Stub:
        session_state={"role":"admin_general","fiscal_progress_period":None,"fiscal_progress_client":"Cliente no visible"}
        tables=[]
        def subheader(self,*_):pass
        def caption(self,*_):pass
        def info(self,*_):pass
        def markdown(self,*_):pass
        def warning(self,*_):pytest.fail("Unexpected read error")
        def selectbox(self,label,options,**kwargs):return None # actual transient behavior
        def dataframe(self,rows,**kwargs): self.tables.append(rows)
    st=Stub(); ui.render(st,object())
    assert st.session_state["fiscal_progress_period"]=="2026-12"
    assert st.session_state["fiscal_progress_client"]==""
    assert all(r.get("Período", "2026-12")=="2026-12" for table in st.tables for r in table)
    assert set(r["Cliente"] for r in st.tables[0])=={"Prueba A","Privado C"}


def test_streamlit_period_client_roundtrip_and_changed_inventory(monkeypatch,snapshot):
    from datetime import datetime, timezone
    from streamlit.testing.v1 import AppTest
    import am_hub_fiscal_progress_ui as ui
    import am_hub_fiscal_upcoming_store as store
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None): return datetime(2027,1,1,12,tzinfo=timezone.utc).astimezone(tz)
    monkeypatch.setattr(ui,"datetime",Clock)
    monkeypatch.setattr(store,"snapshot_upcoming",lambda engine:snapshot)
    monkeypatch.delenv("AMHUB_FISCAL_STATUS_LEDGER",raising=False)
    app=AppTest.from_string('''import streamlit as st
from am_hub_fiscal_progress_ui import render
st.session_state["role"]="admin_general"
render(st,object())
''').run()
    pk,ck="fiscal_progress_period","fiscal_progress_client"
    assert not app.exception and app.selectbox(key=pk).value=="2026-12"
    app.selectbox(key=ck).select("Prueba A").run()
    assert not app.exception and app.selectbox(key=ck).value=="Prueba A"
    assert app.dataframe[0].value["Cliente"].tolist()==["Prueba A"]
    app.selectbox(key=pk).select("2026-11").run()
    assert not app.exception and app.selectbox(key=pk).value=="2026-11"
    assert set(app.dataframe[0].value["Período"])=={"2026-11"}
    assert app.selectbox(key=ck).value in ("", "Prueba A")
    app.selectbox(key=ck).select("Prueba B").run()
    assert not app.exception and app.dataframe[0].value["Cliente"].tolist()==["Prueba B"]
    # Simulate a changed snapshot: selected account and selected period
    # disappear. The previous closed month default is always explicitly present.
    snapshot["tasks"][:]=[r for r in snapshot["tasks"] if r["cliente"]=="Prueba A" and '2026-12' in r["id_externo"]]
    app.run()
    assert not app.exception and app.selectbox(key=pk).value=="2026-12"
    assert app.selectbox(key=ck).value==""
    assert app.dataframe[0].value["Cliente"].tolist()==["Prueba A"]
    # Re-select client, then transient None from period selectbox.
    app.selectbox(key=ck).select("Prueba A").run()
    app.selectbox(key=pk).set_value(None).run()
    assert not app.exception and app.dataframe[0].value["Período"].tolist()==["2026-12"]
    app.selectbox(key=ck).set_value(None).run()
    assert not app.exception and app.dataframe[0].value["Cliente"].tolist()==["Prueba A"]
