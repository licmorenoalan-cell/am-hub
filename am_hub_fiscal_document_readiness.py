"""Admin sandbox: inspect official-date coverage and evidence, never execute."""
from am_hub_fiscal_card_schedule import ROUTE, demo_config, plan
from hashlib import sha256
from am_hub_fiscal_filing_acceptance import FORMS
from am_hub_fiscal_route_acceptance import CONTRACTS
from am_hub_fiscal_route_delivery import preview_delivery
from am_hub_tax_calendar import metadata

# These are evidence routes, not permissions, active integrations or claims
# that every payment instrument is a VEP.
SOURCES = {
    ("IVA", "NACIONAL"): ("Portal IVA: F.2051 + acuse de la misma secuencia",
        "ARCA DDJJ y Pagos / VEP, cuando corresponda", "Falta cotejar aceptación de carga del subconjunto exacto."),
    ("IIBB", "COMARB"): ("SIFERE DDJJ y Consultas: CM03 + acuse",
        "SIFERE: instrumento y estado por jurisdicción", "Falta aceptación del XML exacto; conciliación separada por jurisdicción."),
    ("IIBB", "BUENOS AIRES"): ("ARBA DDJJ Web: R-606M + acuse",
        "ARBA: liquidación/medio habilitado; no suponer VEP", "Falta resultado del mismo lote R/P; el acuse no prueba aceptación del lote."),
    ("IIBB", "CABA"): ("AGIP e-SICOL: DDJJ local + constancia",
        "AGIP: liquidación/medio habilitado; no suponer VEP", "Falta formato vigente y muestra aceptada de deducciones."),
    ("MONOTRIBUTO", "NACIONAL"): ("CCMA: cuota, tres componentes e imputaciones; sin DDJJ mensual",
        "ARCA DDJJ y Pagos / VEP, cuando corresponda", "Falta conciliación real de cuota e imputaciones; separar deuda anterior."),
    ("AUTONOMOS", "NACIONAL"): ("CCMA: cargo e imputaciones del período; sin DDJJ mensual",
        "ARCA DDJJ y Pagos / VEP, cuando corresponda", "Falta cotejar cargo, imputación, número, red y vigencia del volante."),
    ("GANANCIAS", "NACIONAL"): ("Cuentas Tributarias: ejercicio y número de anticipo PH; sin DDJJ mensual",
        "ARCA DDJJ y Pagos / VEP, cuando corresponda", "Falta lector del anticipo exacto; la DDJJ anual no lo acredita."),
}


def document_readiness(*, calendar=None, scenario="Falta evidencia"):
    from am_hub_tax_calendar import load_calendar

    calendar = load_calendar() if calendar is None else calendar
    cfg = demo_config()
    ready, blocked = plan(cfg["client_id"], cfg["profile_id"], cfg["card_ids"],
                          cfg["clients"], cfg["profiles"], cfg["cards"], calendar=calendar, _fixture=True)
    dates = {row["card"]: row for row in ready}
    example = {(row["impuesto"], row["jurisdiccion"]): row
               for row in preview_delivery(scenario, calendar=calendar)["rutas"]}
    generated = _generated_examples()
    result = []
    for card in cfg["cards"]:
        meta = metadata(card)
        tax, obligation, jurisdiction = (meta[k] for k in ("impuesto", "obligacion", "jurisdiccion"))
        route = tax, jurisdiction
        official = dates.get(card["id"])
        receipt, payment, blocker = SOURCES[route]
        simulated = example.get(route)
        result.append(dict(
            impuesto=tax, regimen=obligation, jurisdiccion=jurisdiction, periodo=meta["periodo"],
            canal=ROUTE[tax, obligation, jurisdiction],
            vencimiento_oficial=official["due"].isoformat() if official else None,
            fuente_fecha=official["source"] if official else None,
            bloqueo_fecha=blocked.get(card["id"], ""),
            insumo_local=CONTRACTS[route].artifact, documento_oficial=receipt,
            ejemplos_generados_offline=generated.get(route, []),
            instrumento_pago=payment, bloqueo_integracion=blocker,
            presentacion_real="No comprobada" if route in FORMS else "No aplica a esta cuota/anticipo",
            pago_real="No comprobado", operacion_definitiva="Bloqueada: sandbox",
            evidencia_simulada=(simulated["acuse"] + " · " + simulated["evidencia"]) if simulated else "No ejecutada",
            adjuntos_simulados=simulated["adjuntos"] if simulated else [],
            borrador_simulado=("Verificado en buzón ficticio" if simulated and simulated["borradores"] else "No creado"),
        ))
    return dict(modo="SOLO_FIXTURES", rutas=result, presentaciones_reales=0, veps_reales=0, pagos_reales=0, envios=0)


def _generated_examples():
    """Run existing layout validators; don't write or deliver any file."""
    from am_hub_fiscal_arba_batch import demo_arba_batches
    from am_hub_fiscal_import_review import review
    from am_hub_fiscal_loadfiles import demo_artifacts, demo_retenciones

    cm, iva = demo_artifacts()
    ret, perc = demo_arba_batches()
    inputs = {
        ("IVA", "NACIONAL"): (("iva_apertura", iva), ("iva_retenciones", demo_retenciones())),
        ("IIBB", "COMARB"): (("cm03", cm),),
        ("IIBB", "BUENOS AIRES"): (("arba_retenciones", ret), ("arba_percepciones", perc)),
    }
    result = {}
    for route, items in inputs.items():
        result[route] = []
        for layout, (record, expected) in items:
            raw, _, _ = review(layout, record, expected)
            extension = "xml" if layout == "cm03" else "zip" if layout.startswith("arba") else "csv"
            result[route].append(dict(tipo=layout, extension=extension,
                                      bytes=len(raw), sha256=sha256(raw).hexdigest(),
                                      estado="Insumo ficticio; no importado ni presentado"))
    return result
