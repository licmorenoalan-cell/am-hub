"""Offline acceptance of input files, destination and separate receipt evidence."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import re
from xml.etree import ElementTree

from am_hub_fiscal_loadfiles import cm03, iva_exentas, iva_retenciones, verify_cm03
from am_hub_fiscal_arba_batch import prepare_arba_batch, verify_arba_batch


LAYOUTS = {
    "cm03": (cm03, "Actividades por Jurisdicción", "CM03"),
    "iva_apertura": (iva_exentas, "Apertura otros conceptos", "F2051"),
    "iva_retenciones": (iva_retenciones, "Retenciones", "F2051"),
    "arba_retenciones": (prepare_arba_batch, "Carga por lote · Retenciones", "R-606M"),
    "arba_percepciones": (prepare_arba_batch, "Carga por lote · Percepciones", "R-606M"),
}


@dataclass(frozen=True)
class ReceiptFixture:
    context: dict
    form: str
    sequence: int
    reference: str
    accepted: bool
    balance: str
    credit: str


def review(route, inputs, expected, *, destination=None, receipts=()):
    if route not in LAYOUTS:
        raise ValueError("No hay un diseño implementado para esa ruta.")
    generate, screen, form = LAYOUTS[route]
    data, manifest = generate(inputs,expected)
    context=manifest["contexto"]
    is_arba = route.startswith("arba_")
    if is_arba:
        expected_kind = "R" if route == "arba_retenciones" else "P"
        if expected.get("tipo") != expected_kind:
            raise ValueError("El tipo de lote ARBA no coincide con la ruta.")
        verify_arba_batch(manifest["archivo"], data, inputs, expected)
    report=dict(archivo="Insumo de prueba listo", destino="No cotejado",
                portal="No consultado", presentacion="No acreditada",
                pago="No verificado", borrador="No verificado")
    if route=="cm03":
        verify_cm03(data,inputs,expected)
        nodes=ElementTree.fromstring(data).findall("./actividades/actividad")
        # Explicit fixture control only. This does not determine tax under local rules.
        control=sum((Decimal(n.get("baseImponible"))*Decimal(n.get("alicuota"))/100).quantize(
            Decimal("0.01"),rounding=ROUND_HALF_UP) for n in nodes)
        manifest["impuesto_sin_ajustes_control"]=format(control,".2f")
        if "impuesto_sin_ajustes_control" in expected and str(control)!=str(
                Decimal(expected["impuesto_sin_ajustes_control"]).quantize(Decimal(".01"))):
            raise ValueError("No coincide el control de base, alícuota y redondeo.")
    if destination is not None:
        target_destination = {**context,"modo":"SOLO_FIXTURES","pantalla":screen,
                              "sha256":sha256(data).hexdigest()}
        if is_arba:
            target_destination["archivo"] = manifest["archivo"]
        if destination != target_destination:
            raise ValueError("Destino o archivo no coincide con el expediente.")
        report["destino"]="Cotejado en fixture; no se cargó"
    if receipts:
        r=receipts[0]
        target=expected.get("declaracion_fixture")
        if (len(receipts)!=1 or destination is None or not isinstance(target,dict)
                or r.context!=context or r.form!=form or r.accepted is not True
                or type(r.sequence) is not int or r.sequence<0 or r.sequence!=target.get("secuencia")
                or not re.fullmatch(r"DEMO-ACUSE-[A-Z0-9-]+",r.reference)
                or (r.balance,r.credit)!=(target.get("saldo"),target.get("credito"))):
            report["presentacion"]="Revisión humana: no concilia el acuse posterior"
        else:
            report["presentacion"]="Acuse conciliado en fixture; sin presentación real"
    return data,manifest,report
