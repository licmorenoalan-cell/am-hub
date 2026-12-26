"""Original ordinary ARS A purchase documents -> current business facts.

No credit fiscal, inclusion or exclusion is inferred here. An explicit
durable operation/business-link criterion supplies only the facts required
by the separate historical/standing-treatment recurrence decision. The
shared native item parser verifies buyer polarity and amounts against raw.
"""
from collections import Counter
from datetime import date,datetime
from decimal import Decimal
import re

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_recurrence import (
    PacketFiles, scope, closed_period, iso_day, exact_keys, digest, require, RecurrenceHold,
    canonical_hash, read_profile, raw_inventory, _objective_exception, _flags, FACTS, MAX_PACKET, OPS,
)
from am_hub_fiscal_iva_sale_facts import template,_decimal_string,_document_records,_raw_agreement,_criterion,RATES,MAX_DOCS,ZERO
from am_hub_fiscal_onboarding import validate_cuit

FORMAT="AMHUB-IVA-PURCHASE-FACTS-BUILD-1"
DOCUMENTS="AMHUB-IVA-PURCHASE-DOCUMENT-SNAPSHOT-1"
POLICY="AMHUB-IVA-PURCHASE-FACTS-POLICY-1"
APPROVAL="AMHUB-IVA-PURCHASE-FACTS-APPROVAL-1"


def read_policy(reader,spec,s,observed,revision,activities):
    doc=reader.json(spec)
    exact_keys(doc,("format","subject","profile_revision","approved_on","valid_from","valid_through",
                   "verification","approval_evidence","criteria"),"purchase_policy_schema")
    require(doc["format"]==POLICY and doc["subject"]=={k:s[k] for k in ("owner","client","profile")} and
            doc["profile_revision"]==revision and iso_day(doc["approved_on"])<=observed and
            doc["verification"]=="explicit_purchase_operation_and_business_scope_reviewed","purchase_policy_scope")
    require(closed_period(doc["valid_from"])<=s["period"]<=closed_period(doc["valid_through"]),"purchase_policy_period")
    approval=reader.json(doc["approval_evidence"],limit=65536)
    exact_keys(approval,("format","subject","profile_revision","approved_on","valid_from","valid_through",
                         "criteria_sha256","verification","source_evidence"),"purchase_approval_schema")
    require(approval["format"]==APPROVAL and approval["verification"]=="explicit_standing_scope_reviewed" and
            all(approval[k]==doc[k] for k in ("subject","profile_revision","approved_on","valid_from","valid_through")) and
            approval["criteria_sha256"]==canonical_hash(doc["criteria"]),"purchase_approval_scope_conflict")
    reader.read(approval["source_evidence"])
    require(len({doc["approval_evidence"]["sha256"],approval["source_evidence"]["sha256"],spec["sha256"]})==3,
            "purchase_approval_evidence_reused")
    criteria=doc["criteria"]
    require(type(criteria) is list and 0<len(criteria)<=500,"purchase_criteria_count")
    output=[];seen=set()
    for c in criteria:
        exact_keys(c,("activity","operation","business_link","concept_templates","supplier_mode","suppliers",
                      "allowed_rates","amount_mode","min_total","max_total","treatment_context_sha256"),
                   "purchase_criterion_schema")
        require(type(c["activity"]) is str and c["activity"] in activities and c["operation"] in OPS["compras_raw"] and
                c["business_link"] in ("business","non_business") and
                (c["business_link"]=="non_business")== (c["operation"]=="non_business_expense") and
                digest(c["treatment_context_sha256"]),"purchase_activity_business_operation")
        templates=c["concept_templates"]
        require(type(templates) is list and 0<len(templates)<=100,"purchase_concept_templates")
        mapping={}
        for value in templates:
            orig,expanded=template(value,s["period"])
            require(expanded not in mapping,"purchase_duplicate_template");mapping[expanded]=orig
        suppliers=c["suppliers"]
        require(c["supplier_mode"] in ("all_verified_supplier_cuit","listed_supplier_cuit") and
                type(suppliers) is list and len(suppliers)<=MAX_DOCS,"purchase_supplier_scope")
        if c["supplier_mode"]=="all_verified_supplier_cuit":require(not suppliers,"purchase_supplier_scope")
        else:
            require(suppliers and all(type(x) is str and validate_cuit(x)==x and x!=s["owner"] for x in suppliers)
                    and len(set(suppliers))==len(suppliers),"purchase_supplier_scope")
        rates=c["allowed_rates"]
        require(type(rates) is list and 0<len(rates)<=len(RATES) and len(set(rates))==len(rates) and
                all(type(x) is str and x in {_decimal_string(r) for r in RATES.values()} for x in rates),"purchase_rate_scope")
        minimum=maximum=None
        if c["amount_mode"]=="explicit_total_range":
            for val in (c["min_total"],c["max_total"]):
                require(type(val) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,15})\.[0-9]{2}",val),
                        "purchase_amount_scope")
            minimum,maximum=Decimal(c["min_total"]),Decimal(c["max_total"])
            require(ZERO<=minimum<=maximum,"purchase_amount_scope")
        else:
            require(c["amount_mode"]=="explicit_variable_same_structure" and c["min_total"] is None and
                    c["max_total"] is None,"purchase_amount_scope")
        rev=canonical_hash(c);require(rev not in seen,"purchase_duplicate_criterion");seen.add(rev)
        output.append((c,mapping,set(rates),set(suppliers),minimum,maximum,rev))
    return doc,output,approval["source_evidence"]["sha256"]


def build_purchase_facts(directory,packet_bytes,*,today=None,include_private_facts=False):
    out=dict(_flags(),mode="IVA_PURCHASE_DOCUMENT_FACTS_ONLY")
    try:
        today=datetime.now(TZ).date() if today is None else today
        require(type(today) is date and type(packet_bytes) is bytes and 0<len(packet_bytes)<=MAX_PACKET and
                type(include_private_facts) is bool,"purchase_packet_input")
        p=read_unique_json(packet_bytes)
        exact_keys(p,("format","role","scope","observed_on","profile","sources","document_snapshot","policy"))
        s=scope(p["scope"]);observed=iso_day(p["observed_on"])
        require(p["format"]==FORMAT and p["role"]=="admin_general" and observed==today and
                s["period"]<today.isoformat()[:7],"purchase_packet_scope")
        reader=PacketFiles(directory);acts,revision=read_profile(reader,p["profile"],s,observed)
        policy,criteria,approval_source=read_policy(reader,p["policy"],s,observed,revision,acts)
        inventory,pins=raw_inventory(reader,p["sources"],s,observed)
        require(len({p["profile"]["sha256"],p["policy"]["sha256"],p["document_snapshot"]["sha256"],*pins.values()})==5,
                "purchase_source_reused")
        records,failed,doc_errors,duplicates,coverage=_document_records(reader,p["document_snapshot"],s,observed,
                                                                         role="compras_raw")
        facts=[];lineage=[];exceptions=[];counts=Counter()
        def hold(row,reason):
            exceptions.append({"row_pin":row.row_pin,"exception":reason});counts[reason]+=1
        for item in inventory.values():
            row=item.classification
            if row.role!="compras_raw":continue
            objective=_objective_exception(item)
            if objective:
                hold(row,objective[1]);continue
            if row.kind!=1 or row.native_vat<=ZERO:
                hold(row,"nonordinary_purchase_requires_document_review");continue
            serial=(row.kind,item.identity["pv"],item.identity["number"])
            key=(item.identity["party"],*serial);docs=records.pop(key,[])
            # Failed native text may not establish the supplier role;
            # do not arbitrate even a coarse serial coincidence.
            if serial in failed:
                hold(row,"incomplete_or_conflicting_document_copy");continue
            if not docs:
                hold(row,"original_native_purchase_document_missing_or_unverified");continue
            if len({d.semantics() for d in docs})!=1:
                hold(row,"conflicting_native_purchase_copies");continue
            duplicates+=len(docs)-1
            doc=sorted(docs,key=lambda d:(d.document["sha256"],d.segment))[0]
            try:_raw_agreement(doc,item,s["owner"])
            except RecurrenceHold as e:
                hold(row,str(e));continue
            choice,reason=_criterion(criteria,doc,party=item.identity["party"])
            if choice is None:
                # Generic matcher uses sale_ prefix; distinguish purchase
                # operation review from an automatic tax determination.
                hold(row,reason.replace("sale_","purchase_",1));continue
            c,concepts,critrev=choice
            f={"row_pin":row.row_pin,"document":dict(doc.document),"segment":doc.segment,
               "verification":"document_identity_tax_concept_and_link_verified","identity":item.identity,
               "tax":item.tax,"activity":c["activity"],"operation":c["operation"],
               "concept_sha256":canonical_hash({"operation":c["operation"],"concept_templates":concepts}),
               "business_link":c["business_link"],"treatment_context_sha256":c["treatment_context_sha256"],
               "jurisdiction":"NACIONAL"}
            facts.append(f)
            lineage.append({"row_pin":row.row_pin,"operation":c["operation"],"document_sha256":doc.document["sha256"],
                "segment":doc.segment,"native_document_fields_sha256":canonical_hash(f),
                "line_arithmetic_sha256":canonical_hash([x.canonical() for x in doc.lines]),
                "raw_sha256":pins["compras_raw"],"profile_sha256":p["profile"]["sha256"],
                "document_snapshot_sha256":p["document_snapshot"]["sha256"],"policy_sha256":p["policy"]["sha256"],
                "criterion_sha256":critrev,"approval_sha256":policy["approval_evidence"]["sha256"],
                "approval_source_sha256":approval_source,"qr_corroboration":doc.qr_checked,
                "treatment":"not_decided_requires_independent_recurrence"})
        for docs in records.values():
            for doc in docs:
                doc_errors.append({"document_sha256":doc.document["sha256"],"segment":doc.segment,
                                   "exception":"native_purchase_not_in_official_inventory"})
        out.update(disposition="purchase_facts_with_exceptions" if exceptions or doc_errors or coverage!="complete"
                   else "purchase_facts_complete",
                   source_coverage_asserted=coverage,coverage_verified=False,
                   official_purchases=sum(i.classification.role=="compras_raw" for i in inventory.values()),
                   verified_document_facts=len(facts),exception_rows=len(exceptions),
                   exception_counts=dict(counts),exceptions=exceptions,document_exceptions=doc_errors,
                   identical_document_copies_ignored=duplicates,fact_lineage=lineage,
                   classification_decisions=0,purchase_credit_eligibility="HOLD_requires_independent_verified_treatment")
        if include_private_facts:
            out["facts_document"]={"format":FACTS,"scope":s,"observed_on":observed.isoformat(),"entries":facts}
        return out
    except RecurrenceHold as e:return dict(out,disposition="held_purchase_facts_packet",reason=str(e))
    except Exception:return dict(out,disposition="held_purchase_facts_packet",reason="purchase_packet_unverified")


def combine_facts(sales_facts,purchase_facts):
    """Combine private builder outputs for the exact same current packet."""
    for f in (sales_facts,purchase_facts):
        exact_keys(f,("format","scope","observed_on","entries"),"combined_facts_schema")
        require(f["format"]==FACTS and type(f["entries"]) is list,"combined_facts_schema")
    require(scope(sales_facts["scope"])==scope(purchase_facts["scope"]) and
            iso_day(sales_facts["observed_on"])==iso_day(purchase_facts["observed_on"]),"combined_facts_scope")
    entries=list(sales_facts["entries"])+list(purchase_facts["entries"])
    require(len(entries)<=MAX_DOCS,"combined_facts_count")
    pins=set();segments=set()
    for e in entries:
        require(type(e) is dict and digest(e.get("row_pin")) and e["row_pin"] not in pins and
                type(e.get("document")) is dict and digest(e["document"].get("sha256")) and
                type(e.get("segment")) is int and 1<=e["segment"]<=100,"combined_facts_identity")
        segment=e["document"]["sha256"],e["segment"]
        require(segment not in segments,"combined_facts_duplicate_document")
        pins.add(e["row_pin"]);segments.add(segment)
    return dict(sales_facts,entries=entries)


def build_combined_facts(directory,sale_packet_bytes,purchase_packet_bytes,*,today=None):
    """One private automatic facts artifact from the same pinned raw exports.

    The sales-derived standing rules are returned; purchase rules are not
    derived here. Caller explicitly selects this private-output route.
    """
    from am_hub_fiscal_iva_sale_facts import build_sale_facts
    out=dict(_flags(),mode="IVA_COMBINED_PRIVATE_DOCUMENT_FACTS_ONLY")
    try:
        today=datetime.now(TZ).date() if today is None else today
        require(type(today) is date and all(type(b) is bytes and 0<len(b)<=MAX_PACKET
                                           for b in (sale_packet_bytes,purchase_packet_bytes)),
                "combined_packet_input")
        a,b=read_unique_json(sale_packet_bytes),read_unique_json(purchase_packet_bytes)
        require(all(canonical_hash(a[k])==canonical_hash(b[k]) for k in
                     ("scope","observed_on","profile","sources")),"combined_packet_scope_or_sources")
        sales=build_sale_facts(directory,sale_packet_bytes,today=today,include_private_facts=True)
        purchases=build_purchase_facts(directory,purchase_packet_bytes,today=today,include_private_facts=True)
        require("facts_document" in sales and "facts_document" in purchases,"combined_packet_unverified")
        facts=combine_facts(sales["facts_document"],purchases["facts_document"])
        return dict(out,disposition="combined_private_facts_only",
                    facts_document=facts,derived_standing_rules=sales["derived_standing_rules"],
                    sale_proposals=sales["proposals"],sale_exception_rows=sales["exception_rows"],
                    purchase_document_facts=purchases["verified_document_facts"],
                    purchase_exception_rows=purchases["exception_rows"],purchase_fact_lineage=purchases["fact_lineage"],
                    sale_exceptions=sales["exceptions"],purchase_exceptions=purchases["exceptions"],
                    sale_document_exceptions=sales["document_exceptions"],
                    purchase_document_exceptions=purchases["document_exceptions"],
                    sale_source_coverage_asserted=sales["source_coverage_asserted"],
                    purchase_source_coverage_asserted=purchases["source_coverage_asserted"],
                    identical_document_copies_ignored=(sales["identical_document_copies_ignored"]+
                                                       purchases["identical_document_copies_ignored"]),
                    purchase_classification_decisions=0,coverage_verified=False)
    except RecurrenceHold as e:return dict(out,disposition="held_combined_facts",reason=str(e))
    except Exception:return dict(out,disposition="held_combined_facts",reason="combined_packet_unverified")
