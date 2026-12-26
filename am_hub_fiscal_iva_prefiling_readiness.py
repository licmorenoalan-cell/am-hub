"""Private offline readiness of one closed, operator-reviewed unfiled IVA case.

No reference of a presentation is accepted, no source upload, no portal/DB,
no authentication claim or financial operation. Scope/refs are operator
assertions whose integrity is checked, not verified external authority.
"""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import re
import json

from am_hub_fiscal_card_schedule import TZ, preview_existing_scope, plan
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_raw_classification import (
    ROLES, ReviewedEntry, ReviewManifest, inspect_inventory, review_manifest, exact_decimal,
)
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_operator_scope import card_revision
from am_hub_fiscal_scope_export import unique_in_scope, CLIENT_FIELDS, PROFILE_FIELDS, CARD_FIELDS
from am_hub_tax_calendar import metadata, encode_metadata
from am_hub_fiscal_supervised_agenda import agenda_revision

FORMAT = "AMHUB-IVA-PREFILING-READINESS-1"
SCOPE_NAME = "alcance-preliquidacion.json"
MAX_MANIFEST = 4 * 1024 * 1024
MAX_ENTRIES = 5000
ZERO = Decimal("0.00")


def require(condition):
    if not condition:
        raise ValueError("Expediente de preliquidación no verificable.")


def digest(value):
    return type(value) is str and bool(re.fullmatch(r"[0-9a-f]{64}", value))


def iso_day(value):
    require(type(value) is str)
    parsed = date.fromisoformat(value)
    require(parsed.isoformat() == value)
    return parsed


def money(value):
    require(type(value) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,15})\.[0-9]{2}", value))
    parsed = Decimal(value)
    require(exact_decimal(parsed))
    return parsed


@dataclass(frozen=True)
class PrefilingScope:
    owner: str
    period: str


def decode_prefiling_scope(raw, *, fixture=False):
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    obj = read_unique_json(raw)
    require(type(obj) is dict and set(obj) == {
        "client","profile","cuit","card","period","route","clients","profiles","cards",
        "reviewed_agenda_revision","reviewed_card_revision"})
    require(obj["route"] == ["IVA","NACIONAL"] and digest(obj["reviewed_agenda_revision"])
            and digest(obj["reviewed_card_revision"])
            and type(obj["period"]) is str and bool(re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", obj["period"])))
    for role in ("clients","profiles","cards"):
        require(type(obj[role]) is list and all(type(row) is dict for row in obj[role]))
    require(len(obj["clients"]) == len(obj["profiles"]) == len(obj["cards"]) == 1)
    # Same reduced projection as the existing one-card exporter, not arbitrary
    # nested data that can contradict an asserted unfiled scope.
    client_fields=set(CLIENT_FIELDS)|({"id"} if fixture else set())
    require(set(obj["clients"][0]) == client_fields and set(obj["profiles"][0]) == set(PROFILE_FIELDS)
            and set(obj["cards"][0]) == set(CARD_FIELDS))
    selected_meta=metadata(obj["cards"][0])
    needed={"impuesto","obligacion","jurisdiccion","periodo"}
    require(needed <= set(selected_meta) <= needed|{"terminacion","modo_fecha"}
            and obj["cards"][0]["id_externo"] == encode_metadata(selected_meta))
    # Canonical comparison also rejects duplicate JSON keys/unknown raw
    # projections rather than dropping them silently.
    require(obj["clients"][0].get("cliente") == obj["client"]
            and obj["profiles"][0].get("cliente") == obj["client"]
            and obj["profiles"][0].get("id") == obj["profile"]
            and validate_cuit(obj["profiles"][0].get("cuit")) == validate_cuit(obj["cuit"]))
    selected = unique_in_scope(obj["cards"], obj["client"], obj["period"], obj["card"])
    require(sum(row.get("id") == obj["card"] for row in obj["cards"]) == 1
            and selected.get("estado") == "Pendiente"
            and card_revision(selected) == obj["reviewed_card_revision"])
    # Pending is required only as the known open administrative pilot state;
    # it does not attest non-presentation. Separate portal evidence ref below.
    if fixture:
        rows,blocked = plan(obj["client"],obj["profile"],[obj["card"]],obj["clients"],
                            obj["profiles"],obj["cards"],_fixture=True)
    else:
        rows,blocked = preview_existing_scope(obj["profile"],obj["client"],obj["cuit"],[obj["card"]],
                                               obj["clients"],obj["profiles"],obj["cards"])
    require(not blocked and len(rows) == 1)
    row = rows[0]
    require((row["key"].tax,row["key"].jurisdiction,row["key"].period) == ("IVA","NACIONAL",obj["period"])
            and iso_day(selected["fecha_limite"]) == row["due"]
            and agenda_revision(dict(card=obj["card"],tax="IVA",jurisdiction="NACIONAL",period=obj["period"],
                                     legal_due=row["due"].isoformat(),legal_source=row["source"]))
                == obj["reviewed_agenda_revision"])
    return PrefilingScope(validate_cuit(obj["cuit"]),obj["period"])


def _read_manifest(raw, today):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_MANIFEST and type(today) is date)
    m = read_unique_json(raw)
    require(type(m) is dict and set(m) == {
        "format","role","scope_sha256","period","observed_on","reviewed_on",
        "unfiled_review","profile_review_sha256","files","classifications"}
        and m["format"] == FORMAT and m["role"] == "admin_general"
        and digest(m["scope_sha256"]) and digest(m["profile_review_sha256"]))
    require(iso_day(m["observed_on"]) == iso_day(m["reviewed_on"]) == today
            and type(m["period"]) is str and re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])",m["period"])
            and m["period"] < today.strftime("%Y-%m"))
    uf = m["unfiled_review"]
    require(type(uf) is dict and set(uf) == {"status","observed_on","sha256"}
            and uf["status"] == "unfiled_observed" and iso_day(uf["observed_on"]) == today
            and digest(uf["sha256"]))
    require(type(m["files"]) is dict and set(m["files"]) == set(ROLES))
    fingerprints = [m["scope_sha256"],m["profile_review_sha256"],uf["sha256"]]
    names=[]
    for spec in m["files"].values():
        require(type(spec) is dict and set(spec) == {"name","sha256","review_sha256"}
                and type(spec["name"]) is str and spec["name"].lower().endswith(".zip")
                and digest(spec["sha256"]) and digest(spec["review_sha256"]))
        names.append(spec["name"].casefold())
        fingerprints.extend((spec["sha256"],spec["review_sha256"]))
    require(len(set(names)) == len(names) and len(set(fingerprints)) == len(fingerprints))
    require(type(m["classifications"]) is list and len(m["classifications"]) <= MAX_ENTRIES)
    entries=[]
    for e in m["classifications"]:
        require(type(e) is dict and set(e) == {"row_pin","role","treatment","reason","source_native_vat",
                                              "candidate_ars","evidence_sha256","exchange_evidence_sha256",
                                              "linkage_evidence_sha256"} and digest(e["row_pin"])
                and e["role"] in ROLES and type(e["treatment"]) is str and type(e["reason"]) is str)
        for k in ("evidence_sha256","exchange_evidence_sha256","linkage_evidence_sha256"):
            require(e[k] is None or digest(e[k]) and e[k] not in fingerprints)
        entries.append(ReviewedEntry(**dict(e,source_native_vat=money(e["source_native_vat"]),candidate_ars=money(e["candidate_ars"]))))
    return m,tuple(entries)


def review_prefiling_packet(private_dir, source_dir, manifest_bytes, *, today=None, drive_manifest_bytes=None, drive_policy_dir=None, drive_source_dir=None):
    if today is None: today=datetime.now(TZ).date()
    result=dict(mode="IVA_PREFILING_READINESS_ONLY",disposition="source_or_scope_unverified",
                calculation="HOLD",presentacion_allowed=False,import_allowed=False,vep_allowed=False,
                draft_allowed=False,payment_allowed=False,external_actions=0,
                authority_verified=False,eligibility_verified=False,
                prior_applied_history="HOLD_requires_separate_reviewed_evidence",purchase_source_gate="HOLD_policy_not_checked")
    try:
        require(drive_source_dir is None or drive_manifest_bytes is not None)
        m,entries=_read_manifest(manifest_bytes,today)
        scope_bytes=read_private(private_dir,SCOPE_NAME,limit=65536)
        require(sha256(scope_bytes).hexdigest() == m["scope_sha256"])
        scope=decode_prefiling_scope(scope_bytes)
        require(scope.period == m["period"])
        files={}
        pins={}
        reviews={}
        for role,spec in m["files"].items():
            raw=read_private(source_dir,spec["name"])
            require(sha256(raw).hexdigest() == spec["sha256"])
            files[role]=raw;pins[role]=spec["sha256"];reviews[role]=spec["review_sha256"]
        rows=inspect_inventory(files=files,owner=scope.owner,period=scope.period,pins=pins)
        require(len(rows) <= MAX_ENTRIES)
        # Capture day must match in initial/incomplete inventory review too.
        from am_hub_fiscal_iva_raw_classification import _capture_date
        for raw in files.values(): _capture_date(raw,scope.period,today)
        by_pin={row.row_pin:row for row in rows}
        require(len({e.row_pin for e in entries}) == len(entries)
                and all(e.row_pin in by_pin and e.role == by_pin[e.row_pin].role
                        and e.source_native_vat == by_pin[e.row_pin].native_vat for e in entries))
        if drive_manifest_bytes is not None or drive_policy_dir is not None:
            from am_hub_fiscal_drive_purchases import (review_packet as review_drive,FORMAT as DRIVE_FORMAT,
                                                        POLICY_NAME,MAX_MANIFEST as MAX_DRIVE_MANIFEST)
            scope_info=read_unique_json(scope_bytes)
            if drive_manifest_bytes is None:
                # Known official-only clients should not need a monthly Drive
                # file or extra capture. This is just the exact dated policy
                # against the already validated one-card scope.
                policy_raw=read_private(drive_policy_dir,POLICY_NAME,limit=MAX_DRIVE_MANIFEST)
                drive_manifest_bytes=json.dumps(dict(format=DRIVE_FORMAT,
                    client=scope_info["client"],profile=scope_info["profile"],cuit=scope.owner,period=scope.period,
                    policy_sha256=sha256(policy_raw).hexdigest(),arca=None,drive=None),
                    ensure_ascii=False,separators=(",",":")).encode()
            source_review=review_drive(private_dir,drive_source_dir if drive_source_dir is not None else source_dir,
                                      drive_manifest_bytes,today=today,
                                      expected_scope=(scope_info["client"],scope_info["profile"],scope.owner,scope.period),
                                      expected_arca_sha256=pins["compras_raw"],policy_dir=drive_policy_dir)
            result["purchase_source_review"]=source_review
            if source_review.get("disposition")=="drive_not_required_explicit":
                result["purchase_source_gate"]="official_only_explicit"
            elif source_review.get("disposition")=="documentary_comparison_only":
                result["purchase_source_gate"]="documentary_compared_only"
            else:
                result["purchase_source_gate"]="HOLD_purchase_source_exceptions"
        counts={}
        for role in ROLES:
            group=[r for r in rows if r.role==role]
            counts[role]={"records":len(group),
                          "source_identity_exceptions":sum(r.owner_relation!="exact" for r in group),
                          "component_exceptions":sum(r.residual!=ZERO for r in group),
                          "rate_arithmetic_exceptions":sum(not r.rates_consistent for r in group),
                          "foreign_currency":sum(r.currency!="ARS" for r in group),
                          "credit_notes":sum(r.kind==3 for r in group)}
        result.update(disposition="pending_explicit_classifications",scope="pinned_private_projection_only",
                      unfiled_status="operator_evidence_reference_only_not_verified",
                      inventory=counts,missing_classifications=len(rows)-len(entries),
                      supplied_classifications=len(entries),
                      classification_review_state="not_evaluated_until_complete",
                      supplied_missing_reason_evidence=sum(e.treatment!="hold" and e.evidence_sha256 is None for e in entries))
        if len(entries) != len(rows):
            # Do not report a partial candidate, implicitly fill decisions or
            # imply supplied entries have passed semantic review.
            return result
        manifest=ReviewManifest(scope.owner,scope.period,tuple(pins.items()),tuple(reviews.items()),
                                m["profile_review_sha256"],today,today,entries)
        review=review_manifest(files=files,manifest=manifest,as_of=today)
        result.update(disposition=review["disposition"],classification_review=review,
                      classification_review_state="structural_review_only")
        return result
    except Exception:
        # No filenames/case contents/parser exception in output.
        return dict(result)
