"""Narrow ordinary CM Art.2 effective-coefficient decision review, no calculation/writes.

Caller supplies independently reviewed exact evidence references, not authority.
No source access, no active-coefficient storage, no private values in output.
"""
from datetime import date
from decimal import Decimal
import re

from am_hub_fiscal_onboarding import validate_cuit

CODES = {str(i) for i in range(901, 925)}
PIN = re.compile(r"[0-9a-f]{64}")
REF = re.compile(r"[1-9][0-9]{5,19}")
PERIOD = re.compile(r"20[0-9]{2}-(0[1-9]|1[0-2])")
FOUR = re.compile(r"(?:0\.[0-9]{4}|1\.0000)")
CENTS = re.compile(r"-?(?:0|[1-9][0-9]{0,14})\.[0-9]{2}")
SCOPE_FIELDS = {"owner","target_period","regime","jurisdictions","activities","topology","scope_pin","reviewed_on"}
TABLE_FIELDS = {"owner","exercise","effective_year","scope_pin","role","coefficients","evidence_pin","determined_on","acceptance"}
FIRST_FIELDS = {"owner","period","scope_pin","availability","event_on","evidence_pin","acceptance","coefficient_role","basis_pin"}
ACCEPT_FIELDS = {"state","reference","sequence","latest_sequence","evidence_pin"}
ADJUST_FIELDS = {"owner","period","scope_pin","reviewed_on","evidence_pin","rows","acceptance","quarter","prior_basis_pin","new_basis_pin"}


class Hold(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise Hold(reason)


def exact(value, fields, reason):
    need(type(value) is dict and set(value)==fields,reason)


def pinned(value):
    return type(value) is str and PIN.fullmatch(value) is not None


def day(value):
    need(type(value) is str and re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}",value),"date_shape")
    try:
        d=date.fromisoformat(value)
    except ValueError:
        raise Hold("date_shape") from None
    need(d.isoformat()==value,"date_shape")
    return d


def _accepted(value):
    exact(value,ACCEPT_FIELDS,"acceptance_shape")
    need(value["state"]=="accepted_latest" and type(value["reference"]) is str
         and REF.fullmatch(value["reference"]) and type(value["sequence"]) is int
         and type(value["latest_sequence"]) is int and 0<=value["sequence"]<=999
         and value["sequence"]==value["latest_sequence"] and pinned(value["evidence_pin"]),
         "accepted_latest_sequence_unverified")
    return value["evidence_pin"]


def _scope(scope, as_of):
    exact(scope,SCOPE_FIELDS,"scope_shape")
    need(type(as_of) is date and day(scope["reviewed_on"])==as_of,"review_cutoff")
    need(type(scope["target_period"]) is str and PERIOD.fullmatch(scope["target_period"]),"target_period")
    year,month=map(int,scope["target_period"].split("-"))
    need(scope["target_period"]<as_of.isoformat()[:7],"target_period_not_closed")
    need(scope["regime"]=="ART2_ORDINARY" and scope["topology"]=="unchanged_verified","art14_new_or_changed_jurisdiction_hold")
    owner=scope["owner"]
    need(type(owner) is str and validate_cuit(owner)==owner,"owner_unverified")
    jurisdictions=scope["jurisdictions"]; activities=scope["activities"]
    need(type(jurisdictions) is list and 2<=len(jurisdictions)<=24
         and all(type(j) is str and j in CODES for j in jurisdictions)
         and len(jurisdictions)==len(set(jurisdictions)),"jurisdiction_scope")
    need(type(activities) is list and 1<=len(activities)<=100
         and all(type(a) is str and re.fullmatch(r"[0-9]{6}",a) for a in activities)
         and len(activities)==len(set(activities)),"activity_scope")
    need(pinned(scope["scope_pin"]),"scope_evidence")
    return year,month


def _same_scope(obj,scope):
    need(obj["owner"]==scope["owner"] and obj["scope_pin"]==scope["scope_pin"],"scope_mismatch")


def _table(obj,scope,*,year,role,as_of,prior):
    exact(obj,TABLE_FIELDS,"table_shape")
    _same_scope(obj,scope)
    need(obj["role"]==role and obj["exercise"]==str(year-1) and obj["effective_year"]==str(year),"table_basis_or_effective_year")
    need(pinned(obj["evidence_pin"]),"table_evidence")
    determined=day(obj["determined_on"])
    need(date(year-1,1,1)<=determined<=as_of,"determination_date")
    rows=obj["coefficients"]
    need(type(rows) is list and len(rows)==len(scope["jurisdictions"]),"coefficient_roster")
    found={}
    for row in rows:
        exact(row,{"jurisdiction","coefficient"},"coefficient_row")
        j=row["jurisdiction"]; v=row["coefficient"]
        need(type(j) is str and j in scope["jurisdictions"] and j not in found
             and type(v) is str and FOUR.fullmatch(v),"coefficient_row")
        found[j]=Decimal(v)
    need(set(found)==set(scope["jurisdictions"]) and sum(found.values(),Decimal("0.0000"))==Decimal("1.0000"),"coefficient_sum_or_roster")
    # Prior is from the accepted latest CM05; a newly determined basis
    # may precede annual CM05 filing. No fictitious acceptance is inferred.
    pins=[obj["evidence_pin"]]
    if prior or obj["acceptance"] is not None:
        pins.append(_accepted(obj["acceptance"]))
    return determined,pins


def _first(first,scope,year,month,as_of):
    exact(first,FIRST_FIELDS,"first_advance_shape")
    _same_scope(first,scope)
    need(first["period"]==f"{year}-01","first_advance_year")
    need(first["availability"] in ("available","unavailable") and pinned(first["evidence_pin"]),"first_advance_availability_unverified")
    event=day(first["event_on"])
    need(date(year,2,1)<=event<=as_of,"first_advance_date")
    pins=[first["evidence_pin"]]
    historical=first["acceptance"] is not None
    if historical:
        pins.append(_accepted(first["acceptance"]))
    else:
        # Current January prefiling review is explicitly conditional:
        # no accepted filing event exists yet, cannot certify future use.
        need(month==1 and event==as_of,"first_advance_acceptance_unverified")
    return event,historical,pins


def _adjustments(obj,scope,year,month,as_of,first,prior,new):
    exact(obj,ADJUST_FIELDS,"april_adjustment_shape")
    _same_scope(obj,scope)
    need(obj["period"]==f"{year}-04" and pinned(obj["evidence_pin"]),"april_adjustment_scope")
    need(obj["prior_basis_pin"]==prior["evidence_pin"] and obj["new_basis_pin"]==new["evidence_pin"],
         "april_adjustment_basis_mismatch")
    reviewed=day(obj["reviewed_on"])
    need(date(year,5,1)<=reviewed<=as_of,"april_adjustment_review_date")
    pins=[obj["evidence_pin"]]
    if obj["acceptance"] is not None:
        pins.append(_accepted(obj["acceptance"]))
    else:
        need(month==4 and reviewed==as_of,"april_adjustment_acceptance_unverified")
    quarter=obj["quarter"]
    need(type(quarter) is list and len(quarter)==3,"first_quarter_proof")
    for i,item in enumerate(quarter,1):
        exact(item,{"owner","period","scope_pin","coefficient_role","basis_pin","acceptance"},"first_quarter_proof")
        _same_scope(item,scope)
        need(item["period"]==f"{year}-{i:02d}" and item["coefficient_role"]=="prior_accepted_cm05" and item["basis_pin"]==prior["evidence_pin"],"first_quarter_proof")
        pin=_accepted(item["acceptance"])
        if i==1:
            need(item["acceptance"]==first["acceptance"],"first_quarter_january_mismatch")
        else:
            pins.append(pin)
    rows=obj["rows"]
    wanted={(j,a) for j in scope["jurisdictions"] for a in scope["activities"]}
    need(type(rows) is list and len(rows)==len(wanted),"april_adjustment_coverage")
    seen=set(); row_pins=set()
    for row in rows:
        exact(row,{"jurisdiction","activity","signed_adjustment","evidence_pin"},"april_adjustment_row")
        key=(row["jurisdiction"],row["activity"]);value=row["signed_adjustment"]
        need(key in wanted and key not in seen and type(value) is str and CENTS.fullmatch(value)
             and value!="-0.00" and pinned(row["evidence_pin"]),"april_adjustment_row")
        seen.add(key); row_pins.add(row["evidence_pin"])
        # One reviewed schedule may evidence several rows. Do not compute
        # or pretend a pin proves the reviewed figures.
    need(seen==wanted,"april_adjustment_coverage")
    return len(rows),pins+sorted(row_pins)


def review_effective_coefficient(scope,prior,new,first,*,as_of,april_adjustments=None):
    """One documentary decision table; no selection applied to the taxpayer."""
    base=dict(mode="CM_ART2_EFFECTIVE_COEFFICIENT_REVIEW_ONLY",disposition="HOLD",
              calculation="HOLD",effective_coefficient_verified=False,source_authenticity_verified=False,
              authority_verified=False,legal_application_verified=False,storage_allowed=False,
              calculation_allowed=False,presentacion_allowed=False,import_allowed=False,
              vep_allowed=False,draft_allowed=False,payment_allowed=False,external_actions=0)
    try:
        year,month=_scope(scope,as_of)
        _,pins=_table(prior,scope,year=year-1,role="prior_accepted_cm05",as_of=as_of,prior=True)
        event,historical,first_pins=_first(first,scope,year,month,as_of)
        pins+=first_pins
        new_on=None
        if new is not None:
            new_on,new_pins=_table(new,scope,year=year,role="new_determined_basis",as_of=as_of,prior=False)
            pins+=new_pins
        if first["availability"]=="available":
            need(new_on is not None and new_on<=event,"new_basis_not_available_at_first_advance")
            need(first["coefficient_role"]=="new_determined_basis" and first["basis_pin"]==new["evidence_pin"],
                 "first_advance_applied_basis_mismatch")
            need(april_adjustments is None,"unexpected_april_catchup")
            candidate="new_determined_basis"; adjustment="not_required_by_rg10_2019_fallback"
        else:
            need(new_on is None or new_on>event,"availability_contradiction")
            need(first["coefficient_role"]=="prior_accepted_cm05" and first["basis_pin"]==prior["evidence_pin"],
                 "first_advance_applied_basis_mismatch")
            if month<=3:
                need(april_adjustments is None,"april_adjustment_not_first_quarter")
                candidate="prior_accepted_cm05"; adjustment="required_in_april"
            else:
                need(new_on is not None,"new_basis_missing_from_fourth_advance")
                need(april_adjustments is not None,"april_adjustment_evidence_missing")
                count,adjust_pins=_adjustments(april_adjustments,scope,year,month,as_of,first,prior,new)
                pins+=adjust_pins
                need(new_on<=day(april_adjustments["reviewed_on"]),"new_basis_after_adjustment_review")
                candidate="new_determined_basis"; adjustment="signed_april_adjustments_reviewed"
        need(len(set([scope["scope_pin"],*pins]))==1+len(pins),"evidence_role_reuse")
        acceptances=[prior["acceptance"],first["acceptance"]]
        if new is not None:acceptances.append(new["acceptance"])
        if april_adjustments is not None:
            acceptances.extend([april_adjustments["acceptance"],*[x["acceptance"] for x in april_adjustments["quarter"][1:]]])
        refs=[a["reference"] for a in acceptances if a is not None]
        need(len(refs)==len(set(refs)),"accepted_reference_reuse")
        return dict(base, disposition="documentary_candidate_only" if historical else "conditional_january_review_only",
                    candidate_role=candidate, first_advance_accepted_evidence=historical,
                    april_adjustment=adjustment, april_adjustment_rows=count if adjustment=="signed_april_adjustments_reviewed" else None,
                    april_adjustment_destination="activities_by_jurisdiction_adjustment_field",
                    first_quarter_rectification_allowed=False, april_current_base_must_exclude_adjustments=True,
                    accepted_sequence_claims_independently_verified=False)
    except Hold as exc:
        return dict(base,reason=str(exc))
    except Exception:
        return dict(base,reason="scope_or_evidence_unverified")
