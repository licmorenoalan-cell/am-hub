"""Admin pilot rendering; only built-in cards and synthetic in-memory mail."""
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from am_hub_fiscal_batch_fixture import Member, dispatch, preview, stage
from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import Evidence, FixtureMailbox, Scope, obligation_id, source_documents
from am_hub_payment_notice import body_html


STATE = "fiscal_batch_fixture_review"
DAY = date(2026, 12, 17)
OPTIONS = ("Evidencia completa", "Falta el acuse CM03", "Acuse IVA corregido")


def _cases(scenario):
    config = demo_config()
    rows, blocked = plan(config["client_id"], config["profile_id"], config["card_ids"][:3],
                         config["clients"], config["profiles"], config["cards"], _fixture=True)
    if blocked:
        return [], blocked
    members = []
    for row in rows:
        key = row["key"]
        scope = Scope(config["profile_id"],config["profiles"][0]["cuit"],key.period,"1",
                      "fixture@example.com",key.tax,key.jurisdiction)
        payable = key.jurisdiction != "CABA"
        corrected = scenario == OPTIONS[2] and key.tax == "IVA"
        missing = scenario == OPTIONS[1] and key.jurisdiction == "COMARB"
        docs = {k: f"%PDF-DEMO-{row['card']}-{k}-{int(corrected and k == 'acuse')}".encode()
                for k in source_documents(scope) | ({"vep"} if payable else set())}
        if missing:
            del docs["acuse"]
        value = "10,25" if payable else "0"
        proof = Evidence(scope,"9999999998" if corrected else "9999999991",row["due"],value,
                         tuple(sorted((k,sha256(v).hexdigest()) for k,v in docs.items())),not missing,
                         vep_expires=row["due"]+timedelta(days=2) if payable else None,
                         vep_amount=value if payable else "", vep_number=row["card"].split("-")[-1] if payable else "",
                         unpaid_verified_on=DAY if payable else None,
                         reviewed_at=datetime.combine(DAY,time(9),ART) if payable else None)
        fields = dict(cliente=config["client_id"],email=scope.email,monto=value,
                      resultado="A pagar" if payable else "Sin saldo")
        members.append(Member(scope,proof,fields,docs,"Falta acuse CM03" if missing else "",row["card"]))
    return members, {}


def render(st):
    from am_hub_fiscal_coordinated_closure_ui import STATE as closure_state, enabled as closure_enabled, render as render_closure

    if closure_enabled(st) and st.checkbox("Ensayar cierre coordinado por cliente"):
        st.session_state.pop(STATE,None)
        render_closure(st)
        return
    st.session_state.pop(closure_state,None)
    st.caption("Simulación local. No autoriza trámites, no consulta portales ni Zoho y no modifica tarjetas.")
    st.caption("La revisión del borrador no acredita presentación ni pago.")
    scenario = st.selectbox("Evidencia documental de prueba", OPTIONS)
    window = st.date_input("Ventana de vencimientos legales", (DAY, date(2026,12,23)), key="fiscal_batch_window")
    if len(window) != 2:
        st.session_state.pop(STATE, None)
        st.info("Elegí el inicio y fin de la ventana.")
        return
    members, errors = _cases(scenario)
    if errors or not members:
        st.session_state.pop(STATE, None)
        st.warning("No se pudieron clasificar las tarjetas de prueba.")
        return
    selected = st.multiselect("Tarjetas del cliente ficticio", [m.card_id for m in members],
                              default=[m.card_id for m in members])
    members = [m for m in members if m.card_id in selected]
    if not members:
        st.session_state.pop(STATE, None)
        st.info("Elegí al menos una tarjeta.")
        return
    proposal = preview(members, *window, DAY)
    st.caption(f"Cliente: {members[0].fields['cliente']} · Destinatario: {members[0].scope.email}")
    rows = []
    for member in members:
        scope, proof = member.scope, member.proof
        expected = source_documents(scope) | ({"vep"} if member.fields["resultado"] == "A pagar" else set())
        blocked = proposal["blocked"].get(obligation_id(scope))
        rows.append({"Tarjeta":member.card_id, "Impuesto":scope.tax, "Jurisdicción":scope.jurisdiction,
                     "Período":scope.period, "Vencimiento legal":proof.due.strftime("%d/%m/%Y"),
                     "Documentos esperados":", ".join(sorted(expected)).upper(),
                     "Faltantes":", ".join(sorted(expected-set(member.documents))).upper() or "—",
                     "Resultado":member.fields["resultado"], "Revisión":blocked or "Lista para revisar"})
    st.dataframe(rows, hide_index=True)
    batch = proposal["batch"]
    prior = st.session_state.get(STATE)
    if not batch:
        st.session_state.pop(STATE, None)
        st.warning("Lote bloqueado. Las tarjetas listas se pueden revisar aparte con una selección nueva.")
        return
    revision = batch["revision"]
    if prior and prior["revision"] != revision:
        st.session_state.pop(STATE, None)
        prior = None
        st.warning("Cambió el lote. La revisión anterior perdió validez.")
    st.markdown(body_html(batch["fields"]), unsafe_allow_html=True)
    with st.expander("Documentación y enlaces del lote"):
        st.dataframe([{"PDF ficticio": name, "SHA-256": sha256(data).hexdigest()}
                      for name,data in batch["files"]], hide_index=True)
        st.caption("Los enlaces de calendario corresponden a la fecha de cada fila a pagar. «Sin saldo» no genera enlace.")
    if st.button("Congelar revisión de prueba", disabled=bool(prior)):
        prior = {"revision": revision}
        st.session_state[STATE] = prior
    if not prior:
        return
    st.caption(f"Revisión congelada: {revision[:12]} · no es autorización real.")
    if prior.get("result"):
        st.info(prior["result"])
        return
    interrupted = st.checkbox("Simular pérdida de respuesta del buzón")
    if st.button("Ensayar guardado y reinicio sin envío"):
        at = datetime.combine(DAY,time(10),ART)
        with TemporaryDirectory(prefix="amhub-batch-fixture-") as tmp:
            root = Path(tmp).resolve()
            q, box = Queue(root), FixtureMailbox()
            pin = stage(q,members,*window,DAY,at)
            if interrupted:
                from am_hub_zoho_drafts import ZohoDraftError

                save = box.create_draft

                def lose_response(fields, files):
                    save(fields, files)
                    raise ZohoDraftError("Pérdida de respuesta simulada.")

                box.create_draft = lose_response
            first = dispatch(q,members,*window,DAY,at,at,box,approved=pin,absence_reviewed=True)
            again = dispatch(Queue(root),members,*window,DAY,at,at,box,approved=pin)
        if first == again == "Borrador de lote verificado · no enviado" and len(box.drafts) == 1:
            status = "Un borrador ficticio verificado; al reabrir la cola no se creó otro."
        elif first.startswith("Revisión humana") and again.startswith("Revisión humana") and len(box.drafts) == 1:
            status = "Resultado incierto: el lote quedó bloqueado tras reabrir la cola. No se volvió a guardar."
        else:
            status = "No se pudo verificar el ensayo. No repetir: " + first
        st.session_state[STATE] = dict(prior,result=status)
        st.info(status)
