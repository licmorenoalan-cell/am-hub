import hashlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace
import pytest
from am_hub_fiscal_stage_key import stage_card_key, stage_observations, read_stage_events
from am_hub_fiscal_progress import build_board
from am_hub_tax_calendar import encode_metadata

UTC=timezone.utc
NOW=datetime(2027,1,1,15,tzinfo=UTC)
P="profile-unique"
C="card-unique"
K=stage_card_key(P,C,"IVA","MENSUAL","NACIONAL","2026-12")


def evt(state, operation="read", when=datetime(2027,1,1,13,tzinfo=UTC), key=K, source="authorized_reader", evidence=None):
    if evidence is None:
        evidence = "a"*64 if state in {"evidencia_descargada","acuse_verificado","vep_verificado","pago_verificado","presentacion_confirmada","borrador_verificado"} else ""
    row=dict(obligation=key,source=source,operation=operation,state=state,evidence=evidence,observed=when.isoformat(timespec="microseconds"))
    row["event_id"]=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
    return row


def case():
    return dict(clients=[dict(cliente="Cuenta autorizada",estado="Activo")],
      profiles=[dict(id=P,cliente="Cuenta autorizada",cuit="30123456781")],
      tasks=[dict(id=C,cliente="Cuenta autorizada",estado="Pendiente",id_externo=encode_metadata(dict(impuesto="IVA",obligacion="MENSUAL",jurisdiccion="NACIONAL",periodo="2026-12")))])


def test_exact_version_contract():
    canonical='["AMHUB_STAGE_CARD_V1","profile-unique","card-unique","IVA","MENSUAL","NACIONAL","2026-12"]'
    assert K==hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    for args in ((P,C,"IVA","MENSUAL","NACIONAL","2026-11"),(P,C+"2","IVA","MENSUAL","NACIONAL","2026-12"),(P+"2",C,"IVA","MENSUAL","NACIONAL","2026-12")):
        assert stage_card_key(*args)!=K
    for args in ((P,C,"IVA","mensual","NACIONAL","2026-12"),(P,C,"IVA","MENSUAL","NACIONAL","2026-13"),(P," "+C,"IVA","MENSUAL","NACIONAL","2026-12")):
        with pytest.raises(ValueError): stage_card_key(*args)


def test_legacy_fixture_and_mismatched_key_do_not_bind():
    legacy=hashlib.sha256(json.dumps([P,"2026-12","IVA"]).encode()).hexdigest()
    old_period=stage_card_key(P,C,"IVA","MENSUAL","NACIONAL","2026-11")
    observed,reason=stage_observations([evt("pago_verificado",key=legacy),evt("pago_verificado",key=old_period),evt("acuse_verificado",source="fixture")],key=K,period="2026-12",now=NOW)
    assert not observed and reason is None


def test_partial_acquisition_not_filing_and_positive_independent_observations():
    observed, reason=stage_observations([evt("evidencia_descargada",operation="download"),evt("lectura_recuperada")],key=K,period="2026-12",now=NOW)
    assert observed["Adquisición"].startswith("Evidencia descargada") and "DDJJ/acuse" not in observed
    assert "Preliquidación revisada" not in observed and "VEP" not in observed and "Pago" not in observed and "Borrador de aviso" not in observed
    assert "faltan" in reason
    observed,reason=stage_observations([evt("acuse_verificado"),evt("vep_verificado"),evt("pago_verificado")],key=K,period="2026-12",now=NOW)
    assert observed["DDJJ/acuse"]=="Acuse verificado (observado)" and observed["VEP"]=="VEP verificado (observado)" and observed["Pago"]=="Pago verificado (observado)"
    assert "Adquisición" not in observed and "Borrador de aviso" not in observed


@pytest.mark.parametrize("event", [evt("acuse_verificado",when=datetime(2026,11,30,23,tzinfo=UTC)),evt("acuse_verificado",when=datetime(2027,1,2,13,tzinfo=UTC)),evt("acuse_verificado",when=datetime(2027,1,1,13)),evt("acuse_verificado",evidence="invalid"),evt("presentacion_confirmada",operation="file"),evt("borrador_verificado",operation="draft")])
def test_invalid_times_proof_and_forbidden_ops_never_evidence(event):
    observed,reason=stage_observations([event],key=K,period="2026-12",now=NOW)
    assert not observed and "inconsistente" in reason


def test_conflict_and_exact_duplicate():
    one=evt("acuse_verificado");two=evt("acuse_verificado",evidence="b"*64)
    observed,reason=stage_observations([one,two],key=K,period="2026-12",now=NOW)
    assert not observed and "inconsistente" in reason
    observed,reason=stage_observations([one,one],key=K,period="2026-12",now=NOW)
    assert observed["DDJJ/acuse"]=="Acuse verificado (observado)"
    wrong=dict(one,event_id="b"*64)
    observed,reason=stage_observations([wrong],key=K,period="2026-12",now=NOW)
    assert not observed and "inconsistente" in reason


def test_board_reads_only_bound_keys_without_exposure():
    snap=case(); seen=[]
    def reader(keys):
        seen.append(keys)
        return [evt("acuse_verificado"),evt("pago_verificado",source="fixture"),evt("pago_verificado",key="f"*64)]
    rows,holds=build_board(snap,role="admin_general",allowed=["Cuenta autorizada"],event_reader=reader,now=NOW)
    assert seen==[(K,)] and len(rows)==1 and not holds
    assert rows[0]["DDJJ/acuse"]=="Acuse verificado (observado)" and rows[0]["Pago"]=="No verificado"
    output=json.dumps([rows,holds],ensure_ascii=False)
    assert all(x not in output for x in (K,P,C,"30123456781","a"*64))
    snap["tasks"].append(dict(snap["tasks"][0],id="other"))
    rows,holds=build_board(snap,role="admin_general",allowed=["Cuenta autorizada"],event_reader=reader,now=NOW)
    assert not rows and holds and seen==[(K,)]
    with pytest.raises(PermissionError): build_board(case(),role="contador",allowed=["Cuenta autorizada"],event_reader=reader,now=NOW)
    assert seen==[(K,)]


def test_read_gate_existing_flag_and_parameterized_authorized_only(monkeypatch):
    class Result:
        def mappings(self): return [evt("acuse_verificado")]
    class Engine:
        dialect=SimpleNamespace(name="postgresql")
        calls=[]
        def connect(self): return self
        def __enter__(self): return self
        def __exit__(self,*_): return False
        def execute(self,sql,params=None): self.calls.append((str(sql),params));return Result()
    engine=Engine()
    monkeypatch.delenv("AMHUB_FISCAL_STATUS_LEDGER",raising=False)
    assert read_stage_events(engine,[K],role="admin_general") is None and not engine.calls
    monkeypatch.setenv("AMHUB_FISCAL_STATUS_LEDGER","1")
    assert read_stage_events(engine,[K],role="equipo") is None and not engine.calls
    rows=read_stage_events(engine,[K],role="admin_general")
    assert len(rows)==1 and len(engine.calls)==3
    assert "READ ONLY" in engine.calls[0][0] and "WHERE source = :source AND obligation IN" in engine.calls[2][0]
    assert engine.calls[2][1]=={"source":"authorized_reader","keys":(K,)}
    assert K not in engine.calls[2][0]
    assert read_stage_events(SimpleNamespace(dialect=SimpleNamespace(name="sqlite")),[K],role="admin_general") is None


def test_private_reader_resolves_exact_scope_and_rejects_incomplete_duplicate():
    from am_hub_fiscal_progress import verified_stage_card_key
    snap=case()
    args=dict(role="admin_general",allowed=["Cuenta autorizada"],client="Cuenta autorizada",profile_id=P,card_id=C,tax="IVA",obligation="MENSUAL",jurisdiction="NACIONAL",period="2026-12")
    assert verified_stage_card_key(snap,**args)==K
    for override in ({"period":"2026-11"},{"profile_id":"other"},{"card_id":"other"}):
        with pytest.raises(ValueError): verified_stage_card_key(snap,**dict(args,**override))
    with pytest.raises(PermissionError): verified_stage_card_key(snap,**dict(args,role="equipo"))
    with pytest.raises(PermissionError): verified_stage_card_key(snap,**dict(args,allowed=[]))
    snap["tasks"].append(dict(snap["tasks"][0],id="unknown",id_externo="",tarea="IVA desconocido"))
    with pytest.raises(ValueError): verified_stage_card_key(snap,**args)
