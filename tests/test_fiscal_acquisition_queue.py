from copy import deepcopy
from datetime import datetime
import json
import pytest

from am_hub_fiscal_acquisition_queue import build_acquisition_plan, CAPABILITIES
from am_hub_fiscal_stage_key import ART, stage_card_key
from am_hub_tax_calendar import encode_metadata, resolve, metadata, load_calendar
from am_hub_fiscal_card_schedule import ROUTE
from am_hub_fiscal_progress import EVIDENCE

NOW = datetime(2027,1,1,10,tzinfo=ART)


def valid_cuit(prefix):
    check=11-sum(int(n)*w for n,w in zip(prefix,(5,4,3,2,7,6,5,4,3,2)))%11
    return prefix+str(0 if check==11 else 9 if check==10 else check)


def item(tax, obligation, jurisdiction, period, who, prefix="3012345678", **profile_fields):
    who_label="Cliente ficticio " + who
    cuit=valid_cuit(prefix)
    profile=dict(id="private-profile-"+who,cliente=who_label,cuit=cuit,**profile_fields)
    raw=dict(impuesto=tax,obligacion=obligation,jurisdiccion=jurisdiction,periodo=period,terminacion=int(cuit[-1]))
    result=resolve({"id_externo": encode_metadata(raw)})
    task=dict(id="private-card-"+who,cliente=who_label,estado="Pendiente",tarea="texto privado 12345678901",categoria="Impuestos",
              recurrente="Sí",serie_id="private-series-"+who,frecuencia="Mensual",intervalo=2 if obligation=="ANTICIPO_PH" else 1,
              fecha_limite=result["fecha"],id_externo=encode_metadata(result["contexto"]))
    return dict(cliente=who_label,estado="Activo"),profile,task


def snapshot(*items):
    return dict(zip(("clients","profiles","tasks"),map(list,zip(*items))))


def run(s,now=NOW,**kw):
    return build_acquisition_plan(s,role="admin_general",allowed={r["cliente"] for r in s["clients"]},now=now,**kw)


def iva(who="A"):
    return item("IVA","MENSUAL","NACIONAL","2026-12",who,condicion_iva="Responsable inscripto")


def mono():
    return item("MONOTRIBUTO","MENSUAL","NACIONAL","2027-01","B",prefix="2012345678",condicion_iva="Monotributo")


def test_7_routes_and_plan_identity_is_deterministic_no_writer():
    assert set(ROUTE)==set(CAPABILITIES)
    s=snapshot(iva(),mono())
    a,b=run(s),run(deepcopy(s))
    assert a==b and a["mode"]=="preview_only"
    p=[p for p in a["plans"] if p["display"]["Impuesto"]=="IVA"][0]
    assert p["display"]["Estado plan"]=="Requiere adquisición supervisada"
    assert p["display"]["Inicio sugerido de preparación"]=="2027-01-01"
    assert all(p["display"][key]=="No verificado" for key in EVIDENCE)
    assert all(x["display"]["Ejecución"]=="No programada" for x in a["plans"])
    display=json.dumps([x["display"] for x in a["plans"]])
    assert all(x not in display for x in ("private-card", "private-profile","private-series",s["profiles"][0]["cuit"],p["id"],p["revision"],"12345678901"))
    s["tasks"][0]["estado"]="En curso"
    newer=run(s)
    np=[x for x in newer["plans"] if x["display"]["Impuesto"]=="IVA"][0]
    assert p["id"]==np["id"] and p["revision"]!=np["revision"]


def test_exact_date_mismatch_regime_unknown_preventive_and_duplicate_hold():
    for mod in (lambda s: s["tasks"][0].update(fecha_limite="2027-01-31"),
                lambda s: s["profiles"][0].update(condicion_iva="Monotributo"),
                lambda s: s["tasks"][0].update(id_externo=encode_metadata(dict(metadata(s["tasks"][0]),modo_fecha="preventiva_sin_cuit"))),
                lambda s: s["tasks"][0].update(id_externo=encode_metadata(dict(metadata(s["tasks"][0]),estado="pendiente"))),
                lambda s: s["tasks"][0].update(id_externo=encode_metadata(dict(metadata(s["tasks"][0]),fuente="https://invalid.example/"))),
                lambda s: s["tasks"][0].update(serie_id=""),
                lambda s: s["tasks"][0].update(estado="Pausada")):
        s=snapshot(iva());mod(s)
        assert run(s)["plans"][0]["display"]["Estado plan"]=="HOLD"
    s=snapshot(iva());s["tasks"].append(dict(s["tasks"][0],id="conflicting-duplicate"))
    a=run(s)
    assert not a["plans"] and a["identity_holds"][0]["Tarjetas"]==2
    s=snapshot(iva());s["tasks"].append(dict(s["tasks"][0],id="unknown",id_externo="legacy"))
    a=run(s);assert a["plans"][0]["display"]["Estado plan"]=="HOLD" and a["plans"][0]["id"] is None


def test_windows_and_administrative_done_does_not_prove_filing():
    s=snapshot(iva(),mono())
    out=run(s,datetime(2026,12,31,12,tzinfo=ART))
    assert [p for p in out["plans"] if p["display"]["Impuesto"]=="IVA"][0]["display"]["Estado plan"]=="HOLD"
    mp=[p for p in run(s)["plans"] if p["display"]["Impuesto"]=="MONOTRIBUTO"][0]
    assert mp["display"]["Estado plan"]=="Esperar ventana" and mp["display"]["Inicio sugerido de preparación"]=="2027-01-17"
    s["tasks"][0]["estado"]="Finalizada"
    row=[p for p in run(s)["plans"] if p["display"]["Impuesto"]=="IVA"][0]["display"]
    assert row["Estado plan"]=="Histórico" and row["DDJJ/acuse"]=="No verificado"


def test_scoped_operator_hold_only_and_positive_or_wrong_key_ignored():
    from hashlib import sha256
    from datetime import timezone
    s=snapshot(iva())
    key=stage_card_key(s["profiles"][0]["id"],s["tasks"][0]["id"],"IVA","MENSUAL","NACIONAL","2026-12")
    row=dict(obligation=key,observed=datetime(2027,1,1,9,tzinfo=ART).astimezone(timezone.utc).isoformat(timespec="microseconds"),
             operation="download",state="evidencia_descargada",evidence="a"*64,source="authorized_reader")
    row["event_id"]=sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
    # Positive events remain unverified in this one-card operator HOLD pilot.
    p=run(s,event_reader=lambda keys:[row])["plans"][0]["display"]
    assert p["Adquisición"]=="No verificado" and p["DDJJ/acuse"]=="No verificado"
    row.update(source="authorized_operator",operation="read",state="revision_requerida",evidence="")
    row.pop("event_id")
    row["event_id"]=sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
    p=run(s,event_reader=lambda keys:[row])["plans"][0]["display"]
    assert p["Estado plan"]=="HOLD" and "declarada por operador" in p["Observación operadora"] and p["Adquisición"]=="No verificado"
    bad=dict(row,event_id="0"*64)
    assert "contradictorias" in run(s,event_reader=lambda keys:[bad])["plans"][0]["display"]["Próximo paso"]
    mixed=dict(row,source="authorized_reader")
    assert run(s,event_reader=lambda keys:[row,mixed])["plans"][0]["display"]["Observación operadora"]=="No registrada"


def test_authorization_and_no_unsafe_user_visible_keys():
    s=snapshot(iva())
    with pytest.raises(PermissionError):build_acquisition_plan(s,role="equipo",allowed=[],now=NOW)
    assert not build_acquisition_plan(s,role="admin_general",allowed=[],now=NOW)["plans"]
    from am_hub_fiscal_acquisition_queue_ui import render
    class Dummy: session_state={"role":"equipo"}
    render(Dummy(),object())


def test_actual_ui_readonly_plan_no_id_or_write(monkeypatch):
    import am_hub_fiscal_acquisition_queue_ui as ui
    s=snapshot(iva(),mono())
    seen=[]
    monkeypatch.setattr(ui,"snapshot_acquisition",lambda engine:(seen.append(engine) or s))
    monkeypatch.delenv("AMHUB_FISCAL_STATUS_LEDGER",raising=False)
    monkeypatch.setattr(ui,"live_enabled",lambda:False)
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW.astimezone(tz)
    monkeypatch.setattr(ui,"datetime",Clock)
    class Stub:
        session_state={"role":"admin_general"}
        tables=[]
        def subheader(self,*a):pass
        def caption(self,*a):pass
        def info(self,*a):pass
        def warning(self,*a):pytest.fail("Unexpected read error")
        def selectbox(self,label,opts,index=0,**kw): return opts[index]
        def markdown(self,*a):pass
        def dataframe(self,rows,**kw):self.tables.append(rows)
    stub=Stub();engine=object();ui.render(stub,engine,ledger_engine_factory=lambda:pytest.fail("Disabled reader called"))
    assert seen==[engine] and len(stub.tables)==1 and len(stub.tables[0])==2
    assert all("id" not in row and "revision" not in row and row["Ejecución"]=="No programada" for row in stub.tables[0])


def test_ui_passes_only_dedicated_factory_and_exact_card_keys(monkeypatch):
    import am_hub_fiscal_acquisition_queue_ui as ui
    s=snapshot(iva(),mono())
    monkeypatch.setattr(ui,"snapshot_acquisition",lambda engine:s)
    monkeypatch.setattr(ui,"live_enabled",lambda:True)
    keys_expected={stage_card_key(p["id"],t["id"],*route,period) for p,t,route,period in (
        (s["profiles"][0],s["tasks"][0],("IVA","MENSUAL","NACIONAL"),"2026-12"),
        (s["profiles"][1],s["tasks"][1],("MONOTRIBUTO","MENSUAL","NACIONAL"),"2027-01"))}
    seen=[]
    generic=object()
    def dedicated():pytest.fail("Reader must decide whether to connect")
    def scoped(factory,keys,*,role):
        seen.append((factory,set(keys),role));return None
    monkeypatch.setattr(ui,"read_scoped_hold",scoped)
    class Stub:
        session_state={"role":"admin_general"}
        def subheader(self,*a):pass
        def caption(self,*a):pass
        def info(self,*a):pass
        def warning(self,*a):pytest.fail("Unexpected read error")
        def selectbox(self,label,opts,index=0,**kw):return opts[index]
        def markdown(self,*a):pass
        def dataframe(self,rows,**kw):pass
    ui.render(Stub(),generic,ledger_engine_factory=dedicated)
    assert seen==[(dedicated,keys_expected,"admin_general")]
    seen.clear()
    ui.render(Stub(),generic)
    assert seen==[(None,keys_expected,"admin_general")]


@pytest.mark.parametrize("jurisdiction,label", [
    ("CABA", "AGIP - CABA"),
    ("BUENOS AIRES", "ARBA - Buenos Aires"),
])
def test_local_full_authority_label_matches_canonical_route_without_changing_profile(jurisdiction, label):
    s = snapshot(item("IIBB", "MENSUAL", jurisdiction, "2026-12", "A",
                      iibb_regimen="Local", iibb_jurisdiccion=label))
    original = deepcopy(s)
    canonical = deepcopy(s)
    canonical["profiles"][0]["iibb_jurisdiccion"] = jurisdiction
    plan = run(s)["plans"][0]
    expected = run(canonical)["plans"][0]
    assert plan["id"] == expected["id"]
    # Raw profile revision remains separately bound, no data normalization.
    assert plan["revision"] != expected["revision"]
    assert plan["display"] == expected["display"]
    assert plan["display"]["Vencimiento oficial"] != "No verificado"
    assert plan["display"]["Estado plan"] == "Requiere adquisición supervisada"
    assert plan["display"]["Ejecución"] == "No programada"
    assert all(plan["display"][field] == "No verificado" for field in EVIDENCE)
    assert s == original


@pytest.mark.parametrize("route,regime,label", [
    (("IIBB", "MENSUAL", "CABA"), "", "AGIP - CABA"),
    (("IIBB", "MENSUAL", "CABA"), "Convenio Multilateral", "AGIP - CABA"),
    (("IIBB", "MENSUAL", "CABA"), "Local", "ARBA - Buenos Aires"),
    (("IIBB", "MENSUAL", "CABA"), "Local", "AGIP"),
    (("IIBB", "MENSUAL", "CABA"), "Local", "AGIP - CABA / otro"),
    (("IIBB", "MENSUAL", "CABA"), "Local", ""),
    (("IIBB", "MENSUAL", "BUENOS AIRES"), "Local", "AGIP - CABA"),
    (("IIBB", "MENSUAL", "BUENOS AIRES"), "Local", "ARBA"),
    (("IIBB", "CM03", "COMARB"), "Convenio Multilateral", "AGIP - CABA"),
    (("IIBB", "CM03", "COMARB"), "Convenio Multilateral", "901 - CABA"),
])
def test_unknown_wrong_regime_or_noncatalog_label_cannot_supply_official_due(route, regime, label):
    s = snapshot(item(*route, "2026-12", "A", iibb_regimen=regime, iibb_jurisdiccion=label))
    row = run(s)["plans"][0]["display"]
    assert row["Estado plan"] == "HOLD"
    assert row["Vencimiento oficial"] == "No verificado"
    assert row["Fuente oficial"] == "No verificada"
    assert row["Ejecución"] == "No programada"
    assert "régimen y jurisdicción" in row["Próximo paso"]


def test_local_known_label_does_not_clear_legacy_identity_hold_or_unverified_iva():
    s = snapshot(item("IIBB", "MENSUAL", "CABA", "2026-12", "A",
                      iibb_regimen="Local", iibb_jurisdiccion="AGIP - CABA"))
    s["tasks"].append(dict(s["tasks"][0], id="legacy", id_externo="legacy"))
    out = run(s)
    assert out["plans"][0]["display"]["Estado plan"] == "HOLD"
    assert out["plans"][0]["id"] is None
    assert out["identity_holds"]
    s = snapshot(item("IVA", "MENSUAL", "NACIONAL", "2026-12", "A",
                      condicion_iva="", iibb_regimen="Local", iibb_jurisdiccion="AGIP - CABA"))
    row = run(s)["plans"][0]["display"]
    assert row["Estado plan"] == "HOLD" and row["Vencimiento oficial"] == "No verificado"


@pytest.mark.parametrize("make", [iva, mono])
def test_overdue_plan_requires_current_official_status_first_but_due_today_is_not_overdue(make):
    from datetime import date, timedelta
    s = snapshot(make())
    due = date.fromisoformat(s["tasks"][0]["fecha_limite"])
    on_due = datetime.combine(due, datetime.min.time(), tzinfo=ART)
    today = run(s, on_due)["plans"][0]["display"]
    assert today["Ventana"] == "Vence hoy"
    assert today["Estado plan"] == "Requiere adquisición supervisada"
    assert today["Ejecución"] == "No programada"

    tomorrow = run(s, on_due + timedelta(days=1))["plans"][0]["display"]
    assert tomorrow["Ventana"] == "Vencida"
    assert tomorrow["Estado plan"] == "HOLD"
    assert tomorrow["Vencimiento oficial"] == due.isoformat()
    assert "verificar presentación si corresponde" in tomorrow["Próximo paso"]
    assert "imputación vigente" in tomorrow["Próximo paso"]
    assert tomorrow["Ejecución"] == "No programada"
    assert all(tomorrow[k] == "No verificado" for k in EVIDENCE)

    s["tasks"][0]["estado"] = "Finalizada"
    historical = run(s, on_due + timedelta(days=1))["plans"][0]["display"]
    assert historical["Estado plan"] == "Histórico"
    assert historical["DDJJ/acuse"] == "No verificado"
    assert historical["Pago"] == "No verificado"
    assert historical["Ejecución"] == "No programada"


def test_overdue_plan_preserves_existing_observed_blocker():
    from datetime import date, timedelta, timezone
    from hashlib import sha256
    s = snapshot(iva())
    due = date.fromisoformat(s["tasks"][0]["fecha_limite"])
    now = datetime.combine(due + timedelta(days=1), datetime.min.time(), tzinfo=ART)
    key = stage_card_key(s["profiles"][0]["id"], s["tasks"][0]["id"], "IVA", "MENSUAL", "NACIONAL", "2026-12")
    row = dict(obligation=key, observed=(now - timedelta(minutes=1)).astimezone(timezone.utc).isoformat(timespec="microseconds"),
               operation="read", state="sesion_pausada", evidence="", source="authorized_operator")
    row["event_id"] = sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
    out = run(s, now, event_reader=lambda _: [row])["plans"][0]["display"]
    assert out["Estado plan"] == "HOLD"
    assert out["Próximo paso"] == "Resolver observación operadora; no acredita consulta, adquisición ni trámite."
    assert "declarada por operador" in out["Observación operadora"]
    assert out["DDJJ/acuse"] == "No verificado"


def test_autonomos_identity_exceptions_reconcile_existing_eight_plus_two_and_unknown():
    # Eight personal profiles, one corporate holder, one missing personal
    # profile; all ten cards are administrative En revisión only.
    cases = [
        item("AUTONOMOS", "MENSUAL", "NACIONAL", "2026-12", str(i),
             prefix=f"20123456{i:02d}", condicion_iva="Responsable inscripto")
        for i in range(9)
    ]
    cases[8] = item("AUTONOMOS", "MENSUAL", "NACIONAL", "2026-12", "8",
                    prefix="3012345678", condicion_iva="Responsable inscripto")
    cases.append(item("AUTONOMOS", "MENSUAL", "NACIONAL", "2026-12", "9",
                      prefix="2012345699", condicion_iva="Responsable inscripto"))
    s = snapshot(*cases)
    s["profiles"].pop()
    for task in s["tasks"]:
        task["estado"] = "En revisión"
    s["tasks"][8]["fecha_limite"] = "2027-01-06"
    s["tasks"][9]["fecha_limite"] = None
    original = deepcopy(s)
    seen=[]
    result = run(s, event_reader=lambda keys: seen.extend(keys))
    assert len(result["plans"]) == 8
    assert len(seen) == 8
    holds = result["identity_holds"]
    assert sum(h["Tarjetas"] for h in holds) == 2
    assert all(h["Estado plan"] == "HOLD" and h["Impuesto"] == "AUTONOMOS"
               and h["Período"] == "2026-12" for h in holds)
    assert {h["Estado tarjeta / vencimiento registrado (no validado)"] for h in holds} == {
        "En revisión · 2027-01-06 (1)", "En revisión · No registrado (1)"}
    assert all(h[k] == "No verificado" for h in holds for k in EVIDENCE)
    assert any("persona humana" in h["Motivo"] for h in holds)
    assert any("ausente" in h["Motivo"] for h in holds)
    assert s == original
    payload = json.dumps(holds)
    assert all(secret not in payload for secret in ("private-card", "private-profile", "private-series", "12345678901"))
    # No invented month/tax or binding for a legacy row.
    s["tasks"].append(dict(s["tasks"][9], id="private-legacy", id_externo="legacy",
                           estado="Finalizada"))
    output = run(s)
    assert any(h["Período"] == "Sin período verificable" and
               h["Impuesto"] == "Sin impuesto verificable" for h in output["identity_holds"])


def test_agenda_filter_includes_hold_only_tax_and_client_without_private_fields(monkeypatch):
    import am_hub_fiscal_acquisition_queue_ui as ui
    s = snapshot(iva(), item("AUTONOMOS", "MENSUAL", "NACIONAL", "2026-12", "B",
                             prefix="3012345689"))
    s["tasks"][1]["estado"] = "En revisión"
    s["tasks"][1]["fecha_limite"] = "2027-01-07"
    monkeypatch.setattr(ui, "snapshot_acquisition", lambda engine: s)
    monkeypatch.setattr(ui, "live_enabled", lambda: False)
    monkeypatch.setattr(ui, "read_scoped_hold", lambda *a, **kw: None)
    class Stub:
        session_state = {"role":"admin_general"}
        def __init__(self):
            self.tables=[]; self.markdowns=[]
        def subheader(self,*a): pass
        def caption(self,*a): pass
        def info(self,*a): pass
        def warning(self,*a): pytest.fail("Unexpected read error")
        def markdown(self, label): self.markdowns.append(label)
        def dataframe(self, rows, **kw): self.tables.append(rows)
        def selectbox(self,label,opts,index=0,**kw):
            choices={"Período":"2026-12","Impuesto":"AUTONOMOS","Cliente":"Cliente ficticio B"}
            result=choices.get(label,opts[index])
            assert result in opts
            return result
    stub=Stub()
    ui.render(stub,object())
    assert len(stub.tables) == 1
    assert stub.tables[0][0]["Cliente"] == "Cliente ficticio B"
    assert stub.tables[0][0]["Estado tarjeta / vencimiento registrado (no validado)"] == "En revisión · 2027-01-07 (1)"
    assert any("1 con período explícito / 0" in h for h in stub.markdowns)
    assert all(k not in json.dumps(stub.tables) for k in ("private-card","private-profile","private-series"))
    # An unrelated known month does not leak into December selection.
    # Unknown legacy metadata is separately displayed, not attributed to Dec.
    s["tasks"].append(dict(s["tasks"][1], id="private-previous",
                           id_externo=encode_metadata(dict(impuesto="AUTONOMOS",
                                                          obligacion="MENSUAL",
                                                          jurisdiccion="NACIONAL",
                                                          periodo="2026-11"))))
    s["tasks"].append(dict(s["tasks"][1], id="private-legacy", id_externo="legacy"))
    stub=Stub()
    ui.render(stub, object())
    assert len(stub.tables) == 2
    assert {r["Período"] for r in stub.tables[0]} == {"2026-12"}
    assert {r["Período"] for r in stub.tables[1]} == {"Sin período verificable"}
    assert any("1 con período explícito / 1" in h for h in stub.markdowns)
    assert any("no imputadas al mes seleccionado" in h for h in stub.markdowns)
    from types import SimpleNamespace
    monkeypatch.setattr(ui,"snapshot_acquisition",lambda _:pytest.fail("Unauthorized read"))
    ui.render(SimpleNamespace(session_state={"role":"cliente"}),object())
