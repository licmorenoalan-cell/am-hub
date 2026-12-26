"""Administrator-only report using built-in synthetic cases."""
import json
import os

from am_hub_fiscal_pilot import DEMO_DAY, demo_cases, dry_run

LABEL = "Piloto fiscal · simulación"


def _manual_ccma_export(st):
    from time import time

    from am_hub_fiscal_ccma_export import new_request

    with st.expander("Preparar alcance para consulta CCMA supervisada"):
        st.caption("No autoriza ni consulta ARCA. Cotejá los IDs y el CUIT con la ficha y el VEP existente antes de firmar fuera de AM Hub.")
        with st.form("ccma_manual_scope"):
            client = st.text_input("ID exacto del cliente")
            profile = st.text_input("ID exacto del perfil")
            cuit = st.text_input("CUIT representado (11 dígitos)")
            period = st.text_input("Período (AAAA-MM)")
            reference = st.text_input("Número del VEP ya existente")
            reviewed = st.checkbox("Cotejé que corresponde a una cuota mensual del titular representado")
            prepare = st.form_submit_button("Preparar solicitud sin firmar")
        if prepare:
            st.session_state.pop("ccma_manual_export", None)
            if not reviewed:
                st.warning("Confirmá el alcance exacto antes de exportar.")
            else:
                try:
                    st.session_state["ccma_manual_export"] = new_request(
                        client=client.strip(), profile=profile.strip(), cuit=cuit.strip(), period=period.strip(),
                        reference=reference.strip(), now=int(time()))
                except ValueError:
                    st.error("Revisá los identificadores, CUIT, período y número de VEP.")
        request = st.session_state.get("ccma_manual_export")
        if request:
            from am_hub_fiscal_ccma_export import validate

            try:
                validate(request, now=int(time()))
            except ValueError:
                st.session_state.pop("ccma_manual_export", None)
                st.warning("La solicitud venció. Revisá el alcance otra vez.")
            else:
                st.caption("Estos son los datos del archivo preparado, aunque luego edites los campos. Vence a los 15 minutos.")
                st.json(json.loads(request))
                st.download_button("Descargar solicitud sin firmar", request, "ccma-alcance.json", "application/json")


def render(st):
    if st.session_state.get("role") != "admin_general":
        st.session_state.pop("ccma_manual_export", None)
        st.session_state.pop("fiscal_batch_fixture_review", None)
        st.session_state.pop("fiscal_coordinated_closure_review", None)
        st.error("Piloto reservado a administración general.")
        return
    st.subheader(LABEL)
    if os.getenv("AMHUB_FISCAL_CCMA_MANUAL_EXPORT") == "1":
        _manual_ccma_export(st)
    else:
        st.session_state.pop("ccma_manual_export", None)
    st.info("Datos ficticios. No consulta portales, no registra resultados en AM Hub, no genera VEP y no envía avisos.")
    if os.getenv("AMHUB_FISCAL_LOCAL_DRIVE_REVIEW") == "1":
        from am_hub_fiscal_drive_purchases_ui import enabled as drive_review_enabled, render as render_drive_review
        if drive_review_enabled(st) and st.checkbox("Revisar compras privadas ARCA y Drive"):
            st.session_state.pop("fiscal_coordinated_closure_review", None)
            st.warning("Este bloque usa los respaldos autorizados del legajo local, no datos de prueba.")
            render_drive_review(st)
            return
    if os.getenv("AMHUB_FISCAL_LOCAL_CASE_DIR"):
        from am_hub_fiscal_intake_ui import (enabled as local_case_enabled, render as render_local_case,
                                              notice_review_enabled, render_notice_review)

        if notice_review_enabled(st) and st.checkbox("Revisar aviso privado de expediente archivado"):
            st.session_state.pop("fiscal_coordinated_closure_review", None)
            render_notice_review(st)
            return

        if local_case_enabled(st) and st.checkbox("Revisar expediente archivado en esta Mac"):
            st.session_state.pop("fiscal_coordinated_closure_review", None)
            st.warning("Este bloque usa documentación real únicamente si configuraste un expediente autorizado local.")
            render_local_case(st)
            return
    if os.getenv("AMHUB_FISCAL_BATCH_PREVIEW") == "1":
        if st.checkbox("Revisar lote de avisos por cliente (prueba)"):
            from am_hub_fiscal_batch_ui import render as render_batch

            render_batch(st)
            return
    st.session_state.pop("fiscal_batch_fixture_review", None)
    st.session_state.pop("fiscal_coordinated_closure_review", None)
    if os.getenv("AMHUB_FISCAL_CASE_PREVIEW") == "1":
        from am_hub_fiscal_case_view import preview

        with st.expander("Expediente fiscal por tarjeta · prueba"):
            st.caption("Solo datos ficticios. Este expediente no ejecuta acciones.")
            options = st.multiselect("Evidencia disponible", ["Cuota mensual", "VEP existente",
                                     "Pago externo", "Imputación observada", "Aviso enviado"])
            st.json(preview(*[label in options for label in ("Cuota mensual", "VEP existente",
                            "Pago externo", "Imputación observada", "Aviso enviado")]))
    if os.getenv("AMHUB_FISCAL_CCMA_TICKET_PREVIEW") == "1":
        from am_hub_fiscal_ccma_ticket import review_request

        with st.expander("Orden de consulta CCMA · prueba"):
            st.caption("Alcance ficticio: un titular, diciembre 2026 y un VEP existente. Solo consultar saldo; sin descarga ni borrador.")
            st.json(review_request())
            if st.checkbox("Revisé el alcance de esta orden de prueba"):
                st.download_button("Exportar solicitud de prueba", json.dumps(review_request(), sort_keys=True),
                                   file_name="ccma-solicitud-fixture.json", mime="application/json")
    if os.getenv("AMHUB_FISCAL_PERIOD_PREVIEW") == "1" and st.checkbox("Simular próxima cuota y seguimiento de VEP"):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from am_hub_fiscal_period_materialization import preview_monthly_fixtures

        st.caption("La prueba usa tres cuentas ficticias y un diario temporal. No carga tarjetas ni documentos reales.")
        recovered = st.checkbox("Simular recuperación del QR del mismo VEP")
        with TemporaryDirectory(prefix="amhub-period-fixture-") as tmp:
            report = preview_monthly_fixtures(Path(tmp).resolve(), recovered_fixture=recovered)
        rows = report["casos"]
        plan_labels = {"planificado": "Nueva en prueba", "periodo_existente": "Ya existe"}
        st.dataframe([{
            "Caso": row["caso"], "Período": row["periodo"],
            "Tarjeta": plan_labels.get(row["plan"], "Revisar"),
            "Vencimiento legal": row["seguimiento"]["vencimiento_legal"],
            "Expiración VEP": row["seguimiento"]["expiracion_vep"],
            "QR": row["seguimiento"]["qr"], "Borrador ficticio": row["seguimiento"]["borrador"],
        } for row in rows], hide_index=True)
        selected = st.selectbox("Ver evidencia anterior y siguiente paso", range(len(rows)),
                                format_func=lambda i: rows[i]["caso"])
        row = rows[selected]
        st.caption(f'VEP: {row["seguimiento"]["estado_vep"]} · '
                   f'Segunda corrida: {"sin duplicados" if row["segunda_corrida"] in {"ya_materializado","periodo_existente"} else "revisar"}')
        st.info(row["seguimiento"]["proximo_paso"])
        st.json({**row, "seguimiento": {k: str(v) if hasattr(v,"isoformat") else v
                                       for k,v in row["seguimiento"].items()}})
        return
    if st.button("Ensayar pausa y reanudación del navegador"):
        from os import getenv
        from am_hub_fiscal_browser_worker import fixture_smoke
        st.caption("Portal local, perfiles ficticios y diario privado temporal. No pide credenciales.")
        try:
            st.json(fixture_smoke(getenv("AMHUB_FIXTURE_CHROME")))
        except Exception:
            st.warning("Ensayo no disponible: verificá que Playwright y Chromium estén instalados en el entorno de prueba.")
        return
    if st.checkbox("Ensayar entrega de IVA a borrador"):
        from am_hub_fiscal_draft_pipeline import sandbox_preview
        from am_hub_payment_notice import body_html
        st.caption("Buzón local ficticio. Verifica acuse, adjuntos y segunda corrida; no usa Zoho ni ARCA.")
        result = st.selectbox("Resultado fiscal de prueba", ["Sin saldo", "Saldo a favor", "A pagar"])
        sample = sandbox_preview(result)
        if sample["aviso"]:
            st.markdown(body_html(sample["aviso"]), unsafe_allow_html=True)
        st.json(sample)
        return
    if st.checkbox("Ensayar DDJJ de IVA e Ingresos Brutos"):
        from am_hub_fiscal_filing_acceptance import preview
        report = preview(DEMO_DAY)
        st.caption("Ensayo de presentaciones: el acuse aceptado, el VEP y el pago son evidencias distintas.")
        pending = sum(bool(r["preparacion"]["revision_humana"]) for r in report["obligaciones"])
        if pending:
            st.warning(f"Revisión humana requerida: {pending} casos. Ningún trámite ni aviso se ejecuta desde esta pantalla.")
        st.dataframe([{"Caso": r["holder"], "Jurisdicción": r["jurisdiction"], "Período": r["period"],
                       "Secuencia": r["preparacion"]["secuencia_consultada"],
                       "Presentación": r["preparacion"]["presentacion"], "Pago": r["preparacion"]["pago"],
                       "Próximo paso": r["preparacion"]["revision_humana"] or "Sin acción en el ensayo"}
                      for r in report["obligaciones"]], hide_index=True)
        st.download_button("Descargar auditoría DDJJ de prueba",
                           json.dumps(report, ensure_ascii=False, default=str, indent=2),
                           file_name="piloto-fiscal-ddjj.json", mime="application/json")
        return
    if st.checkbox("Verificar aceptación de lote ARBA (prueba)"):
        from am_hub_fiscal_arba_batch import demo_arba_batches
        from am_hub_fiscal_import_review import LAYOUTS, LotReceiptFixture, ReceiptFixture, review
        case = st.selectbox("Evidencia de prueba", ["Solo archivo", "Lote aceptado", "Solo acuse DDJJ",
                                                    "Lote con rechazo"])
        record, expected = demo_arba_batches()[1]
        route = "arba_percepciones"
        expected = dict(expected, declaracion_fixture=dict(secuencia=0, saldo="0.00", credito="2.50"))
        _, manifest, _ = review(route, record, expected)
        context = manifest["contexto"]
        target = dict(context, modo="SOLO_FIXTURES", pantalla=LAYOUTS[route][1],
                      sha256=manifest["sha256"], archivo=manifest["archivo"])
        lot = LotReceiptFixture(context, "P", manifest["archivo"], manifest["sha256"], "aceptado",
                                "DEMO-LOTE-UI", 2, "10.34", int(case == "Lote con rechazo"))
        ddjj = ReceiptFixture(context, "R-606M", 0, "DEMO-ACUSE-UI", True, "0.00", "2.50")
        _, _, result = review(route, record, expected, destination=target,
                              receipts=(ddjj,) if case == "Solo acuse DDJJ" else (),
                              lot_receipts=(lot,) if case.startswith("Lote ") else ())
        st.json(result)
        return
    if st.checkbox("Comparar cobertura fiscal por obligación"):
        if os.getenv("AMHUB_FISCAL_IIBB_CHAIN_PREVIEW") == "1" and st.checkbox("Ensayar circuito IIBB completo"):
            from am_hub_fiscal_iibb_chain_fixture import rehearsal
            from am_hub_payment_notice import body_html
            from am_hub_fiscal_worker import SuspendedInput

            st.caption("Solo prueba: insumo, acuse y borrador son evidencias separadas. No se consulta el portal.")
            regime = st.selectbox("Régimen de prueba", ["Convenio Multilateral","ARBA local","AGIP e-SICOL"])
            scenarios = (["Ticket sin secuencia", "Transacción distinta", "Sin ticket"] if regime == "AGIP e-SICOL"
                         else ["Saldo a favor", "A pagar", "Sin acuse"])
            scenario = st.selectbox("Caso de revisión de IIBB", scenarios)
            try:
                report, notice = rehearsal(regime,scenario)
            except (ValueError, ArithmeticError, SuspendedInput):
                st.warning("No concilian los controles del ensayo; no se preparó un aviso.")
            else:
                if notice:
                    st.markdown(body_html(notice),unsafe_allow_html=True)
                st.json(report)
            return
        if os.getenv("AMHUB_FISCAL_ROUTE_READINESS_PREVIEW") != "1":
            from am_hub_fiscal_route_acceptance import preview
            from am_hub_fiscal_route_delivery import SCENARIOS, preview_delivery

            st.caption("Tarjetas ficticias y evidencia simulada. Un resultado favorable no acredita acceso ni operaciones reales.")
            st.dataframe(preview(), hide_index=True)
            scenario = st.selectbox("Ensayar entrega en las siete rutas", SCENARIOS)
            st.dataframe(preview_delivery(scenario)["rutas"], hide_index=True)
            return
        from am_hub_fiscal_document_readiness import document_readiness
        from am_hub_fiscal_route_delivery import SCENARIOS
        st.caption("Solo simulación. La fecha proviene del catálogo para el período de prueba; ningún resultado acredita presentación, pago ni envío real.")
        scenario = st.selectbox("Ensayar entrega en las siete rutas", SCENARIOS)
        report = document_readiness(scenario=scenario)
        rows = report["rutas"]
        st.dataframe([{"Impuesto": row["impuesto"], "Jurisdicción": row["jurisdiccion"],
                       "Período": row["periodo"], "Vencimiento de catálogo": row["vencimiento_oficial"] or row["bloqueo_fecha"],
                       "Presentación real": row["presentacion_real"], "Pago real": row["pago_real"],
                       "Borrador de prueba": row["borrador_simulado"]} for row in rows], hide_index=True)
        selected = st.selectbox("Ver documentos y bloqueos de una ruta", range(len(rows)),
                                format_func=lambda i: f'{rows[i]["impuesto"]} · {rows[i]["jurisdiccion"]}')
        st.json(rows[selected])
        st.download_button("Descargar matriz de prueba", json.dumps(report, ensure_ascii=False, indent=2),
                           file_name="piloto-fiscal-documentos-simulados.json", mime="application/json")
        return
    if st.checkbox("Ver cobertura de tarjetas recurrentes (prueba)"):
        from am_hub_fiscal_card_schedule import demo_config, plan
        config = demo_config()
        planned, blocked = plan(config["client_id"], config["profile_id"], config["card_ids"],
                                config["clients"], config["profiles"], config["cards"], _fixture=True)
        st.caption("No activa automatizaciones. El diario y el disparo por horario se prueban fuera del portal.")
        st.dataframe([{"Tarjeta": row["card"], "Impuesto": row["key"].tax, "Período": row["key"].period,
                       "Jurisdicción": row["key"].jurisdiction, "Fecha del catálogo": row["due"].isoformat(),
                       "Ruta prevista": row["channel"]} for row in planned], hide_index=True)
        for reason in sorted(set(blocked.values())):
            st.warning(reason)
    if st.checkbox("Ensayar Monotributo diciembre 2026"):
        from am_hub_fiscal_mono_acceptance import cases
        inventory = cases()
        st.caption("Contraste ficticio de CCMA, pago y VEP por separado. Las excepciones quedan para revisión interna.")
    else:
        inventory = demo_cases()
    rows = dry_run(inventory, DEMO_DAY)["obligaciones"]
    cols = {
        "holder": "Titular ficticio", "tax": "Impuesto", "jurisdiction": "Jurisdicción",
        "period": "Período", "vencimiento_legal": "Vencimiento simulado",
        "expiracion_volante": "Expiración simulada del VEP", "importe": "Saldo de prueba",
        "estado": "Resultado", "causa": "Motivo",
    }
    st.caption(f"Corte fijo de prueba: {DEMO_DAY:%d/%m/%Y} · {len(rows)} obligaciones únicas")
    st.dataframe([{label: str(r.get(k) if r.get(k) is not None else "—") for k, label in cols.items()}
                  for r in rows], hide_index=True)
    options = {r["id"]: f"{r['holder']} · {r['tax']} · {r['jurisdiction']} · {r['period']}"
               for r in rows if r["estado"] in ("Revisión interna", "VEP oficial reutilizable")}
    choice = st.selectbox("Obligación para revisión interna", options, index=None, format_func=options.get)
    version = next((r["version"] for r in rows if r["id"] == choice), None)
    reviewed = bool(choice and st.checkbox("Simular revisión de esta obligación",
                                           key=f"fiscal_pilot_review_{choice}_{version}"))
    report = dry_run(inventory, DEMO_DAY, reviewed=((choice, version),) if reviewed else ())
    if reviewed:
        draft = next(r["borrador"] for r in report["obligaciones"] if r["id"] == choice)
        st.markdown("**Borrador interno de prueba**")
        st.text(draft["asunto"])
        st.text(draft["texto"])
    st.download_button("Descargar resultados y auditoría de prueba",
                       json.dumps(report, ensure_ascii=False, default=str, indent=2),
                       file_name="piloto-fiscal-dry-run.json", mime="application/json")
