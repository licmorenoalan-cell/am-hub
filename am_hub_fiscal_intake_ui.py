"""One pre-pinned F2051 case in a loopback-only AM Hub session."""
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


def enabled(st):
    return (st.session_state.get("role") == "admin_general"
            and st.get_option("server.address") == "127.0.0.1"
            and bool(os.getenv("AMHUB_FISCAL_LOCAL_CASE_DIR")))


def snapshot(directory, as_of, *, fixture=False):
    return _case_documents(directory, as_of, fixture=fixture)[0]


def _case_documents(directory, as_of, *, fixture=False):
    case = private_case(directory, fixture=fixture)
    if case.route != ("IVA", "NACIONAL"):
        raise ValueError("Esta pantalla admite exclusivamente IVA F.2051.")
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
    return result, documents


def package(result, documents):
    """Review-only archive from the exact bytes that passed the pinned checks."""
    if (result["preparation"] != "review_notice" or result["filing"] != "document_match"
            or not result["totals_correlated"] or set(documents) != {"detail","receipt"}):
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
    else:
        preview_gate = "blocked_pending_vep_payment_review"
    if preview_gate != "blocked_already_sent" and result["reported_balance"] == "Saldo a favor informado":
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
    files["revision-iva.json"] = json.dumps(metadata,ensure_ascii=False,sort_keys=True,indent=2).encode()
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
    st.subheader("Revisar un expediente IVA archivado")
    st.caption("Solo esta Mac. La tarjeta fija el alcance. No se cargan archivos al portal ni se modifican registros.")
    if not st.checkbox("Cotejar F.2051 y acuse de la tarjeta seleccionada"):
        return
    try:
        # Recompute on every review/download rerun; do not cache any PDF bytes.
        result, documents = _case_documents(directory, datetime.now(ART).date(), fixture=fixture)
        archive, preview = package(result, documents)
    except Exception:
        st.error("No se pudo cotejar el expediente. Revisá alcance, fecha y los dos PDF privados.")
        return
    st.caption(f"IVA · {result['period']} · vencimiento legal {result['legal_due']}")
    st.write("Presentación: " + ("Par documental conciliado" if result["filing"] == "document_match"
                                else "No acreditada"))
    st.write("Totales: " + ("Conciliados" if result["totals_correlated"] else "Requieren revisión"))
    st.write("VEP y pago: no verificados en este paso.")
    st.info(result["next_step"])
    if result["preparation"] != "review_notice":
        st.warning("Expediente bloqueado para entrega. Corregí el alcance o los respaldos.")
        return
    st.caption("Guardá el ZIP en la carpeta privada del expediente: contiene los PDF originales.")
    if preview:
        st.caption(f"Asunto sugerido: DDJJ IVA {result['period']}")
        st.write("Adjuntamos la declaración y el acuse de IVA del período indicado. La declaración informa saldo a favor.")
        st.info("Vista interna sin destinatario. Antes de preparar un aviso, verificá que no se haya enviado o guardado otro.")
    else:
        st.warning("Vista de aviso bloqueada: falta cotejar el VEP y el pago. Solo se habilita la documentación.")
    st.download_button("Descargar expediente privado", archive, "expediente-iva-revision.zip", "application/zip")
