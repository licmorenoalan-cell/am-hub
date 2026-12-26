"""One-case *synthetic* IVA preparation-to-preview rehearsal.

Bind independent reviewed fixture inputs to the same native acquisition by
document identity and rate components. No source bytes are reconstructed,
files written, portal accessed or fiscal/mail action performed. No real
preview entry point is changed. Historical Art.14 IIBB is a separate route.
"""
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_input_fixture import LENGTHS, RATES, ROLES, _records, _header, _aliquot, fixture_pin
from am_hub_fiscal_iva_operator_preview_fixture import _check_scope, preview_calculation_fixture
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME
from am_hub_fiscal_iva_prepare import prepare_iva, encode
from am_hub_fiscal_iva_recurrence import PacketFiles, raw_inventory

ZERO=Decimal("0.00")
NATIVE_RATES={"0004":"10,5%","0005":"21%","0006":"27%","0008":"5%","0009":"2,5%"}


def _need(condition):
    if not condition:
        raise ValueError("fixture_bridge_unverified")


def _held(stage,**extra):
    return dict(mode="IVA_PREPARATION_PREVIEW_REHEARSAL_ONLY",calculation="HOLD",
                disposition="held",stage=stage,authority_verified=False,eligibility_verified=False,
                presentacion_allowed=False,import_allowed=False,vep_allowed=False,
                payment_allowed=False,draft_allowed=False,external_actions=0,
                draft_handoff="HOLD_requires_verified_official_filing_and_independent_notice_review",**extra)


class _StaticReader:
    """In-memory reviewed fixture values, not a live scope or vendor provider."""
    def __init__(self,scope,reviewed,clock):
        self.scope=scope;self.reviewed=reviewed;self.clock=clock
    def read_current(self):return self.scope,self.reviewed
    def now(self):return self.clock


def _fixed_inventory(files,period,owner):
    """Independent fixed-width fixture rows, with full identity and rate buckets.

    Existing strict preview will also revalidate every ledger and deduction.
    This bridge is narrower: only ordinary ARS A/NC, full candidate credit,
    no untaxed/exempt/other taxes. It cannot generalize a tax treatment.
    """
    result={}
    for side in ("ventas","compras"):
        headers=_records(files[side+"_cbte"],LENGTHS[side+"_cbte"])
        rates=_records(files[side+"_alicuotas"],LENGTHS[side+"_alicuotas"])
        pos=0
        for h in headers:
            key,count,total,extras,computable,_,party=_header(h,side,period,owner)
            kind,pv,num=map(int,key[:3])
            _need(kind in {1,3} and extras==ZERO)
            day=datetime.strptime(h[:8],"%Y%m%d").date().isoformat()
            identity=(side,day,kind,pv,num,party)
            _need(identity not in result and pos+count<=len(rates))
            buckets={}
            for line in rates[pos:pos+count]:
                actual,code,net,vat=_aliquot(line,side)
                _need(actual==key and code in NATIVE_RATES and code not in buckets)
                buckets[code]=(net,vat)
            pos+=count
            net=sum((v[0] for v in buckets.values()),ZERO)
            vat=sum((v[1] for v in buckets.values()),ZERO)
            _need(total==net+vat and (side=="ventas" or computable==vat))
            result[identity]=(buckets,net,vat,total)
        _need(pos==len(rates))
    return result


def _native_inventory(inventory,entries):
    decided={e["row_pin"]:e for e in entries}
    _need(len(decided)==len(entries)==len(inventory) and set(decided)==set(inventory))
    result={}
    for pin,item in inventory.items():
        row=item.classification;identity=item.identity;tax=item.tax;e=decided[pin]
        _need(row.kind in {1,3} and row.currency=="ARS" and row.exchange==1
             and row.owner_relation=="exact" and row.rates_consistent and row.residual==ZERO)
        side=row.role.split("_")[0]
        treatment={("ventas",1):"sale_debit",("ventas",3):"sale_credit_note",
                   ("compras",1):"purchase_candidate_cf",("compras",3):"purchase_credit_note"}[side,row.kind]
        _need(e["role"]==row.role and e["treatment"]==treatment
              and Decimal(e["candidate_ars"])==row.native_vat)
        # Exclusions, non-credit, other tributes and mixed treatments cannot
        # be silently represented as all-credit in the narrow preview.
        for k in ("Imp. Neto Gravado IVA 0%","Imp. Neto No Gravado","Imp. Op. Exentas","Otros Tributos"):
            _need(tax[k] is None or Decimal(tax[k])==ZERO)
        buckets={}
        for code,label in NATIVE_RATES.items():
            a,b=tax["Imp. Neto Gravado IVA "+label],tax["IVA "+label]
            _need((a is None)==(b is None))
            if a is not None:
                net,vat=Decimal(a),Decimal(b)
                if net or vat:
                    _need(net>ZERO and vat>ZERO)
                    buckets[code]=(net,vat)
        _need(bool(buckets) and sum((v[0] for v in buckets.values()),ZERO)==row.native_net
              and sum((v[1] for v in buckets.values()),ZERO)==row.native_vat
              and row.native_total==row.native_net+row.native_vat)
        key=(side,identity["date"],row.kind,identity["pv"],identity["number"],identity["party"])
        _need(key not in result)
        result[key]=(buckets,row.native_net,row.native_vat,row.native_total)
    return result


def rehearse_preparation_preview_fixture(case_directory,source_directory,request_bytes,prefiling_bytes,
                 preview_files,reviewed_scope,reviewed_input,*,observed_at,
                 drive_policy_dir,drive_manifest_bytes=None,drive_source_dir=None):
    """Compose the acquisition/preparation and preview paths without any writes.

    This module only accepts the existing DEMO/00 synthetic protocol. Tests
    use the existing fixture-only scope substitution for the ordinary
    preparation reader; its real entry point remains unchanged and closed.
    """
    stage="fixture_scope"
    try:
        scope,reviewed=deepcopy((reviewed_scope,reviewed_input))
        _check_scope(scope,reviewed,observed_at,None)
        _need(scope.cuit.startswith("00") and type(preview_files) is dict)
        files=dict(preview_files)
        _need(set(files)==ROLES and all(type(v) is bytes and
              sha256(v).hexdigest()==reviewed.manifest["files"][k]["sha256"] for k,v in files.items()))
        raw_scope=read_private(case_directory,SCOPE_NAME,limit=65536)
        _need(sha256(raw_scope).hexdigest()==read_unique_json(prefiling_bytes)["scope_sha256"])
        projection=read_unique_json(raw_scope)
        _need((projection["client"],projection["profile"],projection["card"],projection["cuit"],projection["period"])==
              (scope.client,scope.profile,scope.card,scope.cuit,scope.period)
              and projection["reviewed_card_revision"]==scope.card_rev
              and projection["reviewed_agenda_revision"]==scope.agenda_rev)
        day=observed_at.astimezone(TZ).date()
        stage="preparation"
        prepared=prepare_iva(case_directory,source_directory,request_bytes,prefiling_bytes,today=day,
                   drive_policy_dir=drive_policy_dir,drive_manifest_bytes=drive_manifest_bytes,
                   drive_source_dir=drive_source_dir,include_private_lineage=True)
        if prepared["disposition"]!="prepared_classifications_only":
            return _held(stage,preparation_state=prepared["disposition"],
                         exception_rows=prepared.get("exception_rows",0))
        _need(prepared["exception_rows"]==0 and prepared["document_exception_counts"]=={}
            and prepared["purchase_source_gate"] in {"official_only_explicit","documentary_compared_only"}
            and prepared["prefiling_structural_disposition"]=="classification_complete_unverified")
        lineage=prepared["private_lineage"]
        _need(sha256(encode(lineage)).hexdigest()==prepared["lineage_sha256"]
              and lineage["request_sha256"]==sha256(request_bytes).hexdigest()
              and lineage["prefiling_sha256"]==sha256(prefiling_bytes).hexdigest())
        packet=lineage["recurrence_packet"]
        _need(packet["scope"]=={"client":scope.client,"profile":scope.profile,"owner":scope.cuit,"period":scope.period})
        stage="inventory_bridge"
        native,_=raw_inventory(PacketFiles(source_directory),packet["sources"],packet["scope"],day)
        current=lineage["prefiling_patch"]["classifications"]
        from_native=_native_inventory(native,current)
        from_fixed=_fixed_inventory(files,scope.period,scope.cuit)
        _need(from_native==from_fixed and len(from_native)==prepared["inventory_rows"])
        # The independent controls and prior balances are still needed;
        # identical invoice rows do not establish deductions or carry.
        stage="independent_preview"
        preview=preview_calculation_fixture(_StaticReader(scope,reviewed,observed_at),files)
        _need(preview["mode"]=="FIXTURE_ESTIMATE_ONLY")
        # Audit binds content only. No raw rows, owner, reference, mail body,
        # destinations, source paths, credentials or PDF artifacts returned.
        audit=dict(preparation_lineage_sha256=prepared["lineage_sha256"],
                   preview_revision=reviewed.revision(),classification_inventory=len(from_native),
                   independent_preview_input_revision=preview["input_revision"],
                   preview_totals={k:str(preview[k]) for k in
                       ("debito","credito","tecnico_arca","tecnico_favor","libre_previo_neto",
                        "deducciones_netas","saldo_pagar","libre_favor")},
                   notice_state="HOLD_requires_verified_official_filing_and_independent_notice_review")
        return dict(_held("audit_rehearsed"),disposition="fixture_chain_matched_no_fiscal_authority",
                    inventory_rows=len(from_native),audit_packet=audit,audit_sha256=fixture_pin(audit),
                    handoff_requires=["verified_original_ddjj_and_accepted_receipt","independent_current_balance_and_payment_state","verified_current_voucher_if_payable",
                                      "reviewed_recipient_mailbox_and_exact_attachments","independent_draft_and_sent_readback"])
    except Exception:
        return _held(stage)
