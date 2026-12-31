"""Reference-free CCMA documentary preselection: one monthly Mono card, no VEP.

This consumes only privately retained, operator-reviewed observations.
Neither the card projection nor a visible no-row query establishes current
authority, debt, payment, absence of VEP or its generation.
"""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import re

from am_hub_fiscal_card_schedule import TZ, plan, preview_existing_scope
from am_hub_fiscal_scope_export import CARD_FIELDS, CLIENT_FIELDS, PROFILE_FIELDS
from am_hub_fiscal_operator_scope import card_revision
from am_hub_fiscal_supervised_agenda import agenda_revision
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_tax_calendar import metadata, encode_metadata
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_recurrence import specimen
from am_hub_fiscal_iva_acquired_intake import _Pins

FORMAT="AMHUB-CCMA-PRESELECTION-1"
SCOPE_FORMAT="AMHUB-CCMA-PRESELECTION-SCOPE-1"
SCOPE_NAME="alcance-ccma-preseleccion.json"
OBS_FORMAT="AMHUB-CCMA-PRESELECTION-OBSERVATION-1"
ROLES=("ccma_review","seti_review","payment_review","selection_review")
MAX_MANIFEST=65536
ROUTE=("MONOTRIBUTO","NACIONAL")
# Narrow observed code inventory of the pilot screen, not legal eligibility
# or a complete Mono component catalogue. Other codes require a reviewed case.
VISIBLE_CODES={("020","019","019"),("020","019","051")}


def _need(ok):
    if not ok:raise ValueError("ccma_preselection_unverified")


def _pin(raw):return sha256(raw).hexdigest()


def _held(stage,**extra):
    return dict(mode="CCMA_PRESELECTION_DOCUMENTARY_ONLY",disposition="HOLD",stage=stage,
                authority_verified=False,session_verified=False,source_authority_verified=False,
                debt_verified=False,payment_verified=False,vep_absence_verified=False,
                vep_generated=False,selection_authorized=False,vep_allowed=False,
                query_authorized=False,download_authorized=False,payment_allowed=False,
                draft_allowed=False,send_allowed=False,writer_enabled=False,external_actions=0,**extra)


def decode_scope(raw,*,today,fixture=False):
    """A reviewed local account/card snapshot, not a reference or grant."""
    _need(type(raw) is bytes and 0<len(raw)<=MAX_MANIFEST and type(today) is date and type(fixture) is bool)
    s=read_unique_json(raw)
    _need(type(s) is dict and set(s)=={"format","client","profile","cuit","card","period","route",
         "clients","profiles","cards","reviewed_card_revision","reviewed_agenda_revision"} and
         s["format"]==SCOPE_FORMAT and s["route"]==list(ROUTE) and
         type(s["period"]) is str and re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])",s["period"]) and
         s["period"]<=today.strftime("%Y-%m"))
    for key in ("clients","profiles","cards"):
        _need(type(s[key]) is list and len(s[key])==1 and type(s[key][0]) is dict)
    account,profile,card=(s[k][0] for k in ("clients","profiles","cards"))
    _need(set(account)==set(CLIENT_FIELDS)|({"id"} if fixture else set()) and
          set(profile)==set(PROFILE_FIELDS) and set(card)==set(CARD_FIELDS) and
          s["client"]==account["cliente"]==profile["cliente"]==card["cliente"] and
          s["profile"]==profile["id"] and s["card"]==card["id"] and card["estado"]=="Pendiente" and
          validate_cuit(s["cuit"])==validate_cuit(profile["cuit"]) and
          card_revision(card)==s["reviewed_card_revision"])
    meta=metadata(card)
    _need(set(meta)>={"impuesto","obligacion","jurisdiccion","periodo"} and
          set(meta)<={"impuesto","obligacion","jurisdiccion","periodo","terminacion","modo_fecha"} and
          card["id_externo"]==encode_metadata(meta) and
          (meta["impuesto"],meta["obligacion"],meta["jurisdiccion"],meta["periodo"])==
          ("MONOTRIBUTO","MENSUAL","NACIONAL",s["period"]))
    if fixture:
        rows,blocked=plan(account["id"],s["profile"],[s["card"]],s["clients"],s["profiles"],s["cards"],_fixture=True)
    else:
        rows,blocked=preview_existing_scope(s["profile"],s["client"],s["cuit"],[s["card"]],
                                             s["clients"],s["profiles"],s["cards"])
    _need(not blocked and len(rows)==1)
    r=rows[0]
    _need((r["key"].tax,r["key"].jurisdiction,r["key"].period)==(*ROUTE,s["period"])
          and card["fecha_limite"]==r["due"].isoformat()
          and agenda_revision(dict(card=s["card"],tax=ROUTE[0],jurisdiction=ROUTE[1],period=s["period"],
              legal_due=r["due"].isoformat(),legal_source=r["source"]))==s["reviewed_agenda_revision"])
    return dict(owner=validate_cuit(s["cuit"]),period=s["period"],legal_due=r["due"].isoformat(),
                scope_sha256=_pin(raw),observed_on=today.isoformat())


def build_scope(*,client,profile,cuit,card,period,clients,profiles,cards,today,fixture=False):
    """Prepare the reference-free reduced projection from approved local inputs.

    Caller must supply the already authorized scoped snapshot, including all
    candidate cards for this obligation (closed as well as open). This reader
    does not discover client records, issue a grant or attest snapshot liveness.
    """
    _need(type(today) is date and type(fixture) is bool and len(clients)==len(profiles)==1)
    _need(clients[0]["cliente"]==profiles[0]["cliente"]==client and profiles[0]["id"]==profile
          and validate_cuit(profiles[0]["cuit"])==validate_cuit(cuit))
    matches=[r for r in cards if r.get("cliente")==client and
             tuple(metadata(r).get(k) for k in ("impuesto","obligacion","jurisdiccion","periodo"))==
             ("MONOTRIBUTO","MENSUAL","NACIONAL",period)]
    _need(len(matches)==1 and matches[0]["id"]==card and sum(row.get("id")==card for row in cards)==1)
    if fixture:
        rows,blocked=plan(clients[0]["id"],profile,[card],clients,profiles,cards,_fixture=True)
    else:
        rows,blocked=preview_existing_scope(profile,client,cuit,[card],clients,profiles,cards)
    _need(not blocked and len(rows)==1)
    r=rows[0]
    account={k:clients[0][k] for k in CLIENT_FIELDS}
    if fixture:account["id"]=clients[0]["id"]
    chosen={k:matches[0][k] for k in CARD_FIELDS}
    fiscal=metadata(chosen)
    chosen["id_externo"]=encode_metadata({k:fiscal[k] for k in
        ("impuesto","obligacion","jurisdiccion","periodo","terminacion","modo_fecha") if k in fiscal})
    raw_scope=dict(format=SCOPE_FORMAT,client=client,profile=profile,cuit=validate_cuit(cuit),card=card,period=period,
        route=list(ROUTE),clients=[account],profiles=[{k:profiles[0][k] for k in PROFILE_FIELDS}],cards=[chosen],
        reviewed_card_revision=card_revision(chosen),reviewed_agenda_revision=agenda_revision(dict(
            card=card,tax=ROUTE[0],jurisdiction=ROUTE[1],period=period,legal_due=r["due"].isoformat(),legal_source=r["source"])))
    import json
    decode_scope(json.dumps(raw_scope,ensure_ascii=False).encode(),today=today,fixture=fixture)
    return raw_scope


def _money(value):
    _need(type(value) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,13})\.[0-9]{2}",value))
    return Decimal(value)


def _rows(value,total):
    """Exact visible selected codes, not asserted tax treatment/completeness."""
    _need(type(value) is list and 0<len(value)<=100)
    result={}
    for row in value:
        _need(type(row) is dict and set(row)=={"tax","concept","subconcept","amount"})
        key=tuple(row[k] for k in ("tax","concept","subconcept"))
        _need(all(type(v) is str and re.fullmatch(r"[0-9]{3}",v) for v in key) and key in VISIBLE_CODES and key not in result)
        amount=_money(row["amount"]);_need(amount>0);result[key]=amount
    _need(sum(result.values(),Decimal("0.00"))==_money(total))
    return result


def _observation(directory,pins,spec,role,scope,fields,source,reserved):
    raw=pins.read(directory,spec,limit=MAX_MANIFEST,extension=".json")
    data=read_unique_json(raw)
    _need(type(data) is dict and set(data)=={"format","scope","role","source","evidence",*fields}
          and data["format"]==OBS_FORMAT and data["scope"]==scope and
          data["source"]==source and data["role"]==role)
    specimen(data["evidence"])
    _need(data["evidence"]["sha256"] not in reserved and data["evidence"]["name"].casefold() not in reserved)
    pins.read(directory,data["evidence"])
    return data


def review_preselection(directory,request_raw,*,today=None,fixture=False):
    """Read explicitly named originals, retain no amounts, never operate."""
    stage="request"
    try:
        live_day=today is None
        today=datetime.now(TZ).date() if live_day else today
        _need(type(today) is date and type(request_raw) is bytes and 0<len(request_raw)<=MAX_MANIFEST)
        req=read_unique_json(request_raw)
        _need(type(req) is dict and set(req)=={"format","scope_sha256","files"} and req["format"]==FORMAT and
              type(req["scope_sha256"]) is str and re.fullmatch(r"[a-f0-9]{64}",req["scope_sha256"]) and
              type(req["files"]) is dict and set(req["files"])==set(ROLES))
        declared=[ref for ref in req["files"].values() if ref is not None]
        for ref in declared:specimen(ref)
        reserved={*(ref["sha256"] for ref in declared),*(ref["name"].casefold() for ref in declared)}
        _need(len(reserved)==2*len(declared) and req["scope_sha256"] not in reserved)
        stage="scope"
        scope_raw=read_private(directory,SCOPE_NAME,limit=MAX_MANIFEST)
        _need(_pin(scope_raw)==req["scope_sha256"] and _pin(scope_raw)!=_pin(request_raw))
        scope=decode_scope(scope_raw,today=today,fixture=fixture)
        pins=_Pins({_pin(request_raw),_pin(scope_raw)})
        status=dict.fromkeys(ROLES,"missing")
        def finish(stage,**extra):
            _need(read_private(directory,SCOPE_NAME,limit=MAX_MANIFEST)==scope_raw)
            pins.recheck()
            _need(not live_day or datetime.now(TZ).date()==today)
            return _held(stage,period=scope["period"],observed_on=scope["observed_on"],legal_due=scope["legal_due"],
                period_context="current_month" if scope["period"]==today.strftime("%Y-%m") else "historical_month_review_separately",
                due_context="past_legal_due_refresh_current_interest" if scope["legal_due"]<today.isoformat() else "legal_due_not_passed",
                scope_state="reviewed_local_projection_not_live_authority",documentary_status=dict(status),**extra)
        refs=req["files"]
        stage="ccma_review"
        if refs[stage] is None:return finish(stage,next_review="obtain_exact_current_month_ccma_query_and_visible_selection")
        ccma=_observation(directory,pins,refs[stage],stage,scope,
            {"query_from","query_to","coverage","rows","selected_total"},"CCMA",reserved)
        _need(ccma["query_from"]==ccma["query_to"]==scope["period"] and ccma["coverage"]=="exact_month_visible_selection_only")
        booked=_rows(ccma["rows"],ccma["selected_total"])
        status[stage]="visible_components_review_only"
        stage="seti_review"
        if refs[stage] is None:return finish(stage,next_review="obtain_separate_seti_month_voucher_query")
        seti=_observation(directory,pins,refs[stage],stage,scope,{"query_month","coverage","state","row_count"},
                          "SETI / Consulta de VEP",reserved)
        _need(seti["query_month"]==scope["period"] and seti["coverage"]=="exact_month_visible_query_only")
        state=seti["state"];count=seti["row_count"]
        _need((state=="no_rows_observed" and type(count) is int and count==0) or
              (state=="existing_observed" and type(count) is int and 0<count<=10000) or
              (state=="uncertain" and count is None))
        status[stage]=state
        if state!="no_rows_observed":
            return finish(stage,next_review="reconcile_existing_or_uncertain_voucher_no_repeat")
        stage="payment_review"
        if refs[stage] is None:return finish(stage,next_review="obtain_independent_payment_imputation_and_debit_review")
        payment=_observation(directory,pins,refs[stage],stage,scope,{"state","query_month"},"CCMA / movimientos e imputaciones",reserved)
        _need(payment["query_month"]==scope["period"] and payment["state"] in
              ("no_payment_movement_observed","bank_pending","imputed_observed","uncertain"))
        status[stage]=payment["state"]
        if payment["state"]!="no_payment_movement_observed":
            return finish(stage,next_review="reconcile_payment_or_debit_no_repeat")
        stage="selection_review"
        if refs[stage] is None:return finish(stage,next_review="obtain_reviewed_preselection_without_payment_entity_or_reference")
        selected=_observation(directory,pins,refs[stage],stage,scope,{"screen","rows","selected_total","entity_selected","vep_reference"},"CCMA / preseleccion",reserved)
        _need(selected["screen"]=="before_entity_selection" and selected["entity_selected"] is False and
              selected["vep_reference"] is None and _rows(selected["rows"],selected["selected_total"])==booked)
        status[stage]="exact_visible_selection_match_only"
        stage="final_recheck"
        return finish("preselection_documentary_match",selection_groups=len(booked),next_review=
            "reconfirm_live_ccma_inventory_seti_payment_and_separate_authorization_before_any_vep",
            component_coverage="visible_selected_rows_only_no_exemption_or_debt_inferred")
    except Exception:
        # No path, identities, amounts, raw evidence or positive result on error.
        return _held(stage)
