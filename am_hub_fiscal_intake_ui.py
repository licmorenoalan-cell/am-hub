"""One pre-pinned F2051 case in a loopback-only AM Hub session."""
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path

from am_hub_fiscal_case_view import Evidence, dossier
from am_hub_fiscal_dispatch import ART
from am_hub_fiscal_supervised_intake import inspect, private_case


def enabled(st):
    return (st.session_state.get("role") == "admin_general"
            and st.get_option("server.address") == "127.0.0.1"
            and bool(os.getenv("AMHUB_FISCAL_LOCAL_CASE_DIR")))


def snapshot(directory, as_of, *, fixture=False):
    case = private_case(directory, fixture=fixture)
    if case.route != ("IVA", "NACIONAL"):
        raise ValueError("Esta pantalla admite exclusivamente IVA F.2051.")
    receipt = inspect(case, directory, detail="ddjj.pdf", receipt="acuse.pdf")
    if private_case(directory, fixture=fixture) != case:
        raise ValueError("El alcance cambió durante la comprobación.")
    result = dossier(case, [Evidence(case, "receipt", receipt)], as_of=as_of)
    # Do not export account or card identifiers, raw amounts or receipt numbers.
    result.pop("card")
    result.update(scope_sha256=sha256(json.dumps([
        case.card,case.cuit,case.period,case.reference,case.sequence,case.agenda_revision
    ], separators=(",",":")).encode()).hexdigest(), review_date=as_of.isoformat(),
        document_sha256=dict(zip(("ddjj","acuse"),receipt["document_sha256"])),
        totals_correlated=receipt["totals_correlated"], preparation=receipt["state"])
    return result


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
        result = snapshot(directory, datetime.now(ART).date(), fixture=fixture)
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
    st.caption("Guardá el resultado en la carpeta privada del expediente. Es una revisión, no autoriza un trámite ni un borrador.")
    st.download_button("Guardar comprobación de revisión", json.dumps(result, ensure_ascii=False, indent=2),
                       "revision-iva.json", "application/json")
