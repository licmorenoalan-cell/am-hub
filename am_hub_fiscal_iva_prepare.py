"""Read-only one-case IVA preparation from already captured evidence.

In-memory facts/derived sale criteria, same exact recurrence and source gate,
no fiscal import, calculation, filing, payment, or external operation.
"""
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_purchase_facts import build_combined_facts
from am_hub_fiscal_iva_recurrence import (
    FORMAT, MAX_PACKET, MAX_RULES, PacketFiles, RecurrenceHold, _flags,
    exact_keys, require, specimen, fill_prefiling_classifications,
)

REQUEST = "AMHUB-IVA-PREPARE-1"
ARTIFACT = "AMHUB-IVA-PREPARED-LINEAGE-1"


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _names(obj):
    if isinstance(obj, dict):
        if set(obj)=={"name","sha256"}:
            yield obj["name"]
        else:
            for v in obj.values():
                yield from _names(v)
    elif isinstance(obj,list):
        for v in obj:
            yield from _names(v)


class _PreparedReader(PacketFiles):
    """Generated records only; never shadow any original evidence filename."""
    def __init__(self,directory,inputs):
        super().__init__(directory)
        self.forbidden=set(_names(inputs))
        self.generated={}
    def add(self,obj):
        raw=encode(obj);pin=sha256(raw).hexdigest()
        name="am-hub-generated-"+pin+".json"
        require(name not in self.forbidden and not (Path(self.directory)/name).exists()
                and not (Path(self.directory)/name).is_symlink(),"generated_name_collision")
        # Register only generated JSON; all original reads still go to the
        # existing private regular-file validator. Nothing is written.
        if name not in self.generated:
            require(0<len(raw)<=MAX_PACKET,"generated_record_size")
            self.size+=len(raw)
            require(self.size<=160_000_000,"packet_volume")
            self.generated[name]=raw
        return {"name":name,"sha256":pin}
    def read(self,spec,*,limit=10_000_000):
        specimen(spec)
        if spec["name"] not in self.generated:
            return super().read(spec,limit=limit)
        raw=self.generated[spec["name"]]
        require(len(raw)<=limit and sha256(raw).hexdigest()==spec["sha256"],"generated_record_pin")
        return raw


def prepare_iva(case_directory, source_directory, request_bytes, prefiling_bytes, *,
                today=None, drive_policy_dir=None, drive_manifest_bytes=None, drive_source_dir=None,
                include_private_lineage=False):
    """Return opaque exception summary, and optionally a full private artifact."""
    out=dict(_flags(),mode="IVA_UNIFIED_PREPARATION_ONLY")
    try:
        today=datetime.now(TZ).date() if today is None else today
        require(type(today) is date and type(request_bytes) is bytes and 0<len(request_bytes)<=MAX_PACKET
                and type(include_private_lineage) is bool,"prepare_input")
        require(drive_policy_dir is not None and (drive_source_dir is None or drive_manifest_bytes is not None),
                "purchase_source_policy_required")
        q=read_unique_json(request_bytes)
        exact_keys(q,("format","sale_packet","purchase_packet","history","rules"),"prepare_schema")
        require(q["format"]==REQUEST and type(q["history"]) is list and type(q["rules"]) is list,
                "prepare_schema")
        input_reader=PacketFiles(source_directory)
        sales_raw=input_reader.read(q["sale_packet"],limit=MAX_PACKET)
        purchases_raw=input_reader.read(q["purchase_packet"],limit=MAX_PACKET)
        sales=read_unique_json(sales_raw);purchases=read_unique_json(purchases_raw)
        combined=build_combined_facts(source_directory,sales_raw,purchases_raw,today=today)
        if combined["disposition"]!="combined_private_facts_only":
            return dict(out,disposition="held_preparation",stage="document_facts",reason=combined["reason"])
        reader=_PreparedReader(source_directory,[q,sales,purchases,read_unique_json(prefiling_bytes),
                                                     combined["facts_document"],combined["derived_standing_rules"]])
        facts=reader.add(combined["facts_document"])
        generated=[reader.add(rule) for rule in combined["derived_standing_rules"]]
        # Existing same-byte rule is already available. Do not create duplicate
        # rule entries, but never dedup contradictory rules by pattern.
        seen=set()
        for ref in q["rules"]:
            specimen(ref)
            require(ref["sha256"] not in seen,"duplicate_rule")
            reader.read(ref,limit=65536)
            seen.add(ref["sha256"])
        rules=q["rules"]+[r for r in generated if r["sha256"] not in seen]
        require(len(rules)<=MAX_RULES,"packet_count")
        packet=dict(format=FORMAT,role="admin_general",**{k:sales[k] for k in
                    ("scope","observed_on","profile","sources")},facts=facts,history=q["history"],rules=rules)
        patch=fill_prefiling_classifications(case_directory,source_directory,encode(packet),prefiling_bytes,
                today=today,drive_policy_dir=drive_policy_dir,drive_manifest_bytes=drive_manifest_bytes,
                drive_source_dir=drive_source_dir,_prepared_reader=reader)
        if patch["disposition"]=="explicit_current_conflicts":
            return dict(out,disposition="held_preparation",stage="classification",reason="explicit_current_conflicts",
                        exception_rows=patch["conflict_count"])
        if "classifications" not in patch:
            return dict(out,disposition="held_preparation",stage="prefiling",reason=patch.get("reason","prefiling_unverified"))
        native_reasons={e["row_pin"]:e["exception"] for e in
                        combined["sale_exceptions"]+combined["purchase_exceptions"]}
        counts=Counter(native_reasons.get(e["classification"]["row_pin"],e["exception"])
                       if e["exception"]=="document_facts_missing_or_unverified" else e["exception"]
                       for e in patch["exceptions"])
        retained_hold=sum(e["treatment"]=="hold" for e in patch["classifications"])-patch["new_holds"]
        if retained_hold:counts["explicit_current_hold"]+=retained_hold
        doc_counts=Counter(e["exception"] for e in combined["sale_document_exceptions"]+
                           combined["purchase_document_exceptions"])
        for role in ("sale","purchase"):
            if combined[role+"_source_coverage_asserted"]!="complete":
                doc_counts[role+"_document_snapshot_partial"]+=1
        gate=patch["purchase_source_gate"]
        checked=patch["structural_prefiling_review"]
        total_hold=patch["new_holds"]+retained_hold
        summary=dict(out,disposition="prepared_with_exceptions" if (total_hold or doc_counts or
                     gate=="HOLD_purchase_source_exceptions" or checked["disposition"]=="review_exceptions")
                     else "prepared_classifications_only",
                     inventory_rows=len(patch["classifications"]),new_proposals=patch["new_proposals"],
                     existing_retained=patch["existing_retained"],exception_rows=total_hold,
                     exception_counts=dict(counts),document_exception_counts=dict(doc_counts),
                     purchase_source_gate=gate,prefiling_structural_disposition=checked["disposition"],
                     source_gate_disposition=checked["purchase_source_review"]["disposition"],
                     source_gate_exception_counts=dict(Counter(e["reason"] for e in
                         checked["purchase_source_review"].get("exceptions",[]))),
                     identical_document_copies_ignored=combined["identical_document_copies_ignored"],
                     prior_applied_history=checked["prior_applied_history"],coverage_verified=False)
        artifact={"format":ARTIFACT,"request_sha256":sha256(request_bytes).hexdigest(),
                  "prefiling_sha256":sha256(prefiling_bytes).hexdigest(),
                  "request":q,"recurrence_packet":packet,
                  "generated_records":{n:read_unique_json(b) for n,b in reader.generated.items()},
                  "native_facts_and_lineage":combined,"prefiling_patch":patch}
        summary["lineage_sha256"]=sha256(encode(artifact)).hexdigest()
        if include_private_lineage:summary["private_lineage"]=artifact
        return summary
    except RecurrenceHold as e:
        return dict(out,disposition="held_preparation",stage="input",reason=str(e))
    except Exception:
        return dict(out,disposition="held_preparation",stage="input",reason="prepare_packet_unverified")
