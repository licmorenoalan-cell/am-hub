"""Private read-only plan for collecting originals after IVA period close.

Consumes an existing one-card prefiling projection and explicit stable
purchase-source policy. Does not access a portal, sign/issue a grant, infer
source authorization, create a new scope, or prepare a declaration. A plan
lists what a supervised operator must separately obtain and verify.
"""
from datetime import date,datetime
from hashlib import sha256
import re

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope,SCOPE_NAME
from am_hub_fiscal_drive_purchases import policy_for_client,POLICY_NAME,MAX_MANIFEST
from am_hub_fiscal_iva_prior_history import prior_periods

FORMAT="AMHUB-IVA-ACQUISITION-PLAN-1"
MAX_REQUEST=65536


def _held(reason):
    return dict(mode="IVA_READONLY_ACQUISITION_PLAN",disposition="HOLD",reason=reason,calculation="HOLD",
                authority_verified=False,session_verified=False,query_authorized=False,download_authorized=False,
                source_coverage_verified=False,presentacion_allowed=False,import_allowed=False,vep_allowed=False,
                payment_allowed=False,draft_allowed=False,external_actions=0)


def _need(condition):
    if not condition:raise ValueError("plan_unverified")


def _sha(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}",value) is not None


def _step(role,channel,periods,operations,validation,*,blocked_by=None):
    return dict(role=role,source=channel,periods=list(periods),requested_operations=list(operations),
                approvals="separate_exact_operator_authorization_required",validation=validation,
                blocked_by=blocked_by)


def review_acquisition_plan(case_dir,policy_dir,request_bytes,*,today=None):
    """Plan only: approved projected card and source policy are not a portal grant."""
    stage="private_request"
    try:
        today=datetime.now(TZ).date() if today is None else today
        _need(type(today) is date and type(request_bytes) is bytes and 0<len(request_bytes)<=MAX_REQUEST)
        request=read_unique_json(request_bytes)
        _need(type(request) is dict and set(request)=={"format","scope_sha256","policy_sha256"}
              and request["format"]==FORMAT and _sha(request["scope_sha256"]) and _sha(request["policy_sha256"])
              and request["scope_sha256"]!=request["policy_sha256"])
        stage="private_scope"
        scope_raw=read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST)
        _need(sha256(scope_raw).hexdigest()==request["scope_sha256"])
        scope=decode_prefiling_scope(scope_raw)
        obj=read_unique_json(scope_raw)
        stage="period_open"
        _need(scope.period<today.isoformat()[:7])
        stage="purchase_source_policy"
        raw_policy=read_private(policy_dir,POLICY_NAME,limit=MAX_MANIFEST)
        _need(sha256(raw_policy).hexdigest()==request["policy_sha256"])
        decision=policy_for_client(raw_policy,client=obj["client"],profile=obj["profile"],owner=scope.owner)["decision"]
        _need(decision in {"official_only","drive"})
        target=(scope.period,)
        preceding=tuple(prior_periods(scope.period))
        # Current and prior queries are purpose-specific. Operations are a
        # *requested* allowlist for a future operator; none are authorized
        # by this plan. Do not obtain any document before the first gate.
        steps=[
            _step("unfiled_observation","Portal IVA / DDJJ presentadas",target,("consult",),
                  "operator_observe_exact_period_unfiled_or_stop_if_filed_or_uncertain"),
            _step("registration_review","ARCA / inscripción y perfil tributario",target,("consult","download_original_if_available"),
                  "independent_reviewed_current_registration_and_treatment",blocked_by="unfiled_observation"),
            _step("ventas_raw","ARCA / Mis Comprobantes Emitidos",target,("consult","download_original"),
                  "original_supported_csv_zip_or_native_xlsx_exact_owner_period_capture_date",blocked_by="unfiled_observation"),
            _step("compras_raw","ARCA / Mis Comprobantes Recibidos",target,("consult","download_original"),
                  ("original_supported_csv_zip_required_for_drive_crosscheck_exact_owner_period_capture_date"
                   if decision=="drive" else "original_supported_csv_zip_or_native_xlsx_exact_owner_period_capture_date"),
                  blocked_by="unfiled_observation"),
            _step("source_ret","ARCA / Mis Retenciones (IVA)",target,("consult","download_original"),
                  "independent_exact_regime_period_inventory_no_rows_not_zero",blocked_by="unfiled_observation"),
            _step("source_perc","ARCA / Mis Retenciones (IVA)",target,("consult","download_original"),
                  "independent_exact_regime_period_inventory_no_rows_not_zero",blocked_by="unfiled_observation"),
            _step("prior_filed_pair","Portal IVA / DDJJ presentadas",(preceding[-1],),("consult","download_original"),
                  "previous_f2051_accepted_original_and_receipt_exact_reference",blocked_by="unfiled_observation"),
            _step("prior_deduction_use_history","Portal IVA / DDJJ presentadas y fuentes independientes de deducciones",
                  preceding,("consult","download_original"),"separate_prior_history_review_no_double_use",blocked_by="unfiled_observation"),
            _step("current_balances_adjustments","ARCA / Sistema de Cuentas Tributarias",target,("consult","download_original_if_available"),
                  "independent_current_technical_free_balance_uses_adjustments_payments_review",blocked_by="unfiled_observation"),
            _step("native_document_facts","ARCA / comprobantes originales u otra fuente ya autorizada",target,
                  ("consult","download_original_if_available"),
                  "native_document_availability_and_explicit_business_treatment_review",blocked_by="unfiled_observation"),
        ]
        if decision=="drive":
            steps.append(_step("drive_purchase_corroboration","Drive / restricted existing read-only acquisition",target,
                         ("consult","download_original"),"separate_private_drive_capture_with_scoped_grant",
                         blocked_by="unfiled_observation"))
        # Match the previously implemented validators rather than introduce a
        # parallel importer or use prefill/historical amounts as new evidence.
        return dict(_held("requires_exact_portal_authorization_and_live_delegated_session"),
                    disposition="operator_plan_only",period=scope.period,purchase_source_policy=decision,
                    first_gate="unfiled_observation",steps=steps,
                    subsequent_validators=["iva_prefiling_readiness_original_zip_and_classification",
                                           "iva_typed_v2_native_xlsx_inventory_and_recurrence",
                                           "iva_prior_history_independent_deductions",
                                           "iva_prepare_current_native_documents_and_policy",
                                           "independent_current_balances_and_uses"],
                    exact_capture_required=True)
    except Exception:
        return _held(stage)
