"""Una tarjeta IVA: revisión local sin efectos fiscales ni salida de datos."""
import argparse
from contextlib import redirect_stdout,redirect_stderr
import logging
from datetime import date,datetime
from hashlib import sha256
import json
from pathlib import Path
import sys

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_acquired_intake import MAX_CAPTURE,FORMAT_TYPED,_Pins,review_acquired_intake
from am_hub_fiscal_iva_acquisition_plan import MAX_REQUEST, review_acquisition_plan
from am_hub_fiscal_iva_documentary_lifecycle import FORMAT as LIFECYCLE,review_documentary_lifecycle
from am_hub_fiscal_iva_current_triage import FORMAT as TRIAGE,review_current_triage
from am_hub_fiscal_iva_current_deduction_query import EMPTY_STATE,NONEMPTY_STATE
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_iva_presentation_observation import strict_evidence_pins
from am_hub_fiscal_iva_prior_history import prior_periods
from am_hub_fiscal_iva_recurrence import MAX_PACKET,specimen
from am_hub_fiscal_iva_typed_technical import FORMAT as TECHNICAL,_refs
from am_hub_fiscal_drive_purchases import MAX_MANIFEST
from am_hub_fiscal_iva_capture_selection import assemble_selected_capture,AssemblyError,MAX_SELECTION
from am_hub_fiscal_iva_archive_selection import FORMAT as ARCHIVE_SELECTION, assemble_archive_selection

FORMAT="AMHUB-IVA-ONE-CARD-PILOT-1"
ASSEMBLED_FORMAT="AMHUB-IVA-ONE-CARD-ASSEMBLED-1"
NAME="one-card-pilot.json"
ROLES=("profile","ventas_raw","compras_raw","source_ret","source_perc","prior_history","current_balances")
STATES={
    "missing":"Falta evidencia",
    "reviewed_reference_only":"Perfil documental revisado",
    "typed_inventory_review_only":"Inventario documental revisado",
    "empty_export_and_observation_review_only":"Exportación vacía y consulta revisadas; no prueba de saldo cero",
    "no_rows_not_zero":"Consulta sin filas; no equivale a cero",
    NONEMPTY_STATE:"Exportación original con filas y consulta exacta revisadas; aplicación pendiente",
    "scoped_sct_queries_documentary_only":"Consultas de saldos y usos revisadas; importes y disponibilidad no verificados",
    EMPTY_STATE:"Exportación original sin filas y consulta exacta revisadas; no acredita deducción cero",
    "partial":"Cobertura parcial",
    "captured_pin_only":"Archivo identificado, no validado",
    "unsupported_or_unverified_inventory":"Formato o inventario no verificable",
    "source_inventory_only_owner_and_eligibility_unverified":"Inventario documental; titular y aplicación pendientes",
    "historical_five_period_documentary_match":"Archivo histórico conciliado; no prueba de uso actual",
    "pinned_document_only_independent_availability_unverified":"Documento identificado; disponibilidad actual no verificada",
    "HOLD":"Revisión pendiente",
}
CHECKPOINTS={
    "packet":"Revisar el índice privado y sus referencias.",
    "selection":"Revisar los nombres seleccionados del expediente privado, sin reconstruir evidencia.",
    "scope":"Revisar el alcance aprobado de una única tarjeta, plan, política y período cerrado.",
    "capture":"Falta el índice de captura V2 exacto o no coincide su huella.",
    "capture_manifest":"Actualizar la captura del período cerrado a la fecha local de hoy.",
    "plan_scope":"Revisar alcance, plan y política de compras; no seleccionar otra tarjeta.",
    "unfiled_gate":"Revisar primero DDJJ presentadas para el titular y período exactos.",
    "uncertain":"Estado de presentación incierto: detener la preparación.",
    "current_sources":"Revisar perfil y originales de ventas/compras del período.",
    "typed_current_source":"El original, la consulta o la revisión del inventario no concilian.",
    "deduction_sources":"Revisar fuentes de retenciones y percepciones.",
    "prior_history":"Revisar originales y aplicaciones de cinco períodos anteriores.",
    "current_balances":"Revisar el respaldo de saldos y usos actuales.",
    "final_scope_and_policy":"La evidencia cambió o la revisión final no concilia.",
    "source_dir":"Falta el directorio de las fuentes oficiales privadas.",
    "recurrence":"Falta o no concilia el paquete de hechos y recurrencia.",
    "drive":"Falta o no concilia el respaldo privado de Drive.",
    "contradictory_archive":"Hay indicios contradictorios de presentación; no preparar otra DDJJ.",
    "archive":"Falta o no concilia el índice del archivo de presentación existente.",
    "archive_missing":"Hay observación de presentación previa; revisar F2051 y acuse ya emitidos.",
    "archive_scope":"Revisar alcance y referencias del archivo de presentación existente.",
    "archived_filing_payment":"Revisar el par original/acuse y el VEP o recibo de pago si existe.",
    "archive_mail":"Revisar archivo de aviso previo sin reenviar.",
    "final_recheck":"Los archivos cambiaron durante la revisión; revisar de nuevo.",
    "request":"Revisar la vinculación de los documentos ya capturados.",
    "acquired_current_sources":"Revisar los originales faltantes o no aceptados.",
    "scope_and_policy":"Revisar la política y el alcance exactos.",
    "recurrence_binding":"Revisar que la recurrencia corresponda a los mismos originales y perfil.",
    "purchase_source_gate":"Completar el cotejo de compras exigido por la política, sin sustituir las fuentes.",
    "recurrence_proposals":"Resolver solo excepciones de clasificación que no admiten tratamiento vigente probado.",
    "complete_candidate":"Revisar la correspondencia completa de propuestas y comprobantes.",
    "final_evidence_recheck":"La evidencia de clasificación u originales cambió; revisar de nuevo.",
    "technical_missing":"Falta el paquete exacto de hechos y recurrencia.",
    "technical_complete":"Candidatos técnicos revisados. Falta verificar crédito computable, deducciones, usos y saldos actuales.",
    "archived_documentary_only":"Archivo de presentación revisado. Verificar estado vigente, pago/imputación y buzón por separado; no repetir acciones.",
    "lifecycle_manifest":"Revisar referencias y alcance del ciclo documental.",
    "current_observation":"Revisar la observación actual de presentación.",
    "input_recheck":"Una referencia privada cambió durante la ejecución; repetir la revisión sin operar.",
    "current_triage":"No se pudo revisar la evidencia de deducciones y saldos; detener sin operar.",
}
EXCEPTIONS={
    "invoice_identity_already_in_prior_period","source_identity_exception","source_arithmetic_exception",
    "document_facts_missing_or_unverified","standing_criterion_amount_outside_scope",
    "overlapping_criterion_amount_scope","prior_profile_or_rules_changed","no_verified_recurring_pattern",
    "incomplete_matching_item_history","conflicting_item_or_standing_treatments","current_treatment_incompatible",
}


TRIAGE_STEPS={
    "accepted_prior_history":"Completar el historial de cinco períodos anteriores y sus aplicaciones.",
    "current_deduction_queries":"Revisar las consultas exactas de retenciones y percepciones; vacío no equivale a cero.",
    "current_sct_queries":"Completar consultas vigentes de saldos por origen y usos.",
    "documentary_triage":"Revisar candidatos repetidos, restituciones y disponibilidad real de saldos; no calcular ni presentar.",
    "request":"Revisar referencias del mismo expediente, sin crear otro índice.",
}
TRIAGE_COUNTS=("rows","positive_rows","reversal_rows","candidate_prior_certificate_rows",
    "candidate_prior_document_rows","candidate_prior_full_payload_rows","candidate_prior_undated_payload_rows",
    "repeated_current_full_payload_rows","repeated_current_document_rows","no_prior_key_hit_rows")
TRIAGE_COVERAGE={"complete_reviewed","partial","no_rows_observed"}


def _triage_summary(report):
    """Fixed vocabulary/count-only projection, not the private triage report."""
    stage=report.get("stage")
    if stage not in TRIAGE_STEPS:stage="request"
    out=dict(current_triage_checkpoint=stage,current_triage_next_step=TRIAGE_STEPS[stage],
             current_triage_documentary_only=False)
    if stage!="documentary_triage" or report.get("disposition_detail")!="review_current_exceptions_only":
        return out
    # Reject malformed or future report shapes rather than echo private values.
    if (report.get("disposition")!="HOLD" or report.get("calculation")!="HOLD"
            or report.get("external_actions")!=0
            or any(report.get(k) is not False for k in ("eligibility_verified","authority_verified",
                "prior_actual_use_verified","independent_availability_verified","writer_enabled",
                "presentacion_allowed","import_allowed","vep_allowed","draft_allowed","payment_allowed"))
            or any(report.get(k) is not None for k in ("allowable_deductions","available_technical","available_free"))):
        return dict(current_triage_checkpoint="request",current_triage_next_step=TRIAGE_STEPS["request"],current_triage_documentary_only=False)
    counts=report.get("deduction_triage");cover=report.get("sct_query_coverage")
    if type(counts) is not dict or set(counts)!={"source_ret","source_perc"} or type(cover) is not dict or set(cover)!={"balance_query","uses_query"}:
        return dict(current_triage_checkpoint="request",current_triage_next_step=TRIAGE_STEPS["request"],current_triage_documentary_only=False)
    clean={};observations={}
    for role in ("source_ret","source_perc"):
        row=counts[role]
        if type(row) is not dict or any(type(row.get(k)) is not int or not 0<=row[k]<=200000 for k in TRIAGE_COUNTS):
            return dict(current_triage_checkpoint="request",current_triage_next_step=TRIAGE_STEPS["request"],current_triage_documentary_only=False)
        state=row.get("source_observation")
        if (state not in (EMPTY_STATE,NONEMPTY_STATE)
                or (state==EMPTY_STATE and (any(row[k]!=0 for k in TRIAGE_COUNTS)
                                              or "observed_documentary_amounts_only" not in row
                                              or row.get("observed_documentary_amounts_only") is not None))
                or (state==NONEMPTY_STATE and row["rows"]<=0)):
            return dict(current_triage_checkpoint="request",current_triage_next_step=TRIAGE_STEPS["request"],current_triage_documentary_only=False)
        clean[role]={k:row[k] for k in TRIAGE_COUNTS}
        observations[role]=("Exportación original sin filas y consulta exacta revisadas; no acredita deducción cero"
                            if state==EMPTY_STATE else "Exportación con filas y consulta exacta revisadas")
    if any(type(v) is not str or v not in TRIAGE_COVERAGE for v in cover.values()) or type(report.get("historical_period_count")) is not int or report["historical_period_count"]!=5:
        return dict(current_triage_checkpoint="request",current_triage_next_step=TRIAGE_STEPS["request"],current_triage_documentary_only=False)
    return dict(out,current_triage_documentary_only=True,current_deduction_exception_counts=clean,
                current_deduction_source_observation=observations,
                current_sct_query_coverage={k:cover[k] for k in ("balance_query","uses_query")},
                current_prior_period_count=5)


def _pin(raw):return sha256(raw).hexdigest()
def _bytes(obj):return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
def _need(ok):
    if not ok:raise ValueError("one_card_pilot_unverified")


def _summary(checkpoint,*,review=None,acquired=None,ignored_preparation=False,triage=None):
    """Construct a fixed vocabulary output; never serialize a raw report."""
    checkpoint=checkpoint if checkpoint in CHECKPOINTS else "packet"
    out=dict(mode="IVA_ONE_CARD_PILOT_READ_ONLY",disposition="HOLD",checkpoint=checkpoint,
        next_step=CHECKPOINTS[checkpoint],external_actions=0,writer_enabled=False,
        calculation_authorized=False,presentacion_allowed=False,vep_allowed=False,payment_allowed=False,
        new_draft_allowed=False,send_allowed=False,card_closure_allowed=False,
        current_sct_verified=False,source_completeness_verified=False,mailbox_verified=False)
    if acquired and acquired.get("reported_status")=="already_filed":
        out["filing_observation"]="already_filed_reported"
        out["do_not_repeat_filing"]=True
    if ignored_preparation:out["preparation_refs_ignored_for_already_filed"]=True
    if acquired and acquired.get("disposition")=="acquired_documentary_review_only":
        states=acquired.get("source_states",{})
        out["source_checklist"]={role:STATES.get(states.get(role),"Revisión pendiente") for role in ROLES}
        out["missing_documentary_roles"]=[role for role in ROLES if states.get(role)=="missing"]
        cover=acquired.get("sct_query_coverage")
        if type(cover) is dict and set(cover)=={"balance_query","uses_query"} and all(type(v) is str and v in TRIAGE_COVERAGE for v in cover.values()):
            out["current_sct_documentary_query_coverage"]={role:cover[role] for role in ("balance_query","uses_query")}
    if review:
        observation=review.get("filing_observation")
        if observation in ("uncertain","unfiled_observed","already_filed_reported"):out["filing_observation"]=observation
        if review.get("duplicate_filing_reconciliation_required") is True:
            out["do_not_repeat_filing"]=True
        technical=review.get("technical",{})
        if technical:
            out["technical_candidates_documentary_only"]=technical.get("disposition")=="complete_technical_candidates_only"
            for name in ("inventory_rows","exception_rows"):
                count=technical.get(name)
                if type(count) is int and 0<=count<=200000:out[name]=count
            counts=technical.get("exception_counts",{})
            clean={key:v for key,v in counts.items() if key in EXCEPTIONS and type(v) is int and 0<=v<=200000}
            if clean:out["exception_categories"]=clean
        archived=review.get("archive_review",{})
        if archived:
            out["archived_original_pair_matched"]=review.get("archived_filing_pair_document_matched") is True
            out["archived_payment_receipt_matched"]=archived.get("payment_document_matched") is True
            out["archived_vep_observed"]=archived.get("existing_vep_do_not_reissue") is True
            out["optional_document_conflict"]=review.get("optional_document_review_conflict") is True
            out["do_not_repeat_notice_without_mailbox_review"]=True
            out["prior_notice_attachment_observed"]=bool((review.get("archived_mail") or {}).get("exact_filing_attachment_observed") is True)
        if review.get("archived_filing_pair_document_matched") is True:
            position=archived.get("declared_position")
            if position in ("positive_payable","zero_final_payable","reported_credit"):
                out["archived_declared_position"]=position
            if review.get("archived_sct_context_matched") is True:
                out["archived_sct_context_matched"]=True
            elif review.get("archived_sct_context_conflict") is True:
                out["archived_sct_context_conflict"]=True
            # Priority matters: ambiguous evidence must be resolved before
            # any current status/draft check. These fixed labels are not a
            # declaration of a current liability, available credit or payment.
            if review.get("optional_document_review_conflict") is True or review.get("archived_sct_context_conflict") is True:
                follow="Revisar la documentación contradictoria; no repetir DDJJ, VEP ni avisos."
            elif archived.get("payment_document_matched") is True:
                follow="Cotejar imputación vigente y buzón por separado; no repetir el pago ni el aviso."
            elif position=="positive_payable":
                follow="Cotejar deuda, imputación y VEP vigente; no emitir otro volante."
            elif position in ("zero_final_payable","reported_credit"):
                follow="Cotejar saldos vigentes y buzón; el resultado histórico no acredita disponibilidad."
            else:
                follow="Revisar estado vigente, pago/imputación y buzón por separado."
            out["archived_next_review"]=follow
    if triage is not None:out.update(_triage_summary(triage))
    return out


# The operator handoff is a projection of the existing reviewed plan and
# current read-only results. It has no grant, persistence or source action.
_HANDOFF_ROLES={
    "unfiled_observation":None,"registration_review":"profile",
    "ventas_raw":"ventas_raw","compras_raw":"compras_raw",
    "source_ret":"source_ret","source_perc":"source_perc",
    "prior_filed_pair":"prior_history","prior_deduction_use_history":"prior_history",
    "current_balances_adjustments":"current_balances","native_document_facts":None,
    "drive_purchase_corroboration":None,
}
_EXACT_INVENTORY={
    "profile":{"reviewed_reference_only"},
    "ventas_raw":{"typed_inventory_review_only","empty_export_and_observation_review_only"},
    "compras_raw":{"typed_inventory_review_only","empty_export_and_observation_review_only"},
    "source_ret":{EMPTY_STATE,NONEMPTY_STATE},
    "source_perc":{EMPTY_STATE,NONEMPTY_STATE},
    "prior_history":{"historical_five_period_documentary_match"},
}


def _operator_handoff(plan,acquired,summary,*,today,structured_observation):
    """Fixed, non-authorizing requirements record; not a new fiscal manifest."""
    _need(type(today) is date and type(structured_observation) is bool and
          plan["disposition"]=="operator_plan_only" and acquired["disposition"]=="acquired_documentary_review_only"
          and summary["disposition"]=="HOLD" and summary["external_actions"]==0
          and summary.get("filing_observation") not in ("uncertain","already_filed_reported")
          and summary.get("do_not_repeat_filing") is not True)
    period=plan["period"];months=prior_periods(period)
    _need(period<today.strftime("%Y-%m") and plan["purchase_source_policy"] in ("official_only","drive"))
    roles=list(_HANDOFF_ROLES)
    if plan["purchase_source_policy"]=="official_only":roles.remove("drive_purchase_corroboration")
    _need([item["role"] for item in plan["steps"]]==roles)
    states=acquired["source_states"];requirements=[]
    for step in plan["steps"]:
        role=step["role"];source_role=_HANDOFF_ROLES[role]
        expected=months if role=="prior_deduction_use_history" else [months[-1]] if role=="prior_filed_pair" else [period]
        _need(list(step["periods"])==list(expected) and type(step["source"]) is str)
        status="review_required";action="review_exact_original_and_scope"
        if role=="unfiled_observation":
            status="documentary_review_only" if structured_observation else "legacy_observation"
            action="reconfirm_current_portal_status_before_any_operation" if structured_observation else "obtain_structured_exact_query_proof"
        elif role=="current_balances_adjustments":
            state=states.get(source_role)
            if state=="missing":status="missing";action="obtain_independent_balance_origin_and_uses_queries"
            elif state=="scoped_sct_queries_documentary_only":
                cover=summary.get("current_sct_documentary_query_coverage")
                _need(type(cover) is dict and set(cover)=={"balance_query","uses_query"})
                status="documentary_queries_only"
                action=("resolve_query_coverage_and_obtain_independent_monetary_movements"
                        if any(v!="complete_reviewed" for v in cover.values()) else "obtain_independent_monetary_movements")
            else:status="reference_only";action="obtain_structured_exact_balance_origin_and_uses_queries"
        elif role=="native_document_facts":
            if summary.get("technical_candidates_documentary_only") is True:
                status="candidate_classification_only";action="verify_computable_credit_and_independent_control"
            elif summary.get("exception_categories"):
                status="classification_exceptions";action="resolve_only_unverified_or_conflicting_treatments"
            elif summary["checkpoint"]=="technical_missing":
                status="missing";action="obtain_exact_reviewed_document_facts_and_recurrence"
            else:status="review_required";action="check_source_policy_facts_and_recurrence"
        elif role=="drive_purchase_corroboration":
            # A completed candidate under explicit Drive policy necessarily
            # passed its independently scoped documentary comparison.
            if summary.get("technical_candidates_documentary_only") is True:
                status="documentary_review_only";action="retain_exact_reviewed_crosscheck"
            else:status="review_required";action="verify_independent_drive_purchase_comparison"
        else:
            state=states.get(source_role)
            if state in _EXACT_INVENTORY[source_role]:
                status="documentary_review_only"
                action=("retain_accepted_history_and_verify_prior_use_separately" if source_role=="prior_history"
                        else "retain_exact_reviewed_original")
            elif state=="missing":status="missing";action="obtain_exact_original_and_review"
            elif state=="partial":status="partial";action="complete_exact_query_and_original_coverage"
            elif state=="no_rows_not_zero":status="no_rows_observed_without_original";action="obtain_original_if_available_never_assume_zero"
            elif state in ("captured_pin_only","source_inventory_only_owner_and_eligibility_unverified"):
                status="reference_only";action="obtain_structured_exact_query_proof"
            else:status="review_required";action="review_original_format_identity_and_scope"
        item=dict(role=role,source=step["source"],periods=list(expected),status=status,next_review=action)
        if role=="current_balances_adjustments" and status=="documentary_queries_only":
            item["query_coverage"]={k:cover[k] for k in ("balance_query","uses_query")}
        if role=="native_document_facts" and status=="classification_exceptions":
            item["exception_categories"]=dict(summary["exception_categories"])
        requirements.append(item)
    return dict(mode="DOCUMENTARY_OPERATOR_HANDOFF_ONLY",period=period,observed_on=today.isoformat(),
        review_freshness="same_local_day_capture_only_recheck_before_reuse",
        scope_state="reviewed_local_projection_not_live_authority",
        requirements=requirements,
        pending_documentary_roles=[item["role"] for item in requirements if item["status"] not in
                                   ("documentary_review_only","candidate_classification_only")],
        remaining_independent_controls=["current_authorized_live_scope","source_provenance_and_coverage",
            "computable_credit_and_independent_ledger_totals","deduction_eligibility_prior_use_and_non_overlap",
            "monetary_sct_balances_movements_and_adjustments","separate_fiscal_operation_authorization"],
        calculation="HOLD",query_authorized=False,download_authorized=False,filing_authorized=False,
        payment_authorized=False,writer_enabled=False,external_actions=0)


def _attach_operator_handoff(summary,*,case_dir,policy_dir,cap,scope_raw,plan_raw,acquired,today):
    """Only after final recheck, using exact plan bytes already scoped."""
    _need(cap["unfiled"]["status"]=="unfiled_observed" and cap["observed_on"]==today.isoformat()
          and _pin(scope_raw)==cap["scope_sha256"] and _pin(plan_raw)==cap["plan"]["sha256"])
    plan=review_acquisition_plan(case_dir,policy_dir,plan_raw,today=today)
    _need(plan["disposition"]=="operator_plan_only" and plan["period"]==cap["period"])
    owner=validate_cuit(read_unique_json(scope_raw)["cuit"])
    strict=bool(strict_evidence_pins(case_dir,cap,owner=owner,today=today))
    summary["operator_review_handoff"]=_operator_handoff(plan,acquired,summary,today=today,
        structured_observation=strict)
    return summary


def _selected_json(folder,name,*,limit):
    """Hash a single explicitly selected existing private JSON, never discover."""
    _need(folder is not None and type(name) is str and name.lower().endswith(".json"))
    raw=read_private(folder,name,limit=limit)
    ref=dict(name=name,sha256=_pin(raw))
    specimen(ref)
    return raw,ref


def review_one_card(case_dir, *, source_dir=None, policy_dir, history_dir=None,
                    drive_dir=None, archive_dir=None, today=None, capture_name=None,
                    recurrence_name=None,drive_manifest_name=None,archive_index_name=None,
                    capture_selection_name=None, expected_scope_sha256=None):
    """Review only explicitly supplied private evidence; no discovery or writer."""
    stage="packet";acquired=None;ignored=False;assembly=None;archive_assembly=None;selection_pin=None
    live_day=today is None
    try:
        today=datetime.now(TZ).date() if live_day else today
        _need(type(today) is date)
        assembled=capture_selection_name is not None
        explicit=capture_name is not None or assembled
        _need(not (assembled and capture_name is not None) and
              (explicit or all(x is None for x in (recurrence_name,drive_manifest_name,archive_index_name))))
        if explicit:
            # Only pin the exact artifacts the operator selected. Existing
            # inner references and approvals remain unchanged and validated.
            stage="scope"
            seed_scope=read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST)
            _need(expected_scope_sha256 is None or _pin(seed_scope)==expected_scope_sha256)
            stage="capture"
            if assembled:
                try:
                    assembly=assemble_selected_capture(case_dir,source_dir,policy_dir,capture_selection_name,
                        today=today,history_dir=history_dir,archive_selected=archive_index_name is not None)
                except AssemblyError as exc:
                    return _summary(str(exc))
                seed_cap=assembly.capture_bytes
                selection_pin=assembly.selection_ref["sha256"]
                ignored=assembly.preparation_ignored
            else:
                seed_cap,cap_ref=_selected_json(case_dir,capture_name,limit=MAX_CAPTURE)
            preliminary=read_unique_json(seed_cap)
            _need(preliminary["format"]==FORMAT_TYPED and preliminary["scope_sha256"]==_pin(seed_scope)
                  and preliminary["prepare_request"] is None)
            observed=preliminary["unfiled"]["status"]
            if observed=="unfiled_observed" and source_dir is None:
                return _summary("source_dir")
            acquired=review_acquired_intake(case_dir,source_dir or case_dir,policy_dir,seed_cap,today=today,
                history_dir=history_dir,_reserved_selection_pin=selection_pin)
            if assembly is not None:
                stage="input_recheck"
                assembly.recheck()
            status=acquired.get("reported_status")
            if acquired.get("disposition")!="acquired_documentary_review_only" and status not in ("already_filed","uncertain"):
                return _summary(acquired.get("stage"),acquired=acquired)
            # Never read preparation/archived sources before the exact
            # current closed-period observation and scope gate.
            if status=="uncertain":return _summary("uncertain",review={"filing_observation":"uncertain"})
            rec_ref=drive_ref=archive_ref=None
            if status=="already_filed":
                ignored=ignored or recurrence_name is not None or drive_manifest_name is not None
                if archive_index_name is not None:
                    stage="archive"
                    _need(archive_dir is not None)
                    _,archive_ref=_selected_json(case_dir,archive_index_name,limit=MAX_REQUEST)
            else:
                _need(observed=="unfiled_observed" and acquired.get("disposition")=="acquired_documentary_review_only")
                if archive_index_name is not None:return _summary("contradictory_archive",acquired=acquired)
                if recurrence_name is not None:
                    stage="recurrence"
                    _,rec_ref=_selected_json(source_dir,recurrence_name,limit=MAX_PACKET)
                    if drive_manifest_name is not None:
                        stage="drive"
                        _,drive_ref=_selected_json(drive_dir,drive_manifest_name,limit=MAX_MANIFEST)
            # The index is ephemeral. No pathname is inferred, no existing
            # index is overwritten or silently amended; nothing is printed.
            if assembled:
                # The real selection filename remains distinct from the
                # derived in-memory capture. Never fabricate a disk ref.
                packet_raw=_bytes(dict(format=ASSEMBLED_FORMAT,scope_sha256=_pin(seed_scope),
                    capture_selection=assembly.selection_ref,capture_sha256=_pin(seed_cap),
                    recurrence=rec_ref,drive=drive_ref,archive=archive_ref))
            else:
                packet_raw=_bytes(dict(format=FORMAT,scope_sha256=_pin(seed_scope),capture=cap_ref,
                    recurrence=rec_ref,drive=drive_ref,archive=archive_ref))
        else:
            packet_raw=read_private(case_dir,NAME,limit=MAX_REQUEST)
        stage="packet"
        packet=read_unique_json(packet_raw)
        common={"format","scope_sha256","recurrence","drive","archive"}
        _need(type(packet) is dict and set(packet)==common|({"capture_selection","capture_sha256"} if assembled else {"capture"})
              and packet["format"]==(ASSEMBLED_FORMAT if assembled else FORMAT))
        # Check even ignored references for malformed/duplicate role
        # declarations, but never read them on the already-filed branch.
        capture_role="capture_selection" if assembled else "capture"
        refs=[packet[k] for k in (capture_role,"recurrence","drive","archive") if packet[k] is not None]
        for spec in refs:specimen(spec)
        stage="scope"
        scope_raw=read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST)
        _need(packet["scope_sha256"]==_pin(scope_raw) and
              (expected_scope_sha256 is None or _pin(scope_raw)==expected_scope_sha256))
        extra_pins=(_pin(seed_cap),assembly.observation_evidence_pin) if assembled else ()
        top_pins={_pin(packet_raw),_pin(scope_raw),*extra_pins,*(x["sha256"] for x in refs)}
        _need(len(top_pins)==2+len(refs)+len(extra_pins) and len({x["name"].casefold() for x in refs})==len(refs))
        reader=_Pins((_pin(packet_raw),_pin(scope_raw),*extra_pins))
        stage="capture"
        if assembled:
            _need(packet["capture_sha256"]==_pin(seed_cap))
            reader.read(case_dir,packet["capture_selection"],limit=MAX_SELECTION,extension=".json")
            cap_raw=seed_cap
        else:
            cap_raw=reader.read(case_dir,packet["capture"],limit=MAX_CAPTURE,extension=".json")
        cap=read_unique_json(cap_raw)
        _need(cap["format"]==FORMAT_TYPED and cap["scope_sha256"]==_pin(scope_raw) and cap["prepare_request"] is None
              and not top_pins.intersection(_refs(cap)))
        # Scope and current observation are validated by existing acquisition
        # gate before reading any recurrence/Drive/archive manifests.
        if cap["unfiled"]["status"]=="unfiled_observed" and source_dir is None:
            stage="source_dir"
            # No invented source folder or claim of successful observation.
            return _summary(stage)
        if explicit:
            # The current gate was reviewed on these same exact bytes.
            # Re-read against pinned bytes; lifecycle/final validators
            # still revalidate the underlying documents.
            _need(scope_raw==seed_scope and cap_raw==seed_cap)
        else:
            acquired=review_acquired_intake(case_dir,source_dir or case_dir,policy_dir,cap_raw,today=today,history_dir=history_dir)
        status=acquired.get("reported_status")
        if acquired.get("disposition")!="acquired_documentary_review_only" and status not in ("already_filed","uncertain"):
            return _summary(acquired.get("stage"),acquired=acquired)
        # Files reserved by all declared capture roles and policy cannot be
        # re-used as the outer recurrence/Drive/archive manifests.
        plan_raw=read_private(case_dir,cap["plan"]["name"],limit=MAX_REQUEST)
        plan=read_unique_json(plan_raw)
        _need(_pin(plan_raw)==cap["plan"]["sha256"] and plan["policy_sha256"] not in top_pins)
        def recheck_current():
            reader.recheck()
            _need((explicit or read_private(case_dir,NAME,limit=MAX_REQUEST)==packet_raw)
                  and read_private(case_dir,SCOPE_NAME,limit=MAX_REQUEST)==scope_raw
                  and read_private(case_dir,cap["plan"]["name"],limit=MAX_REQUEST)==plan_raw
                  and review_acquired_intake(case_dir,source_dir or case_dir,policy_dir,cap_raw,today=today,
                      history_dir=history_dir,_reserved_selection_pin=selection_pin)==acquired)
            if assembly is not None:assembly.recheck()
            # A real CLI execution cannot retain a same-day handoff after
            # midnight in Argentina; injected dates are for local fixtures.
            _need(not live_day or datetime.now(TZ).date()==today)
        tech=rec=drive=None;arch=None
        if status=="uncertain":return _summary("uncertain",review={"filing_observation":"uncertain"})
        if status=="already_filed":
            ignored=ignored or packet["recurrence"] is not None or packet["drive"] is not None
            if packet["archive"] is not None:
                stage="archive"
                _need(archive_dir is not None)
                ar=reader.read(case_dir,packet["archive"],limit=MAX_REQUEST,extension=".json")
                arch=read_unique_json(ar)
                if type(arch) is dict and arch.get("format")==ARCHIVE_SELECTION:
                    archive_assembly=assemble_archive_selection(archive_dir,ar,scope_sha256=_pin(scope_raw),
                        today=today,reported_status=status,reserved_pins=top_pins|set(_refs(cap))|{plan["policy_sha256"]})
                    arch=archive_assembly.index
                _need(not top_pins.intersection(_refs(arch)) and arch["scope_sha256"]==_pin(scope_raw))
        else:
            if packet["archive"] is not None:return _summary("contradictory_archive",acquired=acquired)
            if packet["recurrence"] is None:
                stage="input_recheck"
                summary=_summary("technical_missing",acquired=acquired)
                _attach_operator_handoff(summary,case_dir=case_dir,policy_dir=policy_dir,cap=cap,
                    scope_raw=scope_raw,plan_raw=plan_raw,acquired=acquired,today=today)
                recheck_current()
                return summary
            stage="recurrence"
            rec=reader.read(source_dir,packet["recurrence"],limit=MAX_PACKET,extension=".json")
            rec_obj=read_unique_json(rec)
            _need(not top_pins.intersection(_refs(rec_obj)))
            if packet["drive"] is not None:
                stage="drive"
                _need(drive_dir is not None)
                drive=reader.read(drive_dir,packet["drive"],limit=MAX_MANIFEST,extension=".json")
                _need(not top_pins.intersection(_refs(read_unique_json(drive))))
            tech=_bytes(dict(format=TECHNICAL,capture_sha256=_pin(cap_raw),recurrence_sha256=_pin(rec),
                            drive_manifest_sha256=None if drive is None else _pin(drive)))
        stage="lifecycle_manifest"
        lifecycle=_bytes(dict(format=LIFECYCLE,capture_sha256=_pin(cap_raw),scope_sha256=_pin(scope_raw),
                              technical_sha256=None if tech is None else _pin(tech),archive=arch))
        reviewed=review_documentary_lifecycle(case_dir,source_dir or case_dir,policy_dir,lifecycle,cap_raw,
            today=today,technical_request_bytes=tech,recurrence_bytes=rec,history_dir=history_dir,
            drive_manifest_bytes=drive,drive_source_dir=drive_dir if drive is not None else None,
            archive_dir=archive_dir if arch is not None else None,_reserved_selection_pin=selection_pin)
        triage=None
        if (cap["unfiled"]["status"]=="unfiled_observed" and acquired.get("disposition")=="acquired_documentary_review_only"
                and reviewed.get("filing_observation")=="unfiled_observed"
                and reviewed.get("technical_disposition")=="complete_technical_candidates_only"):
            # Avoid re-running expensive exact validators when a known
            # prerequisite is absent. No absence is treated as a zero.
            if cap["prior_history"] is None or history_dir is None:
                triage={"stage":"accepted_prior_history"}
            elif any(cap["deductions"][r] is None or cap["deductions"][r]["coverage"]!="complete"
                     for r in ("source_ret","source_perc")):
                triage={"stage":"current_deduction_queries"}
            elif cap["current_balances"] is None:
                triage={"stage":"current_sct_queries"}
            else:
                stage="current_triage"
                triage_request=_bytes(dict(format=TRIAGE,technical_request_sha256=_pin(tech),
                    capture_sha256=_pin(cap_raw),recurrence_sha256=_pin(rec)))
                # The existing validator deliberately revalidates the
                # technical candidate and final pins; no cached output is trusted.
                triage=review_current_triage(case_dir,source_dir,policy_dir,history_dir,triage_request,
                    tech,cap_raw,rec,today=today,drive_manifest_bytes=drive,
                    drive_source_dir=drive_dir if drive is not None else None,
                    _reserved_outer_pins=(_pin(packet_raw),_pin(lifecycle))+(() if selection_pin is None else (selection_pin,)))
                if triage.get("stage") in ("technical_candidate","final_recheck"):
                    stage="input_recheck"
                    _need(False)
        stage="input_recheck"
        checkpoint=reviewed["stage"]
        if checkpoint=="technical_preparation":
            checkpoint="technical_complete" if reviewed.get("technical_disposition")=="complete_technical_candidates_only" else reviewed.get("technical_stage")
        if checkpoint=="current_observation":checkpoint=reviewed.get("observation_stage",checkpoint)
        summary=_summary(checkpoint,review=reviewed,acquired=acquired,ignored_preparation=ignored,triage=triage)
        if cap["unfiled"]["status"]=="unfiled_observed" and reviewed.get("filing_observation")=="unfiled_observed":
            _attach_operator_handoff(summary,case_dir=case_dir,policy_dir=policy_dir,cap=cap,
                scope_raw=scope_raw,plan_raw=plan_raw,acquired=acquired,today=today)
        recheck_current()
        if archive_assembly is not None:archive_assembly.recheck()
        return summary
    except Exception:
        # No exception string, pathname, hashes or caller-controllable text.
        return _summary(stage,acquired=acquired if stage!="input_recheck" else None,ignored_preparation=ignored)


class _PrivateParser(argparse.ArgumentParser):
    def error(self,message):
        self.exit(2,"Argumentos no válidos. Consulte --help.\n")


class _Discard:
    """Only the fixed summary is printed, even if a PDF reader emits warnings."""
    def write(self,value):return len(value)
    def flush(self):pass


def main(argv=None):
    parser=_PrivateParser(description=__doc__)
    parser.add_argument("--private-case-dir",required=True,type=Path)
    parser.add_argument("--drive-policy-dir",required=True,type=Path)
    parser.add_argument("--source-dir",type=Path)
    parser.add_argument("--history-dir",type=Path)
    parser.add_argument("--drive-capture-dir",type=Path)
    parser.add_argument("--archive-dir",type=Path)
    capture_group=parser.add_mutually_exclusive_group()
    capture_group.add_argument("--capture-name",help="Use exact existing V2 capture basename; build one-card index only in memory")
    capture_group.add_argument("--capture-selection-name",help="Use exact private reviewed-file selection; assemble V2 and outer index in memory")
    parser.add_argument("--recurrence-name",help="Exact approved recurrence JSON basename in --source-dir")
    parser.add_argument("--drive-manifest-name",help="Exact approved Drive capture manifest basename in --drive-capture-dir")
    parser.add_argument("--archive-index-name",help="Exact approved archive index or reviewed archive selection basename in --private-case-dir")
    a=parser.parse_args(argv)
    if a.capture_name is None and a.capture_selection_name is None and any(x is not None for x in (a.recurrence_name,a.drive_manifest_name,a.archive_index_name)):
        parser.error("explicit_capture_required")
    sink=_Discard()
    previous_logging_level=logging.root.manager.disable
    try:
        # In the command process only. Dependency diagnostics may contain
        # fragments of malformed private inputs; never echo them to a log.
        logging.disable(logging.CRITICAL)
        with redirect_stdout(sink),redirect_stderr(sink):
            output=review_one_card(a.private_case_dir,policy_dir=a.drive_policy_dir,source_dir=a.source_dir,
                history_dir=a.history_dir,drive_dir=a.drive_capture_dir,archive_dir=a.archive_dir,
                capture_name=a.capture_name,recurrence_name=a.recurrence_name,
                drive_manifest_name=a.drive_manifest_name,archive_index_name=a.archive_index_name,
                capture_selection_name=a.capture_selection_name)
    finally:
        logging.disable(previous_logging_level)
    print(json.dumps(output,ensure_ascii=False,sort_keys=True))
    # Even a completed documentary checkpoint is still a fiscal HOLD.
    return 2


if __name__=="__main__":
    sys.exit(main())
