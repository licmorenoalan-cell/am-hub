from datetime import date
import json
from hashlib import sha256
from copy import deepcopy

import pytest

from am_hub_tax_calendar import load_calendar,encode_metadata,metadata,resolve
from am_hub_fiscal_calendar_publications import (FORMAT,compile_publications,entry_revision,
    watch_publication_coverage,preview_pending_calendar_changes)

DAY=date(2026,12,26)
ROUTE=dict(impuesto="IVA",obligacion="MENSUAL",jurisdiccion="NACIONAL")
# These date changes and publication bytes are wholly invented tests, never
# entries in the actual official catalog. Existing COMARB rows are public.
SOURCE="https://seti.afip.gob.ar/av/seleccionVencimientos.do"
EVIDENCE=b"SYNTHETIC calendar publication test"


def base_entry():
    return dict(ROUTE,periodo="2026-12",terminaciones=list(range(10)),vencimiento="2027-01-22",
                fuente=SOURCE,norma="SYNTHETIC previous review",verificado=True,verificado_el="2026-12-24")


def packet(*,kind="revision",pid="SYNTHETIC-1",evidence=EVIDENCE,entry=None,url=SOURCE,source_id="arca_agenda",
           published="2026-12-25",reviewed="2026-12-26"):
    if entry is None:
        r=base_entry()
        entry=dict(ROUTE,regimen="iva_ri",periodo="2026-12",terminaciones=[0,1],vencimiento="2027-01-20",
                   replaces={str(d):entry_revision(r,d) for d in (0,1)})
    m=dict(format=FORMAT,source_id=source_id,publication_id=pid,kind=kind,url=url,
           norma="SYNTHETIC official-shaped test",published_on=published,reviewed_on=reviewed,
           evidence_sha256=sha256(evidence).hexdigest(),entries=[entry] if isinstance(entry,dict) else entry)
    return json.dumps(m).encode(),evidence


def test_verified_real_public_catalog_comarb_2027_coverage_no_dates_added():
    rows=load_calendar()
    assert len(rows)==140 and sum(r["vencimiento"].startswith("2027-01") for r in rows)==23
    cm=[r for r in rows if r["obligacion"]=="CM03" and r["periodo"].startswith("2027-")]
    assert len(cm)==48 and len({r["periodo"] for r in cm})==12
    r=compile_publications(rows,[],as_of=DAY)
    assert r["catalog"]==rows and not r["journal"] and r["disposition"]=="reviewed_catalog_candidate_only",r
    plan=watch_publication_coverage(rows,as_of=DAY)
    result={tuple(x["route"]):x for x in plan["routes"]}
    assert all(not x["period"].startswith("2027-") for x in result[("IIBB","CM03","COMARB")]["missing_official_slots"])
    assert result[("IVA","MENSUAL","NACIONAL")]["missing_official_slots"]
    assert all("vencimiento" not in x for x in plan["routes"])
    assert all(x["check_even_when_covered"] for x in plan["sources"])
    assert not plan["scheduler_installed"]


@pytest.mark.parametrize("new_date,direction",[("2027-01-20","earlier"),("2027-01-29","later")])
def test_explicit_official_revision_splits_only_affected_digits_and_idempotent(new_date,direction):
    row=base_entry();m=packet()
    p=json.loads(m[0]);p["entries"][0]["vencimiento"]=new_date;m=(json.dumps(p).encode(),m[1])
    r=compile_publications([row],[m,m],as_of=DAY)
    assert r["disposition"]=="reviewed_catalog_candidate_only" and r["duplicate_publications_ignored"]==1
    assert r["digit_slots"]==10 and len(r["catalog"])==2
    assert set(x["direction"] for x in r["journal"][0]["changes"])=={direction}
    for digit in range(10):
        expected=new_date if digit in (0,1) else row["vencimiento"]
        assert next(x["vencimiento"] for x in r["catalog"] if digit in x["terminaciones"])==expected
    assert row==base_entry() # no mutation
    assert r==compile_publications([row],[m,m],as_of=DAY)


def test_new_year_publication_fills_only_explicit_slots_unknown_stays_unknown():
    row=base_entry()
    entry=dict(ROUTE,regimen="iva_ri",periodo="2027-02",terminaciones=[4,5],vencimiento="2027-03-22",replaces={})
    p=packet(kind="monthly",entry=entry)
    result=compile_publications([row],[p],as_of=DAY);assert result["digit_slots"]==12
    task=lambda d:dict(id_externo=encode_metadata(dict(ROUTE,periodo="2027-02",terminacion=d)))
    assert resolve(task(4),calendar=result["catalog"])["fecha"]=="2027-03-22"
    unknown=resolve(task(6),calendar=result["catalog"])
    assert unknown["fecha"]=="" and unknown["contexto"]["estado"]=="pendiente"
    assert compile_publications([row],[],as_of=DAY)["catalog"]==[row]


@pytest.mark.parametrize("mutation",["wrong_host","wrong_route_host","wrong_regime","bad_pin","missing_prior","stale_prior","without_revision","ambiguous_base","unpublished","duplicate_digit","changed_same_id"])
def test_publication_conflicts_hold_without_partial_catalog(mutation):
    row=base_entry();raw,evidence=packet();p=json.loads(raw);entries=[row]
    if mutation=="wrong_host":p["url"]="https://seti.afip.gob.ar.evil.example/"
    elif mutation=="wrong_route_host":p["url"]="https://www.ca.gob.ar/demo"
    elif mutation=="wrong_regime":p["entries"][0]["regimen"]="simplificado"
    elif mutation=="bad_pin":p["evidence_sha256"]="0"*64
    elif mutation=="missing_prior":p["entries"][0]["replaces"]={}
    elif mutation=="stale_prior":p["entries"][0]["replaces"]["1"]="0"*64
    elif mutation=="without_revision":p["kind"]="monthly";p["entries"][0]["replaces"]={}
    elif mutation=="ambiguous_base":entries.append(deepcopy(row))
    elif mutation=="unpublished":p["published_on"]="2027-01-01"
    elif mutation=="duplicate_digit":p["entries"][0]["terminaciones"]=[0,0,1]
    packets=[(json.dumps(p).encode(),evidence)]
    if mutation=="changed_same_id":
        q=deepcopy(p);q["entries"][0]["vencimiento"]="2027-01-19";packets.append((json.dumps(q).encode(),evidence))
    r=compile_publications(entries,packets,as_of=DAY)
    assert r["disposition"]=="HOLD" and "catalog" not in r and r["external_actions"]==0


def test_only_exact_pending_cards_proposed_no_completed_or_in_progress_mutation():
    baseline=[base_entry()];candidate=compile_publications(baseline,[packet()],as_of=DAY)["catalog"]
    # Valid synthetic check-digit identity with last digit 9. Test revision
    # targeting 9 separately so no real identifier is used.
    base=base_entry()
    p=packet(entry=dict(ROUTE,regimen="iva_ri",periodo="2026-12",terminaciones=[9],vencimiento="2027-01-20",
                         replaces={"9":entry_revision(base,9)}))
    candidate=compile_publications(baseline,[p],as_of=DAY)["catalog"]
    def card(n,client,state,period="2026-12",date="2027-01-22"):
        return dict(id="DEMO-"+str(n),cliente=client,estado=state,
                    id_externo=encode_metadata(dict(ROUTE,periodo=period,terminacion=9,estado="verificado",fuente=SOURCE)),
                    fecha_limite=date,comentarios="synthetic retained",tarea="IVA")
    cards=[card(1,"DEMO-A","Pendiente"),card(2,"DEMO-B","Finalizada"),card(3,"DEMO-C","En curso"),
           card(4,"DEMO-D","Pendiente","2027-01","2027-02-22"),
           card(5,"DEMO-E","Pendiente"),card(6,"DEMO-E","Finalizada")]
    profiles=[dict(id="PF-"+c,cliente=c,cuit="00000000019") for c in ("DEMO-A","DEMO-B","DEMO-C","DEMO-D","DEMO-E")]
    before=deepcopy(cards)
    r=preview_pending_calendar_changes(cards,profiles,baseline,candidate,include_private_patches=True)
    assert cards==before and r["suggested_count"]==2,r
    assert r["counts"]["not_pending_untouched"]==3 and r["counts"]["ambiguous_card"]==1
    p={x["card"]:x for x in r["private_patches"]}
    assert p["DEMO-1"]["after"]["fecha_limite"]=="2027-01-20"
    assert p["DEMO-4"]["after"]["fecha_limite"]=="" and "Calendario oficial" in p["DEMO-4"]["after"]["comentarios"]
    assert metadata(dict(id_externo=p["DEMO-4"]["after"]["id_externo"]))["estado"]=="pendiente"
    for row in cards:
        if row["id"] in p:row.update(p[row["id"]]["after"])
    replay=preview_pending_calendar_changes(cards,profiles,candidate,candidate)
    assert replay["suggested_count"]==0 and "private_patches" not in replay


def test_older_revision_cannot_supersede_active_newer_publication():
    row=base_entry();row["published_on"]="2026-12-26"
    p=packet(entry=dict(ROUTE,regimen="iva_ri",periodo="2026-12",terminaciones=[9],vencimiento="2027-01-20",
                         replaces={"9":entry_revision(row,9)}))
    assert compile_publications([row],[p],as_of=DAY)["reason"]=="revision_older_than_active_publication"

def test_projection_refuses_missing_publication_to_erase_prior_slot():
    assert preview_pending_calendar_changes([],[],[base_entry()],[])["reason"]=="catalog_slot_removed"


def test_repeated_active_revision_on_new_baseline_is_idempotent():
    row=base_entry();p=packet()
    initial=compile_publications([row],[p],as_of=DAY)
    repeated=compile_publications(initial["catalog"],[p],as_of=DAY)
    assert repeated["disposition"]=="reviewed_catalog_candidate_only",repeated
    assert repeated["candidate_sha256"]==initial["candidate_sha256"] and not repeated["journal"]
    assert repeated["duplicate_publications_ignored"]==1
    # Same published ID with different manifest is a conflict, not a replacement.
    doc=json.loads(p[0]);doc["entries"][0]["vencimiento"]="2027-01-19"
    assert compile_publications(initial["catalog"],[(json.dumps(doc).encode(),p[1])],as_of=DAY)["reason"]=="active_publication_id_conflict"
