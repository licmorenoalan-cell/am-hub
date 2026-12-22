"""Offline fixture-only preparation for documented fiscal input layouts."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from datetime import date
from hashlib import sha256
import re
from xml.etree import ElementTree as ET

from am_hub_fiscal_intake import normalize_cuit

CM_SOURCE = "https://www.ca.gob.ar/descargas/faqs/sifere/importacion_xml_sifereweb.pdf"
IVA_SOURCE = "https://www.arca.gob.ar/iva/documentos/LID-Ajustes-y-otros-conceptos-para-generar-la-DJ.pdf#page=3"
RET_SOURCE = "https://www.arca.gob.ar/iva/documentos/F2051-IVA-especificacion-de-importaciones.pdf#page=2"
CENT = Decimal("0.01")


def number(value, places=2, limit=13):
    if not isinstance(value, str) or not re.fullmatch(rf"(?:0|[1-9][0-9]{{0,{limit-1}}})(?:\.[0-9]{{1,{places}}})?", value):
        raise ValueError("Importe o coeficiente no canónico.")
    return Decimal(value)


def amount(value):
    return f"{value:.2f}"


def identity(record, expected, tax, jurisdiction, regime):
    if expected.get("modo") != "SOLO_FIXTURES" or record.get("modo") != "SOLO_FIXTURES":
        raise ValueError("La generación está deshabilitada fuera de fixtures.")
    if (normalize_cuit(expected["cuit"]) != normalize_cuit(record["cuit"]) or
        not re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])", expected["periodo"]) or
        expected["periodo"] != record.get("periodo") or any(
            data.get(field) != value for data in (record, expected)
            for field, value in (("impuesto", tax), ("jurisdiccion", jurisdiction), ("regimen", regime))
        )):
        raise ValueError("CUIT, período, jurisdicción o régimen no coincide.")


def artifact(source, layout, key, data, totals):
    return {"layout": layout, "fuente": source, "contexto": {k: key[k] for k in
            ("cuit", "periodo", "impuesto", "jurisdiccion", "regimen")},
            "sha256": sha256(data).hexdigest(), "totales": {k: str(v) for k, v in totals.items()},
            "estado": "Insumo de prueba; no presentado", "solo_fixture": True}


def cm03(record, expected):
    """Art. 2 general only, no adjustments/deductions; one XML per jurisdiction.

    XML has no destination jurisdiction field; the manifest binds its scope.
    Inputs are already allocated reconciled bases, not a tax determination.
    """
    jur = expected["jurisdiccion"]
    if not re.fullmatch(r"9(?:0[1-9]|1[0-9]|2[0-4])", jur):
        raise ValueError("Jurisdicción no contemplada.")
    identity(record, expected, "IIBB", jur, "CM03")
    deductions = record.get("deducciones")
    if deductions != []:
        raise ValueError("El XML de actividades no admite deducciones; conciliarlas en otro expediente.")
    if record.get("articulo14") is not False:
        raise ValueError("Art. 14 fuera del subconjunto verificado.")
    coef = number(record["coeficiente"], 4, 1)
    if not 0 < coef <= 1 or coef != number(expected["coeficiente"], 4, 1):
        raise ValueError("Coeficiente distinto del confirmado para esta jurisdicción.")
    totals = {name: number(record[name]) for name in
              ("ingresos_gravados", "ingresos_no_gravados", "ingresos_exentos")}
    if totals["ingresos_no_gravados"] or totals["ingresos_exentos"]:
        raise ValueError("Ingresos exentos o no gravados fuera del subconjunto probado.")
    if totals["ingresos_gravados"] != number(expected["ingresos_gravados_control"]):
        raise ValueError("Facturación distinta del control independiente.")
    root = ET.Element("ddjjSifereWeb")
    ET.SubElement(root, "cabecera", id="0", cuit=normalize_cuit(record["cuit"]),
                  periodo=record["periodo"].replace("-", ""), timestamp="0",
                  coeficienteDistribucion=f"{coef:.4f}", articulo14="NO")
    ET.SubElement(root, "facturacion", ingresosGravados=amount(totals["ingresos_gravados"]),
                  ingresosNoGravados="0.00", ingresosExentos="0.00")
    group = ET.SubElement(root, "actividades")
    rows = record["actividades"]
    if not rows:
        raise ValueError("Falta detalle por actividad.")
    used, base = set(), Decimal(0)
    for row in sorted(rows, key=lambda r: r["actividad"]):
        code = row["actividad"]
        if (not re.fullmatch(r"[0-9]{6}", code) or code in used or
            code not in expected["actividades"] or row.get("articulo") != "2" or
            row.get("tratamiento") != "0" or number(row["ajuste"]) != 0):
            raise ValueError("Actividad duplicada, no autorizada o fuera del subconjunto.")
        used.add(code)
        allocated = number(row["base"])
        rate = number(row["alicuota"], 2, 2)
        if rate != number(expected["actividades"][code], 2, 2):
            raise ValueError("Alícuota no coincide con la validada para esa actividad.")
        base += allocated
        ET.SubElement(group, "actividad", regimenArticulo="2", cuacm=code, tratamientoFiscal="0",
                      baseImponible=amount(allocated), ajusteBaseImponible="0.00", alicuota=f"{rate:05.2f}")
    if used != set(expected["actividades"]):
        raise ValueError("Falta una actividad del inventario autorizado.")
    if base != (totals["ingresos_gravados"] * coef).quantize(CENT, rounding=ROUND_HALF_UP):
        raise ValueError("Bases atribuidas no concilian con facturación y coeficiente.")
    totals["base_atribuida"] = base
    data = ET.tostring(root, encoding="UTF-8", xml_declaration=True)
    return data, artifact(CM_SOURCE, "CM03-Actividades-por-jurisdicción", expected, data, totals)


def verify_cm03(raw, record, expected):
    data, evidence = cm03(record, expected)
    if len(raw) > 128000 or b"<!" in raw or b"&" in raw:
        raise ValueError("XML fuera del subconjunto admitido.")
    try:
        parsed = ET.fromstring(raw.decode("utf-8"))
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError("XML no válido.") from exc

    def shape(node):
        if (node.text or "").strip() or (node.tail or "").strip():
            raise ValueError("Contenido XML inesperado.")
        return (node.tag, node.attrib, tuple(shape(child) for child in node))

    if shape(parsed) != shape(ET.fromstring(data)):
        raise ValueError("El XML no coincide con el expediente conciliado.")
    return dict(evidence, sha256=sha256(raw).hexdigest())


def verify_fixture_destination(data, manifest, screen):
    """Simulate upload preflight only; never sends the payload anywhere."""
    if (screen.get("modo") != "SOLO_FIXTURES" or screen.get("pantalla") != "Actividades por Jurisdicción" or
        manifest.get("layout") != "CM03-Actividades-por-jurisdicción" or
        manifest.get("solo_fixture") is not True or sha256(data).hexdigest() != manifest.get("sha256") or
        any(screen.get(k) != v for k, v in manifest["contexto"].items())):
        raise ValueError("Destino simulado distinto del manifiesto o archivo alterado.")
    normalize_cuit(screen["cuit"])
    return "Preflight simulado conforme; no se cargó el archivo"


def iva_retenciones(record, expected):
    """F.2051 retenciones ordinary fixture: 767, factura, no cesión."""
    identity(record, expected, "IVA", "NACIONAL", "IVA SIMPLE")
    used, lines, total = set(), [], Decimal(0)
    for r in sorted(record["retenciones"], key=lambda row: (row["agente"], row["certificado"])):
        agent = normalize_cuit(r["agente"])
        day = date.fromisoformat(r["fecha"])
        cert, invoice, regime = r["certificado"], r["comprobante"], r["regimen_retencion"]
        if (r.get("tipo") != "1" or r.get("impuesto") != "767" or r.get("intermediario") != "" or
            not re.fullmatch(r"[0-9]{5}-[0-9]{8}", invoice) or
            not re.fullmatch(r"[0-9]{1,16}", cert) or day.isoformat() != r["fecha"] or
            day.isoformat()[:7] != expected["periodo"] or not re.fullmatch(r"[0-9]{1,4}", regime) or
            (agent, regime) != (expected["agente_fixture"], expected["regimen_fixture"])):
            raise ValueError("Retención fuera del subconjunto o sin fuente de referencia.")
        key = (agent, cert)
        if key in used:
            raise ValueError("Certificado de retención duplicado.")
        used.add(key)
        value = number(r["importe"], limit=16)
        if not value:
            raise ValueError("Retención sin importe positivo.")
        total += value
        lines.append(";".join(("767", regime, agent, "", day.isoformat(), "1", invoice, cert,
                               amount(value).replace(".", ","))))
    if not lines or total != number(expected["total_retenciones_control"], limit=16):
        raise ValueError("Total de retenciones no conciliado.")
    technical = number(expected["saldo_tecnico_control"], limit=16)
    final = number(expected["saldo_final_control"], limit=16)
    if technical - total != final:
        raise ValueError("Saldo técnico menos retenciones no coincide con control final del caso aislado.")
    data = ("\r\n".join(lines) + "\r\n").encode("ascii")
    return data, artifact(RET_SOURCE, "IVA-Simple-Retenciones-comunes", expected, data,
                          {"retenciones": total, "saldo_tecnico_control": technical, "saldo_final_control": final})


def demo_retenciones():
    key = dict(modo="SOLO_FIXTURES", cuit="00000000001", periodo="2026-11", impuesto="IVA",
               jurisdiccion="NACIONAL", regimen="IVA SIMPLE")
    expected = dict(key, agente_fixture="00000000002", regimen_fixture="9999",
                    total_retenciones_control="118.35", saldo_tecnico_control="350.00",
                    saldo_final_control="231.65")
    record = dict(key, retenciones=[dict(agente="00000000002", certificado="823", tipo="1",
        impuesto="767", comprobante="00021-00000042", fecha="2026-11-19",
        regimen_retencion="9999", intermediario="", importe="118.35")])
    return record, expected


def iva_exentas(record, expected):
    """Apertura otros conceptos §1, operación 3, columnas 1–8; no F.2051."""
    identity(record, expected, "IVA", "NACIONAL", "IVA SIMPLE")
    rows, lines = record["operaciones"], []
    subtotal, used = Decimal(0), set()
    for row in sorted(rows, key=lambda r: r["actividad"]):
        code = row["actividad"]
        if (not re.fullmatch(r"[0-9]{6}", code) or code not in expected["actividades"] or
            code in used or row.get("tipo") != "3" or row.get("es_exportacion") is not False or
            set(row) != {"actividad", "tipo", "es_exportacion", "neto_exento_no_gravado"}):
            raise ValueError("Actividad duplicada o no admitida en operación 3.")
        used.add(code)
        value = number(row["neto_exento_no_gravado"])
        if not value:
            raise ValueError("Operación sin importe.")
        subtotal += value
        lines.append(";".join((code, "3", "", "", "", "", "", amount(value).replace(".", ","))))
    if not lines or subtotal != number(expected["total_control"]):
        raise ValueError("El subtotal no coincide con el total de control.")
    data = ("\r\n".join(lines) + "\r\n").encode("ascii")
    return data, artifact(IVA_SOURCE, "IVA-Simple-Otros-conceptos-1-tipo-3", expected, data,
                          {"neto_exento_no_gravado": subtotal})


def demo_artifacts():
    """Only fixture bytes; shared by the CLI and acceptance tests."""
    key = dict(modo="SOLO_FIXTURES", cuit="00000000001", periodo="2026-11", impuesto="IIBB",
               jurisdiccion="901", regimen="CM03")
    cm_expected = dict(key, coeficiente="0.3750", actividades={"620100": "3.00"},
                       ingresos_gravados_control="2800.00")
    cm_input = dict(key, articulo14=False, coeficiente="0.3750", ingresos_gravados="2800.00",
                    ingresos_no_gravados="0", ingresos_exentos="0", deducciones=[],
                    actividades=[dict(actividad="620100", articulo="2", tratamiento="0",
                                      base="1050.00", ajuste="0", alicuota="3.00")])
    iva_key = dict(key, impuesto="IVA", jurisdiccion="NACIONAL", regimen="IVA SIMPLE")
    iva_expected = dict(iva_key, actividades=["620100"], total_control="318.74")
    iva_input = dict(iva_key, operaciones=[dict(actividad="620100", tipo="3", es_exportacion=False,
                                                neto_exento_no_gravado="318.74")])
    return (cm_input, cm_expected), (iva_input, iva_expected)
