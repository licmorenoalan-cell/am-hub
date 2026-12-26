"""Private, offline IVA recurrence proposals from document-verified row facts.

An accepted *item* record or an explicit, effective standing criterion is
required. An F2051 total, supplier name, invoice kind, amount, or bare hash
alone is not a classification. No database/portal I/O, filing, calculation,
import, VEP or draft authorization. Normalized document/acceptance facts are
independently reviewed inputs; byte pins establish integrity, not authenticity.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import re

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_documentary_replay import MONEY_RAW, _decimal_csv, _raw, _raw_rows, _period
from am_hub_fiscal_iva_historical_replay import read_private, _filed_on
from am_hub_fiscal_iva_raw_classification import (
    ROLES, CANDIDATES, NO_CREDIT, inspect_inventory, _capture_date,
)
from am_hub_fiscal_onboarding import validate_cuit

FORMAT = "AMHUB-IVA-RECURRENCE-1"
PROFILE = "AMHUB-IVA-RECURRENCE-PROFILE-1"
FACTS = "AMHUB-IVA-DOCUMENT-FACTS-1"
APPLIED = "AMHUB-IVA-APPLIED-ITEMS-1"
RULE = "AMHUB-IVA-STANDING-CRITERION-1"
MAX_PACKET = 4 * 1024 * 1024
MAX_ROWS = 5000
MAX_HISTORY = 12
MAX_RULES = 5000
ZERO = Decimal("0.00")
ACTIVITY = re.compile(r"[0-9]{6}")
OPAQUE = re.compile(r"[A-Za-z0-9_-]{1,128}")
OPS = {
    "ventas_raw": {"sale_goods", "sale_services", "sale_rental", "sale_other"},
    "compras_raw": {"purchase_goods", "purchase_services", "purchase_fixed_assets",
                    "purchase_rental", "purchase_other", "non_business_expense"},
}
# Ordinary ARS invoices only. Credit notes require their own current linkage;
# foreign currency requires fresh exchange evidence. No generic kind fallback.
ORDINARY_KINDS = {1, 6, 11, 63}


class RecurrenceHold(ValueError):
    pass


def require(ok, code="packet_unverified"):
    if not ok:
        raise RecurrenceHold(code)


def digest(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def canonical_hash(obj):
    return sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def exact_keys(obj, keys, code="packet_schema"):
    require(type(obj) is dict and set(obj) == set(keys), code)


def closed_period(value):
    try:
        return _period(value)
    except Exception:
        raise RecurrenceHold("period_invalid") from None


def iso_day(value):
    require(type(value) is str, "day_invalid")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise RecurrenceHold("day_invalid") from None
    require(parsed.isoformat() == value, "day_invalid")
    return parsed


def money(value):
    require(type(value) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,15})\.[0-9]{2}",value), "amount_invalid")
    return Decimal(value)


def scope(obj):
    exact_keys(obj, ("client", "profile", "owner", "period"), "scope_schema")
    # The existing AM Hub projection uses the exact client label (may
    # contain spaces or accents) and an opaque profile identifier.
    client=obj["client"]
    require(type(client) is str and 0<len(client)<=128 and client==client.strip() and
            all(ord(ch)>=32 and ord(ch)!=127 for ch in client) and
            type(obj["profile"]) is str and OPAQUE.fullmatch(obj["profile"]), "scope_identity")
    owner = validate_cuit(obj["owner"])
    require(obj["owner"] == owner, "scope_owner")
    closed_period(obj["period"])
    return dict(obj)


def with_period(current, period):
    return dict(current, period=closed_period(period))


def specimen(spec):
    exact_keys(spec, ("name", "sha256"), "file_reference")
    require(type(spec["name"]) is str and digest(spec["sha256"]), "file_reference")


class PacketFiles:
    """Read pinned regular private files only. Bound aggregate volume."""
    def __init__(self, directory):
        self.directory = directory
        self.cache = {}
        self.size = 0
        self.typed_source_pins=set()
        self.typed_source_names={}

    def reserve_typed_source(self,refs):
        cached_pins={sha256(raw).hexdigest() for raw in self.cache.values()}
        cached_names={name.casefold() for name in self.cache}
        pins=set(self.typed_source_pins);names=dict(self.typed_source_names)
        for spec in refs:
            specimen(spec);name=spec["name"].casefold()
            require(spec["sha256"] not in pins|cached_pins and name not in names and name not in cached_names,"typed_source_evidence_reused")
            pins.add(spec["sha256"]);names[name]=spec["sha256"]
        self.typed_source_pins=pins;self.typed_source_names=names

    def read_typed_source(self,spec,*,limit=10_000_000):
        specimen(spec)
        require(self.typed_source_names.get(spec["name"].casefold())==spec["sha256"],"typed_source_not_reserved")
        return self._read_original(spec,limit=limit)

    def read(self,spec,*,limit=10_000_000):
        specimen(spec)
        require(spec["sha256"] not in self.typed_source_pins and spec["name"].casefold() not in self.typed_source_names,"typed_source_evidence_reused")
        return self._read_original(spec,limit=limit)

    def _read_original(self, spec, *, limit=10_000_000):
        specimen(spec)
        name = spec["name"]
        if name in self.cache:
            previous = self.cache[name]
            require(sha256(previous).hexdigest() == spec["sha256"] and len(previous) <= limit,
                    "file_reference_conflict")
            return previous
        raw = read_private(self.directory, name, limit=limit)
        require(sha256(raw).hexdigest() == spec["sha256"], "file_pin_mismatch")
        self.size += len(raw)
        require(self.size <= 160_000_000, "packet_volume")
        self.cache[name] = raw
        return raw

    def json(self, spec, *, limit=MAX_PACKET):
        return read_unique_json(self.read(spec, limit=limit))


def read_profile(reader, spec, expected_scope, observed):
    p = reader.json(spec)
    exact_keys(p, ("format", "scope", "observed_on", "verification", "regime",
                   "activities", "registration_evidence", "normative_evidence"), "profile_schema")
    require(p["format"] == PROFILE and scope(p["scope"]) == expected_scope and
            iso_day(p["observed_on"]) == observed and
            p["verification"] == "registration_and_current_criteria_verified" and
            p["regime"] == "IVA_RI", "profile_not_verified")
    activities = p["activities"]
    require(type(activities) is list and 0 < len(activities) <= 50 and
            all(type(a) is str and ACTIVITY.fullmatch(a) for a in activities) and
            len(set(activities)) == len(activities), "profile_activity")
    reader.read(p["registration_evidence"]); reader.read(p["normative_evidence"])
    pins = (spec["sha256"], p["registration_evidence"]["sha256"], p["normative_evidence"]["sha256"])
    require(len(set(pins)) == len(pins), "profile_evidence_reused")
    semantic = canonical_hash({"regime": p["regime"], "activities": sorted(activities),
                               "normative_evidence": pins[2]})
    return frozenset(activities), semantic


def tax_vector(row):
    """Exact native ARCA quantities, preserving absence separately from zero."""
    return {k: (str(_decimal_csv(row[k], 2).quantize(ZERO)) if row[k] != "" else None) for k in MONEY_RAW}


def pattern_tax(vector):
    # Zero/blank rate pairs are not positive tax components. The raw parser
    # independently checks the bucket sums and objective residual beforehand.
    return sorted(k for k, v in vector.items() if v is not None and money(v)>ZERO)


@dataclass(frozen=True)
class Native:
    classification: object
    identity: dict
    tax: dict


def raw_inventory(reader, source_specs, expected_scope, observed):
    exact_keys(source_specs, ROLES, "source_roles")
    # Explicit typed route only: no file sniffing, no conversion to legacy ZIP.
    if any(type(spec) is dict and "source_kind" in spec for spec in source_specs.values()):
        from am_hub_fiscal_iva_typed_sources import review_typed_ledger,MAX_REVIEW,XLSX,ZIP
        result={};pins={};evidence_pins=set();names=set()
        for role in ROLES:
            spec=source_specs[role]
            exact_keys(spec,("name","sha256","source_kind","review","query_evidence"),"typed_source_spec")
            source_kind=spec["source_kind"]
            bare={k:spec[k] for k in ("name","sha256")};specimen(bare)
            require(source_kind in (ZIP,XLSX) and bare["name"].lower().endswith(".xlsx" if source_kind==XLSX else ".zip"),"typed_source_extension")
            for file in (bare,spec["review"],spec["query_evidence"]):
                specimen(file);require(file["sha256"] not in evidence_pins and file["name"].casefold() not in names,"typed_source_role_reused")
                evidence_pins.add(file["sha256"]);names.add(file["name"].casefold())
            reader.reserve_typed_source((bare,spec["review"],spec["query_evidence"]))
            audited=review_typed_ledger(raw=reader.read_typed_source(bare),source_kind=source_kind,role=role,owner=expected_scope["owner"],period=expected_scope["period"],observed_on=observed,
                                        review_bytes=reader.read_typed_source(spec["review"],limit=MAX_REVIEW),query_evidence_bytes=reader.read_typed_source(spec["query_evidence"]),include_private_native=True)
            require(audited["disposition"] in ("typed_inventory_review_only","empty_export_and_observation_review_only"),"typed_source_unverified")
            native=audited["private_native"];require(not set(result).intersection(native),"typed_row_reused")
            result.update(native);pins[role]=bare["sha256"]
        require(len(result)<=MAX_ROWS,"source_row_count")
        return result,pins
    files = {}; pins = {}
    for role in ROLES:
        spec = source_specs[role]
        specimen(spec)
        require(spec["name"].lower().endswith(".zip"), "source_type")
        files[role] = reader.read(spec); pins[role] = spec["sha256"]
        _capture_date(files[role], expected_scope["period"], observed)
    rows = inspect_inventory(files=files, owner=expected_scope["owner"], period=expected_scope["period"], pins=pins)
    require(len(rows) <= MAX_ROWS, "source_row_count")
    result = {}
    # Match the exact same row order used by inspect_inventory.
    for role in ROLES:
        side = role.split("_")[0]
        cells = _raw_rows(files[role], side, expected_scope["owner"])
        invoices = _raw(files[role], side, expected_scope["owner"], expected_scope["period"])
        selected = [row for row in rows if row.role == role]
        require(len(cells) == len(invoices) == len(selected), "source_inventory")
        for cell, invoice, row in zip(cells, invoices, selected):
            day, kind, pv, num, _, party = invoice.key
            # The official source parser does not validate CAE shape. Require
            # it for this document-identity route, not for other IVA readers.
            auth = cell["Cód. Autorización"]
            identity = {"owner": expected_scope["owner"], "party": party, "date": day,
                        "kind": kind, "pv": pv, "number": num, "authorization": auth,
                        "currency": row.currency, "exchange": str(row.exchange.normalize())}
            result[row.row_pin] = Native(row, identity, tax_vector(cell))
    return result, pins


def _objective_exception(item):
    r = item.classification
    if r.owner_relation != "exact":
        return "unverified_identity", "source_identity_exception"
    if r.residual != ZERO or not r.rates_consistent:
        return "unreconciled_components", "source_arithmetic_exception"
    if r.currency != "ARS" or r.exchange != 1:
        return "missing_fx_evidence", "foreign_currency_requires_current_evidence"
    if r.kind == 3:
        return "missing_nc_linkage", "credit_note_requires_current_linkage"
    if r.kind not in ORDINARY_KINDS or not re.fullmatch(r"[0-9]{14}",item.identity["authorization"]) or int(item.identity["authorization"])==0:
        return "unverified_identity", "nonordinary_or_incomplete_identity"
    if r.native_total <= ZERO:
        return "uncertain_tax_treatment", "nonpositive_total"
    return None


@dataclass(frozen=True)
class Fact:
    row_pin: str
    evidence: str
    segment: int
    activity: str
    operation: str
    concept: str
    business: str
    treatment_context: str


def _check_document(reader, spec):
    """Permit original PDF/photo envelopes, never a summary or filename."""
    raw=reader.read(spec);name=spec["name"].lower()
    if name.endswith(".pdf") and raw.startswith(b"%PDF-"):
        from pypdf import PdfReader
        pdf=PdfReader(BytesIO(raw))
        require(not pdf.is_encrypted and 1<=len(pdf.pages)<=100,"document_envelope")
    elif name.endswith((".jpg",".jpeg",".png")):
        from PIL import Image
        with Image.open(BytesIO(raw)) as img:
            require(img.format==("PNG" if name.endswith(".png") else "JPEG") and
                    0<img.width*img.height<=30_000_000,"document_envelope")
            img.verify()
    else:
        raise RecurrenceHold("document_envelope")


def _read_fact(reader,e,spec,allowed_activities,item):
    pin=e["row_pin"];role=item.classification.role
    require(e["verification"] == "document_identity_tax_concept_and_link_verified" and
            e["jurisdiction"] == "NACIONAL", "fact_verification")
    # JSON object equality alone equates bool/int; pin exact typed content.
    require(canonical_hash(e["identity"]) == canonical_hash(item.identity) and
            canonical_hash(e["tax"]) == canonical_hash(item.tax), "document_source_conflict")
    require(type(e["activity"]) is str and e["activity"] in allowed_activities and
            type(e["operation"]) is str and e["operation"] in OPS[role] and
            digest(e["concept_sha256"]) and digest(e["treatment_context_sha256"]) and
            e["business_link"] in ("business", "non_business") and
            (e["business_link"] == "non_business") == (e["operation"] == "non_business_expense"),
            "fact_activity_or_operation")
    require(type(e["segment"]) is int and 1 <= e["segment"] <= 100, "document_segment")
    _check_document(reader,e["document"])
    docpin=e["document"]["sha256"]
    require(docpin not in {pin,spec["sha256"],e["concept_sha256"],e["treatment_context_sha256"]},
            "document_evidence_reused")
    return Fact(pin,docpin,e["segment"],e["activity"],e["operation"],e["concept_sha256"],
                e["business_link"],e["treatment_context_sha256"])


def read_facts(reader, spec, expected_scope, observed, allowed_activities, native, *, row_errors=None):
    payload=reader.json(spec)
    exact_keys(payload,("format","scope","observed_on","entries"),"facts_schema")
    require(payload["format"]==FACTS and scope(payload["scope"])==expected_scope and
            iso_day(payload["observed_on"])==observed,"facts_scope")
    entries=payload["entries"]
    require(type(entries) is list and len(entries)<=len(native),"facts_count")
    output={};segments=set();seen=set()
    for e in entries:
        exact_keys(e,("row_pin","document","segment","verification","identity","tax",
                      "activity","operation","concept_sha256","business_link",
                      "treatment_context_sha256","jurisdiction"),"fact_schema")
        pin=e["row_pin"]
        require(digest(pin) and pin in native and pin not in seen,"fact_row_identity")
        seen.add(pin)
        # A claimed segment cannot refer to two official rows, even when
        # one document review is incomplete. Scope ambiguities are global.
        if type(e["document"]) is dict and digest(e["document"].get("sha256")) and type(e["segment"]) is int:
            segment=(e["document"]["sha256"],e["segment"])
            require(segment not in segments,"duplicate_document_segment")
            segments.add(segment)
        # Isolated document verification errors in the *current* period
        # are per-row exceptions. Prior supplied facts must be sound.
        try:
            f=_read_fact(reader,e,spec,allowed_activities,native[pin])
        except Exception as error:
            if row_errors is None or (isinstance(error,RecurrenceHold) and
                     str(error) in {"packet_volume","file_reference_conflict"}):
                raise
            row_errors[pin]=str(error) if isinstance(error,RecurrenceHold) else "document_unverified"
            continue
        output[pin]=f
    return output

def pattern(item, fact):
    # Same actual owner/profile is enforced separately; jurisdiction is
    # explicitly national. Ignore invoice number/date and ordinary magnitude,
    # never ignore the document concept or tax-component structure.
    return {"role": item.classification.role, "party": item.identity["party"],
            "kind": item.classification.kind, "currency": item.classification.currency,
            "activity": fact.activity, "operation": fact.operation, "concept": fact.concept,
            "business": fact.business, "treatment_context": fact.treatment_context,
            "positive_tax_components": pattern_tax(item.tax), "jurisdiction": "NACIONAL"}


def _treatment(item, fact, treatment, reason):
    row = item.classification
    if _objective_exception(item):
        return False
    if type(treatment) is not str or type(reason) is not str:
        return False
    if treatment in ("sale_debit", "purchase_candidate_cf"):
        role,kinds,expected = CANDIDATES[treatment]
        return (row.role == role and row.kind in kinds and reason == expected and
                row.native_vat > ZERO and fact.business == "business")
    if treatment == "included_no_credit":
        # The document/policy must independently establish no computable
        # credit. A positive VAT may have a verified non-credit disposition.
        return row.role == "compras_raw" and fact.business == "business" and reason == NO_CREDIT[treatment]
    if treatment == "documented_excluded":
        return row.role == "compras_raw" and fact.business == "non_business" and reason == NO_CREDIT[treatment]
    return False


def _pdf_text(raw):
    from pypdf import PdfReader
    require(type(raw) is bytes and raw.startswith(b"%PDF-"), "prior_receipt_type")
    pdf = PdfReader(BytesIO(raw))
    require(not pdf.is_encrypted and 1 <= len(pdf.pages) <= 8, "prior_receipt_type")
    return "\n".join(page.extract_text(extraction_mode="layout") or "" for page in pdf.pages)


def _verify_prior_pair(reader, detail, receipt, reference, expected_scope, accepted_on):
    from am_hub_fiscal_iva_local_check import compare
    require(type(reference) is str and re.fullmatch(r"[0-9]{8,16}", reference), "prior_reference")
    raw_ddjj=reader.read(detail);raw_receipt=reader.read(receipt)
    require(detail["sha256"] != receipt["sha256"], "prior_receipt_reused")
    check = compare(_pdf_text(raw_ddjj),_pdf_text(raw_receipt),expected_cuit=expected_scope["owner"],
                    expected_period=expected_scope["period"],expected_transaction=reference,
                    expected_sequence="original")
    require(check.get("presentacion") == "Acreditada" and check.get("controles",{}).get("saldos_en_ddjj") is True,
            "prior_receipt_mismatch")
    filed = _filed_on(raw_receipt)
    require(expected_scope["period"] < filed.isoformat()[:7] and filed <= accepted_on, "prior_filing_date")


@dataclass(frozen=True)
class Choice:
    treatment: str
    reason: str
    lineage: dict
    min_total: Decimal | None = None
    max_total: Decimal | None = None

    def applies(self, total):
        return self.min_total is None or self.min_total <= total <= self.max_total


def prior_items(reader, spec, expected_scope, observed, today, profile_spec, profile_semantic,
                facts_spec, facts, native, raw_pins):
    p = reader.json(spec)
    exact_keys(p, ("format", "scope", "accepted_on", "status", "status_checked_on","status_evidence",
                   "reference", "detail", "receipt", "entries"), "prior_items_schema")
    accepted_on=iso_day(p["accepted_on"])
    require(p["format"] == APPLIED and scope(p["scope"]) == expected_scope and
            observed <= accepted_on <= today and p["status"] == "accepted_item_level_latest_verified" and
            iso_day(p["status_checked_on"])==today, "prior_items_scope")
    reader.read(p["status_evidence"])
    require(p["status_evidence"]["sha256"] not in {spec["sha256"],profile_spec["sha256"],facts_spec["sha256"],
            p["detail"]["sha256"],p["receipt"]["sha256"],*raw_pins.values()},"prior_status_evidence_reused")
    _verify_prior_pair(reader,p["detail"],p["receipt"],p["reference"],expected_scope,accepted_on)
    entries=p["entries"]
    require(type(entries) is list and len(entries)<=len(facts), "prior_items_count")
    output={}
    for e in entries:
        exact_keys(e, ("row_pin","document_sha256","segment","fact_revision","profile_revision",
                       "verification","treatment","reason","line_evidence"), "prior_item_schema")
        pin=e["row_pin"]
        require(digest(pin) and pin in facts and pin not in output, "prior_item_identity")
        f=facts[pin];item=native[pin]
        require(e["verification"] == "applied_row_treatment_verified" and
                e["document_sha256"] == f.evidence and type(e["segment"]) is int and e["segment"] == f.segment and
                e["fact_revision"] == canonical_hash({"fact": f.__dict__, "identity":item.identity, "tax":item.tax}) and
                e["profile_revision"] == profile_semantic and _treatment(item,f,e["treatment"],e["reason"]),
                "prior_item_treatment_unverified")
        # Item-level proof must itself be structured, not an aggregate PDF or
        # an arbitrary pointer to the filed receipt/F2051.
        line=reader.json(e["line_evidence"],limit=65536)
        exact_keys(line,("format","scope","reference","row_pin","identity","tax","document_sha256","segment",
                         "activity","operation","concept_sha256","business_link","treatment_context_sha256",
                         "treatment","reason","verification","readback"),"prior_line_schema")
        require(line["format"] == "AMHUB-IVA-APPLIED-LINE-1" and scope(line["scope"]) == expected_scope and
                line["reference"] == p["reference"] and line["row_pin"] == pin and
                canonical_hash(line["identity"]) == canonical_hash(item.identity) and
                canonical_hash(line["tax"]) == canonical_hash(item.tax) and
                line["document_sha256"] == f.evidence and type(line["segment"]) is int and
                line["segment"] == f.segment and line["activity"] == f.activity and
                line["operation"] == f.operation and line["concept_sha256"] == f.concept and
                line["business_link"] == f.business and line["treatment_context_sha256"] == f.treatment_context and
                line["treatment"] == e["treatment"] and line["reason"] == e["reason"] and
                line["verification"] == "item_treatment_readback_verified", "prior_line_unverified")
        line_sha=e["line_evidence"]["sha256"]
        # The originating item-level export/capture is a distinct retained
        # file; the structured record binds the accepted row review to it.
        reader.read(line["readback"])
        readback_sha=line["readback"]["sha256"]
        require(readback_sha not in {line_sha,spec["sha256"],facts_spec["sha256"],profile_spec["sha256"],
                                     f.evidence,p["detail"]["sha256"],p["receipt"]["sha256"],pin,
                                     *raw_pins.values()},"prior_readback_reused")
        require(line_sha not in {spec["sha256"],facts_spec["sha256"],profile_spec["sha256"],f.evidence,
                                p["detail"]["sha256"],p["receipt"]["sha256"],pin}, "prior_line_reused")
        output[pin]=Choice(e["treatment"],e["reason"],
            {"basis":"prior_item","period":expected_scope["period"],"row_pin":pin,"document_sha256":f.evidence,
             "profile_sha256":profile_spec["sha256"],"facts_sha256":facts_spec["sha256"],
             "applied_sha256":spec["sha256"],"line_evidence_sha256":line_sha,
             "raw_sha256":raw_pins[item.classification.role],"readback_sha256":readback_sha,
             "ddjj_sha256":p["detail"]["sha256"],"receipt_sha256":p["receipt"]["sha256"],
             "version_status_sha256":p["status_evidence"]["sha256"]})
    return output


def read_rule(reader,spec,current_scope,today):
    p=reader.json(spec,limit=65536)
    exact_keys(p,("format","subject","profile_revision","approved_on","valid_from","valid_through",
                  "verification","pattern","treatment","reason","amount_mode","min_total","max_total",
                  "approval_evidence"),"rule_schema")
    require(p["format"]==RULE and p["subject"]=={k:current_scope[k] for k in ("owner","client","profile")} and
            digest(p["profile_revision"]) and iso_day(p["approved_on"])<=today and
            p["verification"]=="explicit_standing_criterion_verified","rule_scope")
    start,end=closed_period(p["valid_from"]),closed_period(p["valid_through"])
    require(start<=end, "rule_validity")
    pat=p["pattern"]
    exact_keys(pat,("role","party","kind","currency","activity","operation","concept","business",
                    "treatment_context","positive_tax_components","jurisdiction"),"rule_pattern")
    require(pat["role"] in ROLES and type(pat["kind"]) is int and pat["kind"] in ORDINARY_KINDS and
            pat["currency"]=="ARS" and pat["jurisdiction"]=="NACIONAL" and
            type(pat["activity"]) is str and ACTIVITY.fullmatch(pat["activity"]) and
            type(pat["party"]) is str and validate_cuit(pat["party"])==pat["party"] and
            pat["party"]!=current_scope["owner"] and pat["operation"] in OPS[pat["role"]] and
            digest(pat["concept"]) and digest(pat["treatment_context"]) and
            pat["business"] in ("business","non_business"),"rule_pattern")
    components=pat["positive_tax_components"]
    require(type(components) is list and components==sorted(set(components)) and
            all(type(v) is str and v in MONEY_RAW for v in components),"rule_tax_pattern")
    require(type(p["treatment"]) is str and p["treatment"] in {"sale_debit","purchase_candidate_cf",*NO_CREDIT} and
            type(p["reason"]) is str,"rule_treatment")
    minimum=maximum=None
    if p["amount_mode"]=="explicit_total_range":
        minimum,maximum=money(p["min_total"]),money(p["max_total"])
        require(ZERO<=minimum<=maximum,"rule_amount_range")
    else:
        require(p["amount_mode"]=="explicit_variable_same_structure" and p["min_total"] is None and
                p["max_total"] is None,"rule_amount_mode")
    reader.read(p["approval_evidence"])
    require(p["approval_evidence"]["sha256"]!=spec["sha256"],"rule_evidence_reused")
    choice=Choice(p["treatment"],p["reason"],{"basis":"standing_criterion","rule_sha256":spec["sha256"],
                 "approval_sha256":p["approval_evidence"]["sha256"],"valid_from":start,"valid_through":end},
                 minimum,maximum)
    return (canonical_hash(pat),p["profile_revision"],start,end,choice)


def _hold_entry(row, reason):
    return {"row_pin":row.row_pin,"role":row.role,"treatment":"hold","reason":reason,
            "source_native_vat":f"{row.native_vat:.2f}","candidate_ars":"0.00",
            "evidence_sha256":None,"exchange_evidence_sha256":None,"linkage_evidence_sha256":None}


def _candidate(item, fact, current, choice, choices):
    row=item.classification
    lineage={"current":{"period":current["period"],"row_pin":row.row_pin,
                        "document_sha256":fact.evidence,"segment":fact.segment,
                        "facts_sha256":current["facts_sha256"],"profile_sha256":current["profile_sha256"],
                        "raw_sha256":current["source_pins"][row.role]},
             "basis":sorted((c.lineage for c in choices),key=canonical_hash),
             "pattern_sha256":canonical_hash(pattern(item,fact))}
    amount=row.native_vat if choice.treatment in ("sale_debit","purchase_candidate_cf") else ZERO
    return {"classification":{"row_pin":row.row_pin,"role":row.role,"treatment":choice.treatment,
             "reason":choice.reason,"source_native_vat":f"{row.native_vat:.2f}","candidate_ars":f"{amount:.2f}",
             "evidence_sha256":canonical_hash(lineage),"exchange_evidence_sha256":None,
             "linkage_evidence_sha256":None},"operation":fact.operation,"lineage":lineage}


def _flags():
    return {"mode":"IVA_RECURRENCE_PROPOSALS_ONLY","calculation":"HOLD","presentacion_allowed":False,
            "import_allowed":False,"vep_allowed":False,"draft_allowed":False,"payment_allowed":False,
            "authority_verified":False,"eligibility_verified":False,"external_actions":0}


def propose_recurrence(directory, packet_bytes, *, today=None, _prepared_reader=None):
    """Return private line proposals + exceptions; never modify source files.

    Only proposals are shaped like ReviewedEntry. Their lineage references
    exact supplied evidence; downstream operator must preserve that lineage.
    No automated filing permission and no current external verification claim.
    """
    out=_flags()
    try:
        today=datetime.now(TZ).date() if today is None else today
        require(type(today) is date and type(packet_bytes) is bytes and 0<len(packet_bytes)<=MAX_PACKET,
                "packet_input")
        p=read_unique_json(packet_bytes)
        exact_keys(p,("format","role","scope","observed_on","profile","sources","facts","history","rules"))
        s=scope(p["scope"]);observed=iso_day(p["observed_on"])
        require(p["format"]==FORMAT and p["role"]=="admin_general" and observed==today and
                s["period"]<today.isoformat()[:7],"packet_scope")
        require(type(p["history"]) is list and len(p["history"])<=MAX_HISTORY and
                type(p["rules"]) is list and len(p["rules"])<=MAX_RULES,"packet_count")
        reader=_prepared_reader if _prepared_reader is not None else PacketFiles(directory)
        acts,profile_revision=read_profile(reader,p["profile"],s,observed)
        current,pins=raw_inventory(reader,p["sources"],s,observed)
        row_errors={}
        facts=read_facts(reader,p["facts"],s,observed,acts,current,row_errors=row_errors)
        require(len({p["profile"]["sha256"],p["facts"]["sha256"],*pins.values()})==4,
                "current_evidence_reused")
        historical=defaultdict(list); incomplete=set(); changed=set(); unresolved=set(); dates=set()
        used_sources=set(pins.values())
        used_segments={(f.evidence,f.segment) for f in facts.values()}
        prior_serials=set()
        def serial(item):
            i=item.identity;r=item.classification
            return (r.role,r.kind,i["pv"],i["number"],i["party"] if r.role=="compras_raw" else "")
        for h in p["history"]:
            exact_keys(h,("period","observed_on","profile","sources","facts","applied_items"),"history_schema")
            prior=with_period(s,h["period"]);day=iso_day(h["observed_on"])
            require(prior["period"]<s["period"] and prior["period"] not in dates and
                    prior["period"]<day.isoformat()[:7] and day<=today,"history_period")
            dates.add(prior["period"])
            old_acts,old_revision=read_profile(reader,h["profile"],prior,day)
            old,old_pins=raw_inventory(reader,h["sources"],prior,day)
            require(not used_sources.intersection(old_pins.values()),"history_source_reused")
            used_sources.update(old_pins.values())
            old_facts=read_facts(reader,h["facts"],prior,day,old_acts,old)
            accepted=prior_items(reader,h["applied_items"],prior,day,today,h["profile"],old_revision,
                                 h["facts"],old_facts,old,old_pins)
            segments={(f.evidence,f.segment) for f in old_facts.values()}
            require(not used_segments.intersection(segments),"cross_period_document_reused")
            used_segments.update(segments)
            serials={serial(item) for item in old.values()}
            require(not prior_serials.intersection(serials),"prior_invoice_identity_reused")
            prior_serials.update(serials)
            for pin,item in old.items():
                coarse=(item.classification.role,item.identity["party"],item.classification.kind)
                f=old_facts.get(pin)
                if f is None:
                    if old_revision==profile_revision: incomplete.add(coarse)
                    continue
                key=canonical_hash(pattern(item,f))
                if old_revision!=profile_revision:
                    changed.add(key);continue
                if pin not in accepted:
                    unresolved.add(key);continue
                historical[key].append(accepted[pin])
        rules=defaultdict(list);rule_ranges=defaultdict(list);rule_seen=set()
        for spec in p["rules"]:
            specimen(spec)
            require(spec["sha256"] not in rule_seen,"duplicate_rule")
            rule_seen.add(spec["sha256"])
            key,revision,start,end,choice=read_rule(reader,spec,s,today)
            if revision==profile_revision and start<=s["period"]<=end:
                rule_ranges[key].append(choice)
                rules[key].append(choice)
            elif revision!=profile_revision: changed.add(key)
        proposals=[];exceptions=[];counts=Counter();causes=Counter()
        context={"period":s["period"],"facts_sha256":p["facts"]["sha256"],
                 "profile_sha256":p["profile"]["sha256"],"source_pins":pins}
        def hold(row, reason, cause):
            exceptions.append({"classification":_hold_entry(row,reason),"exception":cause})
            causes[cause]+=1
        for pin,item in current.items():
            row=item.classification
            if serial(item) in prior_serials:
                hold(row,"unverified_identity","invoice_identity_already_in_prior_period");continue
            objective=_objective_exception(item)
            if objective:
                hold(row,*objective);continue
            f=facts.get(pin)
            if pin in row_errors:
                hold(row,"pending_business_review",row_errors[pin]);continue
            if f is None:
                hold(row,"pending_business_review","document_facts_missing_or_unverified");continue
            key=canonical_hash(pattern(item,f))
            applicable_rules=[c for c in rules[key] if c.applies(row.native_total)]
            if rule_ranges[key] and not applicable_rules:
                hold(row,"uncertain_tax_treatment","standing_criterion_amount_outside_scope");continue
            if rule_ranges[key] and len(applicable_rules)!=len(rule_ranges[key]):
                # An explicit overlapping rule with amount limit may indicate
                # different treatment at threshold: never silently fall back.
                hold(row,"uncertain_tax_treatment","overlapping_criterion_amount_scope");continue
            prior=historical[key]
            options=prior+applicable_rules
            if not options:
                hold(row,"pending_business_review","prior_profile_or_rules_changed" if key in changed else
                     "no_verified_recurring_pattern");continue
            coarse=(row.role,item.identity["party"],row.kind)
            if not applicable_rules and key in changed:
                hold(row,"uncertain_tax_treatment","prior_profile_or_rules_changed");continue
            if not applicable_rules and (key in unresolved or coarse in incomplete):
                hold(row,"uncertain_tax_treatment","incomplete_matching_item_history");continue
            treatments={(c.treatment,c.reason) for c in options}
            if len(treatments)!=1:
                hold(row,"uncertain_tax_treatment","conflicting_item_or_standing_treatments");continue
            choice=options[0]
            if not _treatment(item,f,choice.treatment,choice.reason):
                hold(row,"uncertain_tax_treatment","current_treatment_incompatible");continue
            proposals.append(_candidate(item,f,context,choice,options));counts[choice.treatment]+=1
        return dict(out,disposition="recurrence_proposals_with_exceptions" if exceptions else "recurrence_proposals_complete",
                    inventory_rows=len(current),proposed_rows=len(proposals),exception_rows=len(exceptions),
                    classification_counts=dict(counts),exception_counts=dict(causes),
                    proposals=proposals,exceptions=exceptions,
                    classifications=[p["classification"] for p in proposals]+[e["classification"] for e in exceptions],
                    evidence_status="pinned_operator_verified_document_and_item_assertions_not_external_authority")
    except RecurrenceHold as e:
        return dict(out,disposition="held_packet",reason=str(e))
    except Exception:
        return dict(out,disposition="held_packet",reason="packet_unverified")


def fill_prefiling_classifications(case_directory, source_directory, packet_bytes, prefiling_bytes,
                                  *, today=None, drive_manifest_bytes=None, drive_policy_dir=None, drive_source_dir=None, _prepared_reader=None):
    """Fill only missing entries in the *same* reviewed prefiling packet.

    Returns a replacement for its classifications list, not a write. Existing
    explicit current decisions remain authoritative inputs. A contradictory
    explicit decision and otherwise applicable recurrence is surfaced, never
    overwritten. Run the existing prefiling checker on the complete draft.
    """
    from am_hub_fiscal_iva_prefiling_readiness import (
        _read_manifest, SCOPE_NAME, decode_prefiling_scope, review_prefiling_packet,
    )
    out=_flags()
    try:
        today=datetime.now(TZ).date() if today is None else today
        require(type(today) is date and (drive_source_dir is None or drive_manifest_bytes is not None),
                "packet_input")
        drive_args={}
        if drive_manifest_bytes is not None:
            require(type(drive_manifest_bytes) is bytes and 0<len(drive_manifest_bytes)<=MAX_PACKET,
                    "drive_manifest_input")
            drive_args["drive_manifest_bytes"]=drive_manifest_bytes
            if drive_source_dir is not None:drive_args["drive_source_dir"]=drive_source_dir
        if drive_policy_dir is not None:drive_args["drive_policy_dir"]=drive_policy_dir
        packet=read_unique_json(packet_bytes)
        if any(type(spec) is dict and "source_kind" in spec for spec in packet["sources"].values()):
            return dict(out,disposition="HOLD",reason="typed_prefiling_manifest_not_yet_supported")
        recurring=propose_recurrence(source_directory,packet_bytes,today=today,_prepared_reader=_prepared_reader)
        require(recurring["disposition"] in {"recurrence_proposals_complete",
                                            "recurrence_proposals_with_exceptions"},"recurrence_unverified")
        p=read_unique_json(packet_bytes);s=scope(p["scope"])
        manifest,_=_read_manifest(prefiling_bytes,today)
        selected_raw=read_private(case_directory,SCOPE_NAME,limit=65536)
        require(sha256(selected_raw).hexdigest()==manifest["scope_sha256"],"prefiling_scope_pin")
        selected=decode_prefiling_scope(selected_raw)
        selected_fields=read_unique_json(selected_raw)
        require((selected.owner,selected.period,selected_fields["client"],selected_fields["profile"])==
                (s["owner"],s["period"],s["client"],s["profile"]) and
                manifest["period"]==s["period"] and
                manifest["profile_review_sha256"]==p["profile"]["sha256"],"prefiling_scope_conflict")
        require(all((manifest["files"][role]["name"],manifest["files"][role]["sha256"])==
                    (p["sources"][role]["name"],p["sources"][role]["sha256"]) for role in ROLES),
                "prefiling_source_conflict")
        before=review_prefiling_packet(case_directory,source_directory,prefiling_bytes,today=today,**drive_args)
        require(before["disposition"] in {"pending_explicit_classifications","classification_complete_unverified",
                                         "review_exceptions"},"prefiling_packet_unverified")
        if drive_args:
            require(before.get("purchase_source_gate") in {"official_only_explicit","documentary_compared_only",
                     "HOLD_purchase_source_exceptions"} and "purchase_source_review" in before,
                    "purchase_source_gate_unverified")
        generated={e["row_pin"]:e for e in recurring["classifications"]}
        existing={e["row_pin"]:e for e in manifest["classifications"]}
        require(len(generated)==recurring["inventory_rows"] and len(existing)==len(manifest["classifications"]) and
                set(existing)<=set(generated),"prefiling_row_identity")
        conflicts=[]
        for pin,e in existing.items():
            new=generated[pin]
            if (e["treatment"]!="hold" and new["treatment"]!="hold" and
                (e["treatment"],e["reason"])!=(new["treatment"],new["reason"])):
                conflicts.append({"row_pin":pin,"exception":"explicit_current_treatment_conflicts_with_recurring_pattern"})
        if conflicts:
            return dict(out,disposition="explicit_current_conflicts",conflicts=conflicts,
                        conflict_count=len(conflicts))
        combined=[existing.get(e["row_pin"],e) for e in recurring["classifications"]]
        draft=dict(manifest,classifications=combined)
        checked=review_prefiling_packet(case_directory,source_directory,
                json.dumps(draft,ensure_ascii=False,separators=(",",":")).encode(),today=today,**drive_args)
        require(checked["disposition"] in {"review_exceptions","classification_complete_unverified"} and
                checked.get("missing_classifications")==0,"filled_prefiling_review_failed")
        disposition="prefiling_classification_patch_only"
        gate={}
        if drive_args:
            require((before["purchase_source_gate"],before["purchase_source_review"])==
                    (checked.get("purchase_source_gate"),checked.get("purchase_source_review")),
                    "purchase_source_gate_changed")
            gate["purchase_source_gate"]=checked["purchase_source_gate"]
            if gate["purchase_source_gate"]=="HOLD_purchase_source_exceptions":
                disposition="prefiling_classification_patch_purchase_source_hold"
        lineage=[e for e in recurring["proposals"] if e["classification"]["row_pin"] not in existing]
        return dict(out,disposition=disposition,classifications=combined,**gate,
                    existing_retained=len(existing),new_proposals=len(lineage),
                    new_holds=sum(e["treatment"]=="hold" and e["row_pin"] not in existing for e in combined),
                    proposal_lineage=lineage,exceptions=[e for e in recurring["exceptions"]
                                             if e["classification"]["row_pin"] not in existing],
                    structural_prefiling_review=checked)
    except RecurrenceHold as e:
        return dict(out,disposition="held_prefiling_patch",reason=str(e))
    except Exception:
        return dict(out,disposition="held_prefiling_patch",reason="prefiling_packet_unverified")
