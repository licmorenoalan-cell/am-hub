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
