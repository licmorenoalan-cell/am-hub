"""One-time private registry provision from an already authorized roster.

Uses the existing minimized client/profile projection fields; this is not
a new database exporter. A dated roster membership and approval reference
are supplied and pinned by the trusted operator, not inferred from a live
roster, names, prior filings or a future onboarding.
"""
from datetime import datetime
from pathlib import Path

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_drive_acquisition import AcquisitionBlocked,PrivateOutput,check,instant,utcnow
from am_hub_fiscal_drive_capture import encode
from am_hub_fiscal_drive_purchases import (
    MAX_MANIFEST,MAX_FILES,POLICY_FORMAT,POLICY_NAME,exact_keys,identifier,owner_id,pin,digest,token,
    policy_for_client,
)
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_scope_export import CLIENT_FIELDS,PROFILE_FIELDS

ROSTER_FORMAT="AMHUB-PURCHASE-ROSTER-1"
APPROVAL_FORMAT="AMHUB-PURCHASE-INITIAL-POLICY-APPROVAL-1"


def build_initial_policy(roster_raw,approval_raw,approval_evidence,*,now=None):
    """Exact fixed membership; new clients not listed will return pending.

    All identity rows must be exact active fiscal scope. The approval binds
    the SHA of this roster as of its cutoff (not an arbitrary later pull).
    """
    now=now or utcnow()
    check(all(type(v) is bytes and 0<len(v)<=MAX_MANIFEST for v in (roster_raw,approval_raw,approval_evidence)),
          "policy_provision_inputs")
    roster,approval=read_unique_json(roster_raw),read_unique_json(approval_raw)
    check(exact_keys(roster,{"format","as_of","captured_at","coverage","clients","profiles"})
          and roster["format"]==ROSTER_FORMAT and roster["coverage"]=="reviewed_active_fiscal_roster_at_cutoff"
          and type(roster["clients"]) is list and type(roster["profiles"]) is list
          and 0<len(roster["clients"])==len(roster["profiles"])<=MAX_FILES,
          "roster_scope_unverified")
    check(exact_keys(approval,{"format","roster_sha256","approved_at","decision","target","approval_evidence_sha256"})
          and approval["format"]==APPROVAL_FORMAT and approval["roster_sha256"]==pin(roster_raw)
          and approval["approval_evidence_sha256"]==pin(approval_evidence)
          and approval["decision"]=="one_drive_existing_official_only",
          "roster_approval_unverified")
    as_of,captured,approved=(instant(roster["as_of"]),instant(roster["captured_at"]),instant(approval["approved_at"]))
    # If a projection is materialized after the approval, its asserted
    # membership must still be as-of the actual decision day/cutoff.
    check(as_of<=captured<=now and as_of<=approved<=now
          and as_of.astimezone(TZ).date()==approved.astimezone(TZ).date(),
          "roster_approval_cutoff_mismatch")
    target=approval["target"]
    check(exact_keys(target,{"client","profile","cuit","folder_id"}) and identifier(target["client"])
          and identifier(target["profile"]) and owner_id(target["cuit"]) and token(target["folder_id"]),
          "target_scope_unverified")
    clients=set();normalized=set()
    for row in roster["clients"]:
        check(exact_keys(row,CLIENT_FIELDS) and identifier(row["cliente"]) and type(row["estado"]) is str
              and row["estado"].strip().casefold() in ("activo","activa"),"roster_client_invalid")
        name=row["cliente"];norm=" ".join(name.casefold().split())
        check(name not in clients and norm not in normalized,"roster_duplicate_client")
        clients.add(name);normalized.add(norm)
    profiles=set();cuities=set();rows_by_client={}
    for row in roster["profiles"]:
        check(exact_keys(row,PROFILE_FIELDS) and identifier(row["id"]) and row["cliente"] in clients
              and type(row["cuit"]) is str,"roster_profile_invalid")
        cuit=validate_cuit(row["cuit"])
        check(row["id"] not in profiles and cuit not in cuities and row["cliente"] not in rows_by_client,
              "roster_duplicate_profile")
        profiles.add(row["id"]);cuities.add(cuit)
        rows_by_client[row["cliente"]]=(row["id"],cuit)
    check(set(rows_by_client)==clients and rows_by_client.get(target["client"])==(target["profile"],target["cuit"]),
          "target_not_exactly_in_roster")
    pin_approval=pin(approval_raw);rows=[]
    for client in sorted(rows_by_client,key=str.casefold):
        profile,cuit=rows_by_client[client];is_target=client==target["client"]
        rows.append(dict(client=client,profile=profile,cuit=cuit,decision="drive" if is_target else "official_only",
                         folder_id=target["folder_id"] if is_target else None,review_sha256=pin_approval))
    policy_raw=encode(dict(format=POLICY_FORMAT,clients=rows))
    check(len(policy_raw)<=MAX_MANIFEST and policy_for_client(policy_raw,client=target["client"],
          profile=target["profile"],owner=target["cuit"])["decision"]=="drive","generated_policy_invalid")
    return policy_raw,dict(roster_sha256=pin(roster_raw),approval_sha256=pin_approval,approval_evidence_sha256=pin(approval_evidence),
                           policy_sha256=pin(policy_raw),snapshot_as_of=roster["as_of"],existing_clients=len(rows),
                           drive_required=1,official_only=len(rows)-1,unknown_future="pending",
                           authority_verified=False,external_writes=0)


def provision_registry(private_dir,registry_dir,*,roster_name,approval_name,evidence_name,now=None):
    """Write a brand-new 0700 registry only, never update an existing one."""
    roster=read_private(private_dir,roster_name,limit=MAX_MANIFEST)
    approval=read_private(private_dir,approval_name,limit=MAX_MANIFEST)
    evidence=read_private(private_dir,evidence_name,limit=MAX_MANIFEST)
    raw,proof=build_initial_policy(roster,approval,evidence,now=now)
    # Compare the exact source snapshots again before creating the registry.
    check((roster,approval,evidence)==tuple(read_private(private_dir,n,limit=MAX_MANIFEST)
          for n in (roster_name,approval_name,evidence_name)),"policy_provision_source_changed")
    with PrivateOutput(registry_dir) as out:
        out.write(POLICY_NAME,raw)
        out.write("policy-provisioning-proof.json",encode(proof))
        out.complete=True
    return proof
