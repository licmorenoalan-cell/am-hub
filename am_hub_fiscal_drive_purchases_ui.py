"""Admin-only loopback view for an exact private documentary packet."""
import os
from pathlib import Path

from am_hub_fiscal_drive_purchases import MAX_MANIFEST, review_packet
from am_hub_fiscal_iva_historical_replay import read_private

MANIFEST_NAME="revision-compras-drive.json"
REASONS={
    "duplicate_arca_identity":"Identidad duplicada en ARCA",
    "conflicting_drive_copies":"Copias de Drive contradictorias",
    "drive_only":"Comprobante Drive sin coincidencia ARCA",
    "drive_not_corroborated":"Drive sin corroboración; captura ARCA parcial",
    "capture_cutoff_mismatch":"Fechas de captura distintas",
    "arca_coverage_not_independent_or_partial":"Captura ARCA parcial o sin independencia",
    "drive_coverage_partial":"Cobertura de original Drive incompleta",
    "receiver_not_verified":"Receptor no verificado",
    "foreign_currency_basis_requires_review":"Moneda extranjera: revisar base y cotización",
    "identity_amount_conflict":"Diferencia de identidad, fecha o importe",
    "arca_components_unreconciled":"Componentes de la exportación sin conciliar",
    "component_conflict_or_unverified":"Componentes distintos o no verificados",
    "listing_not_original":"Listado, no es el documento original",
    "qr_invalid_or_outside_scope":"QR inválido o fuera del alcance",
    "multiple_qr_review_coverage":"Varios QR: verificar cobertura del archivo",
    "qr_vs_printed_fields_conflict":"QR y texto impreso contradictorios",
    "qr_decoder_unavailable":"Lector de QR de imagen no disponible",
    "native_text_unverified":"Texto del respaldo sin extracción completa",
    "qr_only_components_unverified":"QR sin desglose de impuestos",
    "unreadable_or_unsupported_document":"Respaldo ilegible o formato no soportado",
    "arca_copy_not_independent":"Copia de exportación en Drive, no independiente",
    "enumerated_files_not_captured":"No se obtuvieron todos los archivos enumerados",
}


def enabled(st):
    state=st.session_state
    return (os.getenv("AMHUB_FISCAL_LOCAL_DRIVE_REVIEW")=="1"
            and state.get("logged_in") is True and state.get("auth") is True
            and state.get("role")=="admin_general" and bool(state.get("username"))
            and st.get_option("server.address")=="127.0.0.1"
            and bool(os.getenv("AMHUB_FISCAL_LOCAL_DRIVE_DIR"))
            and bool(os.getenv("AMHUB_FISCAL_LOCAL_DRIVE_SOURCE_DIR")))


def render(st):
    if not enabled(st):
        st.error("Cotejo reservado a administración autenticada en el equipo local.")
        return
    st.subheader("Compras · cotejo documental ARCA y Drive")
    st.caption("Revisión privada de archivos ya capturados. No conecta Google Drive ni ARCA, no autoriza créditos fiscales ni presentaciones.")
    if not st.checkbox("Cotejar el expediente de compras del período cerrado"):
        return
    try:
        private=Path(os.environ["AMHUB_FISCAL_LOCAL_DRIVE_DIR"])
        source=Path(os.environ["AMHUB_FISCAL_LOCAL_DRIVE_SOURCE_DIR"])
        manifest=read_private(private,MANIFEST_NAME,limit=MAX_MANIFEST)
        registry=os.getenv("AMHUB_FISCAL_LOCAL_DRIVE_POLICY_DIR")
        result=review_packet(private,source,manifest,policy_dir=Path(registry) if registry else None)
    except Exception:
        st.error("Expediente privado de compras no verificable.")
        return
    if result["disposition"]=="confirm_client_source_policy":
        st.warning("Confirmar si este cliente requiere cotejo con Drive. No se supone que no lo requiere.")
    elif result["disposition"]=="drive_not_required_explicit":
        st.info("La política del cliente confirma expresamente fuentes oficiales sin cotejo adicional de Drive.")
    elif result["disposition"] in ("missing_source_capture","source_or_scope_unverified"):
        st.warning("Falta un respaldo o el alcance no es verificable. No se realizó el cotejo.")
    else:
        st.write(f'Coincidencias documentales: {result["matched_documentary"]}')
        st.write(f'Registros ARCA distintos: {result["unique_arca"]} · Candidatos Drive distintos: {result["unique_drive_candidates"]}')
        st.write(f'Compras oficiales sin copia Drive (normales): {result["counts"].get("arca_only_official",0)}')
        if result["exceptions"]:
            st.warning("Solo estas diferencias y respaldos incompletos requieren revisión documental.")
            st.dataframe([{"Motivo":REASONS.get(issue["reason"],"Respaldo a revisar"),
                           "Campos":", ".join(issue["fields"]) or "—",
                           "Respaldos SHA / página o fila":", ".join(f'{r["sha256"][:16]}…/{r["slot"]}' for r in issue["refs"])}
                          for issue in result["exceptions"]],hide_index=True)
        st.caption("Los códigos QR corroboran exclusivamente los datos que contienen, no la validez del comprobante ni el crédito fiscal.")
    # Hash+slot and reason codes allow tracing to local manifest without
    # leaking invoice identifiers, names, balances, or raw source text.
    with st.expander("Detalle de evidencia privada (hash y referencia)"):
        st.json(result)
