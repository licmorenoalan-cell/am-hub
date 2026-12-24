"""Opt-in synthetic closing review inside the existing batch pilot."""
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from am_hub_fiscal_coordinated_closure import AT, OPTIONS, approval, demo, rehearse, review
from am_hub_fiscal_dispatch import Queue
from am_hub_fiscal_draft_pipeline import FixtureMailbox
from am_hub_zoho_drafts import ZohoDraftError

STATE = "fiscal_coordinated_closure_review"


def enabled(st):
    return (st.session_state.get("role") == "admin_general"
            and os.getenv("AMHUB_FISCAL_BATCH_PREVIEW") == "1"
            and os.getenv("AMHUB_FISCAL_COORDINATED_CLOSURE_PREVIEW") == "1")


def render(st):
    if not enabled(st):
        st.session_state.pop(STATE,None)
        return
    st.subheader("Cierre fiscal coordinado · simulación")
    st.warning("EXCLUSIVAMENTE FICTICIO. Los permisos, acuses, importes, VEP y QR son datos de ensayo; "
               "no son comprobantes oficiales ni operaciones reales.")
    st.caption("Una revisión por corte, con un lote separado por cliente. No se consulta ningún portal o "
               "buzón, no se modifican tarjetas, no se presentan DDJJ, no se emiten VEP ni se realiza pago o envío.")
    scenario = st.selectbox("Escenario de cierre ficticio",OPTIONS)
    configs, source, checks = demo(scenario)
    result = review(configs,source,checks)
    st.caption(f"Corte de prueba: {result['as_of']:%d/%m/%Y} · 4 fichas ficticias, 6 obligaciones")
    st.dataframe([{"Cliente ficticio":g["client"],"Tarjeta":i["card"],"Impuesto":i["tax"],
                   "Jurisdicción":i["jurisdiction"],"Período":i["period"],"Vencimiento legal":i["legal_due"],
                   "Fuente":i["source"],"Permiso":i["read"],"Presentación":i["filing"],
                   "Resultado fiscal":i["balance"],"VEP":i["vep"],"Pago":i["payment"],"Aviso":i["notice"],
                   "Revisión":i["blocker"] or g["blocker"] or "Lista para revisión ficticia"}
                  for g in result["groups"] for i in g["items"]],hide_index=True)
    st.dataframe([{"Cliente ficticio":g["client"],"Estado del lote":"Completo para revisar" if g["ready"]
                   else g["blocker"],"Obligaciones":len(g["items"]),
                   "Adjuntos":len(g["batch"]["files"]) if g["ready"] else 0}
                  for g in result["groups"]],hide_index=True)
    ready = [g["client"] for g in result["groups"] if g["ready"]]
    selected = st.multiselect("Clientes completos que querés incluir en el ensayo",ready,default=[])
    if not selected:
        st.session_state.pop(STATE,None)
        st.info("Seleccioná explícitamente los clientes completos. Los lotes bloqueados quedan visibles "
                "para revisar: no se omiten tarjetas automáticamente.")
        return
    try:
        revision = approval(result,selected)
    except ValueError:
        st.session_state.pop(STATE,None)
        st.warning("La selección cambió. Revisala nuevamente.")
        return
    previous = st.session_state.get(STATE)
    if previous and previous["revision"] != revision:
        st.session_state.pop(STATE,None)
        previous = None
        st.warning("Cambió la evidencia, el alcance o la selección; la revisión anterior perdió validez.")
    for group in result["groups"]:
        if group["client"] not in selected:
            continue
        with st.expander(f"Borrador ficticio de {group['client']} · no enviar"):
            fields = group["batch"]["fields"]
            st.caption(f"Destinatario exclusivamente ficticio: {fields['email']}")
            st.dataframe([{k:v for k,v in notice.items() if k in
                           ("impuesto","periodo","resultado","monto","vencimiento","numero_vep")}
                          for notice in fields["avisos"]],hide_index=True)
            st.caption("Adjuntos ficticios y huellas de la revisión:")
            st.dataframe([{"Documento":name,"SHA-256":sha256(raw).hexdigest()}
                          for name,raw in group["batch"]["files"]],hide_index=True)
    if st.button("Congelar revisión coordinada de prueba",disabled=bool(previous)):
        previous = {"revision":revision}
        st.session_state[STATE]=previous
    if not previous:
        return
    st.caption("Huella de la selección en prueba: " + revision[:12] + " · no es una autorización real.")
    if previous.get("result"):
        st.dataframe(previous["result"],hide_index=True)
        return
    lose = st.checkbox("Simular respuesta incierta para el primer lote")
    if st.button("Ensayar guardado y relectura por cliente sin envío"):
        with TemporaryDirectory(prefix="amhub-coordinated-closure-fixture-") as directory:
            p=Path(directory).resolve()
            q, box = Queue(p), FixtureMailbox()
            if lose:
                save = box.create_draft
                attempts = []
                def lose_once(fields, documents):
                    value = save(fields,documents)
                    attempts.append(True)
                    if len(attempts)==1:
                        raise ZohoDraftError("Pérdida de respuesta de prueba.")
                    return value
                box.create_draft=lose_once
            first=rehearse(q,box,configs,source,checks,selected,revision)
            count=len(box.drafts)
            again=rehearse(Queue(p),box,configs,source,checks,selected,revision)
            if count!=len(box.drafts) or count!=len(selected):
                st.error("El ensayo no pudo demostrar un único guardado por cliente; detener.")
                return
        rows=[{"Cliente ficticio":name,"Primer intento":state,"Reapertura":again[name]}
              for name,state in first.items()]
        st.session_state[STATE]=dict(previous,result=rows)
        st.info(f"{count} borradores ficticios separados; misma cantidad tras reabrir. Envíos reales: 0.")
        st.dataframe(rows,hide_index=True)
