from dataclasses import replace
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from decimal import Decimal

import pytest

from am_hub_fiscal_iva_operator_preview_fixture import (ReviewedScope, ReviewedInput, PROOFS,
    preview_calculation_fixture, preview_operator_calculation)
from am_hub_fiscal_iva_input_fixture import fixture_pin
from am_hub_fiscal_operator_scope import card_revision
from am_hub_fiscal_scope_export import pin_for
from am_hub_fiscal_supervised_agenda import agenda_revision
from am_hub_fiscal_card_schedule import plan
from am_hub_tax_calendar import encode_metadata
from test_fiscal_iva_input_fixture import fixture, OWNER, PERIOD, DAY

NOW=datetime(2027,1,4,13,tzinfo=timezone.utc)

class FixtureReader:
    def __init__(self,scope,reviewed): self.scope=scope;self.reviewed=reviewed;self.clock=NOW
    def read_current(self): return self.scope,self.reviewed
    def now(self): return self.clock


def setup_case():
    files,manifest,control,balances=fixture()
    client="DEMO-ACCOUNT";profile=manifest["profile"];card="DEMO-CARD"
    clients=({"cliente":client,"estado":"Activo"},)
    profiles=({"id":profile,"cliente":client,"cuit":OWNER},)
    selected=dict(id=card,cliente=client,estado="Pendiente",serie_id="DEMO-SERIE",recurrente="Sí",
                  id_externo=encode_metadata(dict(impuesto="IVA",obligacion="MENSUAL",jurisdiccion="NACIONAL",periodo=PERIOD)))
    rows,blocked=plan(profile,profile,[card],[dict(clients[0],id=profile)],profiles,[selected],_fixture=True)
    assert not blocked and len(rows)==1
    selected["fecha_limite"]=rows[0]["due"].isoformat()
    agenda=agenda_revision(dict(card=card,tax="IVA",jurisdiction="NACIONAL",period=PERIOD,
                                legal_due=selected["fecha_limite"],legal_source=rows[0]["source"]))
    proofs={r:dict(source="DEMO_REVIEW_"+r,cuit=OWNER,period=PERIOD,observed_on=DAY.isoformat(),
                   sha256=sha256(r.encode()).hexdigest()) for r in PROOFS}
    review=ReviewedInput(manifest,control,balances,proofs)
    scope=ReviewedScope("DEMO-ADMIN","admin_general",True,(client,),client,profile,card,OWNER,PERIOD,
                        pin_for(selected),card_revision(selected),agenda,NOW-timedelta(seconds=10),
                        NOW+timedelta(seconds=30),review.revision(),clients,profiles,(selected,))
    return files,FixtureReader(scope,review)


def held(result):
    assert result["mode"]=="HOLD" and "saldo_pagar" not in result
    assert not any(result[k] for k in ("presentacion_allowed","import_allowed","vep_allowed","draft_allowed","payment_allowed","external_actions"))


def test_exact_reviewed_scope_and_packet_calculates_only_fixture():
    files,reader=setup_case();out=preview_calculation_fixture(reader,files)
    assert out["mode"]=="FIXTURE_ESTIMATE_ONLY" and out["saldo_pagar"]==Decimal("49.80")
    assert OWNER not in str(out) and "DEMO-ACCOUNT" not in str(out)


@pytest.mark.parametrize("field,value",[
    ("role","cliente"),("role","admin"),("authenticated",False),("actor",""),("allowed",()),
    ("expires_at",NOW),("issued_at",NOW+timedelta(seconds=1)),
    ("expires_at",NOW+timedelta(minutes=5)),("expires_at",NOW.replace(tzinfo=None)),
    ("card","DEMO-OTHER"),("card_pin","bad"),("card_rev","bad"),("agenda_rev","bad"),
    ("cuit","DEMO-OTHER"),("period","2026-11"),("profile","DEMO-OTHER"),("source_review_rev","bad"),
])
def test_scope_mutations_hold(field,value):
    files,reader=setup_case();reader.scope=replace(reader.scope,**{field:value})
    held(preview_calculation_fixture(reader,files))


@pytest.mark.parametrize("mutation",["duplicate","duplicate_id","closed","profile_duplicate","wrong_account","changed_due"])
def test_scope_ambiguity_hold_even_if_card_pins_updated(mutation):
    files,reader=setup_case();s=reader.scope;row=s.cards[0]
    if mutation=="duplicate": reader.scope=replace(s,cards=s.cards+(dict(row,id="DEMO-B"),))
    elif mutation=="duplicate_id": reader.scope=replace(s,cards=s.cards+(dict(row,cliente="DEMO-B"),))
    elif mutation=="profile_duplicate": reader.scope=replace(s,profiles=s.profiles+(dict(s.profiles[0],id="DEMO-B"),))
    elif mutation=="wrong_account": reader.scope=replace(s,clients=({"cliente":"DEMO-B","estado":"Activo"},))
    else:
        changed=dict(row,**({"estado":"Finalizada"} if mutation=="closed" else {"fecha_limite":"2027-01-01"}))
        reader.scope=replace(s,cards=(changed,),card_rev=card_revision(changed),card_pin=pin_for(changed))
    held(preview_calculation_fixture(reader,files))


@pytest.mark.parametrize("mutation",["missing_file","different_bytes","missing_proof","wrong_proof_owner","stale_proof","reused_proof","reused_input","repinned_wrong_period"])
def test_packet_mutations_hold(mutation):
    files,reader=setup_case();r=reader.reviewed;p=r.source_proofs
    roles=sorted(p)
    if mutation=="missing_file": del files["ventas_cbte"]
    elif mutation=="different_bytes": files["ventas_cbte"]+=b"X"
    elif mutation=="missing_proof": del p[roles[0]]
    elif mutation=="wrong_proof_owner": p[roles[0]]["cuit"]="DEMO-OTHER"
    elif mutation=="stale_proof": p[roles[0]]["observed_on"]="2027-01-03"
    elif mutation=="reused_proof": p[roles[0]]["sha256"]=p[roles[1]]["sha256"]
    elif mutation=="reused_input": p[roles[0]]["sha256"]=r.manifest["files"]["ventas_cbte"]["sha256"]
    else:r.manifest["period"]="2026-11"
    reader.scope=replace(reader.scope,source_review_rev=r.revision())
    held(preview_calculation_fixture(reader,files))


def test_scope_revoked_during_calculation_even_in_place():
    files,reader=setup_case();original=reader.read_current;count=0
    def change():
        nonlocal count
        count+=1
        if count==2: reader.scope.cards[0]["estado"]="Finalizada"
        return original()
    reader.read_current=change
    held(preview_calculation_fixture(reader,files))


def test_no_source_verifier_or_actual_role_path_exists():
    files,reader=setup_case()
    def never(): raise AssertionError("Must not read live source")
    reader.read_current=never
    held(preview_operator_calculation(reader,files))


def test_errors_redacted_and_clock_expiry_rechecked():
    files,reader=setup_case();original=reader.now;count=0
    def clock():
        nonlocal count
        count+=1
        return original() if count==1 else NOW+timedelta(minutes=1)
    reader.now=clock
    held(preview_calculation_fixture(reader,files))
    def fail(): raise ValueError("PRIVATE RAW DATA")
    reader.read_current=fail
    result=preview_calculation_fixture(reader,files);held(result)
    assert "PRIVATE" not in str(result)
