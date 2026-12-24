"""One pre-pinned fiscal docket in a loopback-only AM Hub session."""
from datetime import datetime
from html import escape
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from am_hub_fiscal_case_view import Evidence, dossier
from am_hub_fiscal_dispatch import ART
from am_hub_fiscal_supervised_intake import inspect_with_documents, private_case


ROUTES = {
    ("IVA", "NACIONAL"): ("IVA · F.2051", "iva"),
    ("IIBB", "BUENOS AIRES"): ("IIBB ARBA · R-606M", "iibb-arba"),
    ("IIBB", "COMARB"): ("IIBB Convenio · CM03", "iibb-cm03"),
}


def _iibb_enabled():
    return os.getenv("AMHUB_FISCAL_LOCAL_IIBB_REVIEW") == "1"


def _route(scope):
    if scope not in ROUTES or (scope[0] == "IIBB" and not _iibb_enabled()):
        raise ValueError("Ruta no habilitada para la revisión local.")
    return ROUTES[scope]


def enabled(st):
    state = st.session_state
    # For the new opt-in IIBB mode also require the real authenticated
    # session shape, not a stale role label surviving a lost login.
    authenticated = (state.get("logged_in") is True and state.get("auth") is True
                     and bool(state.get("username")))
    return (state.get("role") == "admin_general"
            and (not _iibb_enabled() or authenticated)
            and st.get_option("server.address") == "127.0.0.1"
            and bool(os.getenv("AMHUB_FISCAL_LOCAL_CASE_DIR")))


def snapshot(directory, as_of, *, fixture=False):
    return _case_documents(directory, as_of, fixture=fixture)[0]


def _case_documents(directory, as_of, *, fixture=False):
    case = private_case(directory, fixture=fixture)
    _route(case.route)
    receipt, documents = inspect_with_documents(case, directory, detail="ddjj.pdf", receipt="acuse.pdf")
    if private_case(directory, fixture=fixture) != case:
        raise ValueError("El alcance cambió durante la comprobación.")
    result = dossier(case, [Evidence(case, "receipt", receipt)], as_of=as_of)
    # Do not export account or card identifiers, raw amounts or receipt numbers.
    result.pop("card")
    result.update(scope_sha256=sha256(json.dumps([
        case.card,case.cuit,case.period,case.reference,case.sequence,case.agenda_revision
    ], separators=(",",":")).encode()).hexdigest(), review_date=as_of.isoformat(),
        document_sha256=dict(zip(("ddjj","acuse"),receipt["document_sha256"])),
        totals_correlated=receipt["totals_correlated"], preparation=receipt["state"],
        reported_balance=receipt["reported_balance"])
    if case.route[0] == "IIBB":
        # The matched declaration is not acceptance of a separate data
        # import, nor evidence of imputation or a payment instrument.
        result["import_acceptance"] = "not_verified"
    return result, documents


def package(result, documents):
    """Review-only archive from the exact bytes that passed the pinned checks."""
    _, suffix = _route((result["tax"], result["jurisdiction"]))
    if (result["preparation"] != "review_notice" or result["filing"] != "document_match"
            or not result["totals_correlated"] or set(documents) != {"detail","receipt"}
            or result.get("new_draft_allowed") is not False or result.get("new_vep_allowed") is not False
            or (result["tax"] == "IIBB" and result.get("import_acceptance") != "not_verified")):
        return None, None
    files = {"ddjj.pdf":documents["detail"], "acuse.pdf":documents["receipt"]}
    if any(sha256(data).hexdigest() != result["document_sha256"].get(name.removesuffix(".pdf"))
           for name,data in files.items()):
        raise ValueError("Los respaldos ya no coinciden con la revisión.")
    # Payable cases need independent, fresh VEP/payment evidence. Even a credit
    # is an internal preview only: no recipient, .eml, payment link or connector.
    preview = None
    if result.get("notice") == "sent_verified":
        preview_gate = "blocked_already_sent"
    elif result["tax"] == "IIBB":
        # Explicitly forbid any notice preview for these newly supported
        # routes. A matched CM03/R-606M alone cannot authorize one.
        preview_gate = "blocked_iibb_document_review_only"
    else:
        preview_gate = "blocked_pending_vep_payment_review"
    if (result["tax"] == "IVA" and preview_gate != "blocked_already_sent"
            and result["reported_balance"] == "Saldo a favor informado"):
        preview = ("<!doctype html><html lang='es'><meta charset='utf-8'><title>Vista previa interna</title>"
                   "<h1>Vista previa interna · no enviar</h1>"
                   "<p>Destinatario: no asignado ni verificado.</p>"
                   f"<p>Asunto sugerido: DDJJ IVA {escape(result['period'])}</p>"
                   "<p>Adjuntamos la declaración y el acuse de IVA del período indicado. "
                   "La declaración informa saldo a favor.</p>"
                   "<p>Adjuntos: F.2051 y acuse. Esta vista no acredita pago ni envío.</p></html>")
        files["vista-previa.html"] = preview.encode()
        preview_gate = "internal_only"
    metadata = dict(result, notice_preview=preview_gate, existing_notice=result["notice"],
                    zoho_draft_created=False)
    files[f"revision-{suffix}.json"] = json.dumps(metadata,ensure_ascii=False,sort_keys=True,indent=2).encode()
    out = BytesIO()
    with ZipFile(out,"w") as archive:
        for name,data in files.items():
            member = ZipInfo(name)
            member.external_attr = 0o600 << 16
            archive.writestr(member,data,compress_type=ZIP_DEFLATED)
    return out.getvalue(), preview


def render(st, *, fixture=False):
    if not enabled(st):
        st.error("Expediente local reservado a administración en la Mac.")
        return
    directory = Path(os.environ["AMHUB_FISCAL_LOCAL_CASE_DIR"])
    st.subheader("Revisar un expediente fiscal archivado" if _iibb_enabled() else "Revisar un expediente IVA archivado")
    st.caption("Solo esta Mac. La tarjeta fija el alcance. No se cargan archivos al portal ni se modifican registros.")
    label = ("Cotejar DDJJ y acuse de la tarjeta seleccionada" if _iibb_enabled()
             else "Cotejar F.2051 y acuse de la tarjeta seleccionada")
    if not st.checkbox(label):
        return
    try:
        # Recompute on every review/download rerun; do not cache any PDF bytes.
        result, documents = _case_documents(directory, datetime.now(ART).date(), fixture=fixture)
        archive, preview = package(result, documents)
        title, suffix = _route((result["tax"], result["jurisdiction"]))
    except Exception:
        st.error("No se pudo cotejar el expediente. Revisá alcance, fecha y los dos PDF privados.")
        return
    st.caption(f"{title} · {result['period']} · vencimiento legal {result['legal_due']}")
    st.write("Presentación: " + ("Par documental conciliado" if result["filing"] == "document_match"
                                else "No acreditada"))
    st.write("Totales: " + ("Conciliados" if result["totals_correlated"] else "Requieren revisión"))
    st.write("VEP y pago: no verificados en este paso.")
    if result["tax"] == "IIBB":
        st.write("Aceptación de importación de datos: no verificada.")
    st.info(result["next_step"])
    if archive is None:
        st.warning("Expediente bloqueado para entrega. Corregí el alcance o los respaldos.")
        return
    st.caption("Guardá el ZIP en la carpeta privada del expediente: contiene los PDF originales.")
    if preview:
        st.caption(f"Asunto sugerido: DDJJ IVA {result['period']}")
        st.write("Adjuntamos la declaración y el acuse de IVA del período indicado. La declaración informa saldo a favor.")
        st.info("Vista interna sin destinatario. Antes de preparar un aviso, verificá que no se haya enviado o guardado otro.")
    elif result["tax"] == "IIBB":
        st.warning("Revisión documental IIBB. No se habilita un aviso ni un borrador de correo.")
    else:
        st.warning("Vista de aviso bloqueada: falta cotejar el VEP y el pago. Solo se habilita la documentación.")
    st.download_button("Descargar expediente privado", archive, f"expediente-{suffix}-revision.zip", "application/zip")


def notice_review_enabled(st):
    state = st.session_state
    return (os.getenv("AMHUB_FISCAL_LOCAL_NOTICE_REVIEW") == "1"
            and state.get("role") == "admin_general" and state.get("logged_in") is True
            and state.get("auth") is True and bool(state.get("username"))
            and st.get_option("server.address") == "127.0.0.1"
            and bool(os.getenv("AMHUB_FISCAL_LOCAL_CASE_DIR")))


def render_notice_review(st, *, fixture=False):
    """Only a private loopback review of one pre-pinned folder, no live writes."""
    if not notice_review_enabled(st):
        st.error("Vista de aviso reservada a una revisión local autenticada.")
        return
    from am_hub_fiscal_reviewed_notice import private_archive, review

    st.subheader("Revisar aviso por expediente fiscal archivado")
    st.caption("Un único expediente en esta Mac. No consulta portales ni Zoho, no crea borradores, no envía.")
    if not st.checkbox("Revisar la documentación y el alcance de destinatario archivados"):
        return
    try:
        result, packet = review(Path(os.environ["AMHUB_FISCAL_LOCAL_CASE_DIR"]),
                                now=datetime.now(ART),fixture=fixture)
        data = private_archive(result,packet) if packet is not None else None
    except Exception:
        st.error("Revisión no verificable. Cotejá los respaldos y el mismo alcance privado.")
        return
    st.json(result)
    if data is None:
        st.warning("Aviso bloqueado. No generar otro documento ni borrador.")
        return
    st.caption("El ZIP contiene datos fiscales privados y el destinatario previsto; guardalo solo en la carpeta privada autorizada.")
    st.write("Destinatario previsto: " + packet.scope.email)
    st.write("Asunto sugerido: " + packet.subject)
    st.info("Vista sin firma ni autorización de correo. Revisar por separado el buzón o escritor según el estado.")
    st.download_button("Descargar revisión privada · no enviar",data,"revision-aviso-privado.zip","application/zip")
