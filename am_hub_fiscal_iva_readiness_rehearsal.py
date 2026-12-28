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


def _typed_held(stage, **extra):
    return dict(_held(stage), mode="IVA_TYPED_ONE_CARD_PREVIEW_REHEARSAL_ONLY",
                fixture_only=True, writer_enabled=False, source_completeness_verified=False,
                current_sct_verified=False, actual_filing_verified=False,
                new_draft_allowed=False, send_allowed=False, card_closure_allowed=False, **extra)


def rehearse_typed_one_card_preview_fixture(case_directory,source_directory,selection_name,recurrence_name,
                 preview_files,reviewed_scope,reviewed_input,*,observed_at,
                 drive_policy_dir,history_dir):
    """Exercise the *actual* names-only V2 one-card flow and independent preview.

    Synthetic DEMO/00 only, same existing reviewed fixture contract as the
    legacy rehearsal. Deliberately restricted to official-only ordinary ARS
    A subset with independently reviewed empty current ordinary R/P exports.
    Fixed-width inputs and balance/use controls are separately supplied in
    the synthetic preview; they are never derived from documentary evidence.
    Nothing is written, downloaded, filed, applied, paid, sent or exposed.
    """
    from scripts.fiscal_review_iva_one_card import review_one_card, STATES
    from am_hub_fiscal_iva_capture_selection import assemble_selected_capture
    from am_hub_fiscal_iva_current_deduction_query import EMPTY_STATE
    from am_hub_fiscal_iva_typed_technical import FORMAT as TECHNICAL, review_typed_technical
    from am_hub_fiscal_iva_recurrence import MAX_PACKET, propose_recurrence
    stage="fixture_scope"
    try:
        scope,reviewed=deepcopy((reviewed_scope,reviewed_input))
        # Before reading any local path, reject real/unreviewed scopes.
        _check_scope(scope,reviewed,observed_at,None)
        _need(scope.cuit.startswith("00") and type(preview_files) is dict)
        files=dict(preview_files)
        _need(set(files)==ROLES and all(type(v) is bytes and
              sha256(v).hexdigest()==reviewed.manifest["files"][k]["sha256"] for k,v in files.items()))
        raw_scope=read_private(case_directory,SCOPE_NAME,limit=65536)
        projection=read_unique_json(raw_scope)
        expected_scope=dict(client=scope.client, profile=scope.profile, owner=scope.cuit, period=scope.period)
        _need((projection["client"],projection["profile"],projection["card"],projection["cuit"],projection["period"])==
              (scope.client,scope.profile,scope.card,scope.cuit,scope.period)
              and projection["reviewed_card_revision"]==scope.card_rev
              and projection["reviewed_agenda_revision"]==scope.agenda_rev)
        day=observed_at.astimezone(TZ).date()
        stage="capture_selection"
        # Capture gate itself checks exact reviewed unfiled observation BEFORE
        # optional current files. The same selection is exercised by one-card.
        assembly=assemble_selected_capture(case_directory,source_directory,drive_policy_dir,
            selection_name,today=day,history_dir=history_dir)
        capture_raw=assembly.capture_bytes
        capture=read_unique_json(capture_raw)
        _need(capture["scope_sha256"]==sha256(raw_scope).hexdigest()
              and capture["unfiled"]["status"]=="unfiled_observed")
        recurrence_raw=read_private(source_directory,recurrence_name,limit=MAX_PACKET)
        recurrence=read_unique_json(recurrence_raw)
        _need(recurrence["scope"]==expected_scope)
        args=dict(source_dir=source_directory,policy_dir=drive_policy_dir,history_dir=history_dir,
                  today=day,capture_selection_name=selection_name,recurrence_name=recurrence_name)
        stage="one_card_documentary"
        summary=review_one_card(case_directory,**args)
        _need(summary["disposition"]=="HOLD" and summary["checkpoint"]=="technical_complete"
              and summary["technical_candidates_documentary_only"] is True
              and summary["current_triage_checkpoint"]=="documentary_triage"
              and summary["current_triage_documentary_only"] is True
              and summary["current_prior_period_count"]==5
              and summary["current_sct_query_coverage"]["balance_query"]=="complete_reviewed"
              and summary["current_sct_query_coverage"]["uses_query"] in ("complete_reviewed","no_rows_observed")
              and summary["external_actions"]==0
              and not any(v for k,v in summary.items() if k.endswith(("_allowed","_verified","_authorized")))
              and summary["writer_enabled"] is False)
        stage="independent_empty_queries"
        for role in ("source_ret","source_perc"):
            _need(summary["source_checklist"][role]==STATES[EMPTY_STATE]
                  and summary["current_deduction_exception_counts"][role]["rows"]==0)
        # Independent reviewed six-file fixture input is mandatory, even
        # when a real-shaped documentary inventory happens to contain zero
        # rows. Never create or clear a TXT from the current query observation.
        _need(files["retenciones"]==b"" and files["percepciones"]==b""
              and reviewed.control["amounts"]["retenciones"]=="0.00"
              and reviewed.control["amounts"]["percepciones"]=="0.00")
        stage="typed_technical"
        technical_request=encode(dict(format=TECHNICAL,
            capture_sha256=sha256(capture_raw).hexdigest(),
            recurrence_sha256=sha256(recurrence_raw).hexdigest(),drive_manifest_sha256=None))
        technical=review_typed_technical(case_directory,source_directory,drive_policy_dir,
            technical_request,capture_raw,recurrence_raw,today=day,history_dir=history_dir,
            _reserved_selection_pin=assembly.selection_ref["sha256"])
        _need(technical["disposition"]=="complete_technical_candidates_only"
              and technical["purchase_source_gate"]=="official_only_explicit"
              and technical["inventory_rows"]==summary["inventory_rows"]
              and technical["calculation"]=="HOLD"
              and not any(v for k,v in technical.items() if k.endswith(("_allowed","_verified")))
              and technical["writer_enabled"] is False and technical["external_actions"]==0)
        stage="inventory_bridge"
        # Reuse the existing actual recurrence engine and native parser,
        # not totals supplied by a caller. Independently compare every
        # source row to the fixed-width reviewed fixture input, even if
        # aggregate totals would happen to be identical.
        reader=PacketFiles(source_directory)
        proposals=propose_recurrence(source_directory,recurrence_raw,today=day,_prepared_reader=reader)
        _need(proposals["disposition"]=="recurrence_proposals_complete"
              and proposals["exception_rows"]==0 and proposals["calculation"]=="HOLD"
              and not any(v for k,v in proposals.items() if k.endswith(("_allowed","_verified")))
              and proposals["external_actions"]==0)
        native_reader=PacketFiles(source_directory)
        inventory,_=raw_inventory(native_reader,recurrence["sources"],expected_scope,day)
        from_native=_native_inventory(inventory,proposals["classifications"])
        independent=_fixed_inventory(files,scope.period,scope.cuit)
        _need(from_native==independent and len(from_native)==technical["inventory_rows"]
              and proposals["inventory_rows"]==len(from_native))
        # The existing V2 technical subset only exposes candidate debit
        # and *potential* credit. Do not infer eligibility from the match;
        # the independent synthetic fixture explicitly stipulates reviewed
        # full-credit inputs and balances, under its own contract.
        native_debit=sum((v[2] for k,v in from_native.items() if k[0]=="ventas"),ZERO)
        native_credit=sum((v[2] for k,v in from_native.items() if k[0]=="compras"),ZERO)
        _need(technical["technical_candidates_ars"]==dict(
            sale_debit=f"{native_debit:.2f}",potential_purchase_credit=f"{native_credit:.2f}"))
        stage="independent_preview"
        preview=preview_calculation_fixture(_StaticReader(scope,reviewed,observed_at),files)
        _need(preview["mode"]=="FIXTURE_ESTIMATE_ONLY" and preview["external_actions"]==0
              and not any(v for k,v in preview.items() if k.endswith(("_allowed","_verified"))))
        stage="final_recheck"
        # Re-evaluate the actual one-card chain and independently recheck
        # every original cached in the native/recurrence readers. The
        # assembly checks all selected file/review/proof bytes and scope.
        def recheck_selected():
            assembly.recheck()
            for cached in (reader,native_reader):
                for name,raw in cached.cache.items():
                    _need(read_private(source_directory,name,limit=len(raw))==raw)
            _need(read_private(case_directory,SCOPE_NAME,limit=len(raw_scope))==raw_scope
                  and read_private(source_directory,recurrence_name,limit=len(recurrence_raw))==recurrence_raw)
        recheck_selected()
        _need(review_one_card(case_directory,**args)==summary)
        # Equal aggregate summaries cannot substitute for immutable evidence.
        recheck_selected()
        audit=dict(typed_capture_sha256=sha256(capture_raw).hexdigest(),
                   recurrence_revision=sha256(recurrence_raw).hexdigest(),
                   independent_preview_input_revision=preview["input_revision"],
                   preview_revision=reviewed.revision(),
                   classification_inventory=len(from_native),
                   preview_totals={k:str(preview[k]) for k in
                       ("debito","credito","tecnico_arca","tecnico_favor","libre_previo_neto",
                        "deducciones_netas","saldo_pagar","libre_favor")},
                   notice_state="HOLD_requires_verified_official_filing_and_independent_notice_review")
        # Fixed, aggregate synthetic output only. The two independently
        # supplied controls and preview totals are not a real tax result.
        return dict(_typed_held("audit_rehearsed"),
            disposition="typed_fixture_chain_matched_no_fiscal_authority",
            inventory_rows=len(from_native),one_card_documentary_matched=True,
            independent_fixed_width_inventory_matched=True,
            current_empty_queries_documentary_only=True,
            audit_packet=audit,audit_sha256=fixture_pin(audit),
            handoff_requires=["verified_official_source_scope_and_current_unfiled_authority",
                              "verified_current_credit_deduction_eligibility_and_balance_uses",
                              "separate_authorized_filing_and_official_accepted_pair",
                              "independent_payment_state_and_verified_existing_voucher_if_payable",
                              "reviewed_recipient_mailbox_and_independent_draft_sent_readback"])
    except Exception:
        return _typed_held(stage)
