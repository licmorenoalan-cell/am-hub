"""ARBA DDJJ Web local mensual: lotes R/P de alta, exclusivamente offline."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from hashlib import md5
from io import BytesIO
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from am_hub_fiscal_intake import normalize_cuit
from am_hub_fiscal_loadfiles import CENT, artifact, identity, number

SOURCE = "https://www.arba.gov.ar/archivos/Publicaciones/DISENIODEREGISTROiibbddjjweb.pdf"
WIDTH = {"R": 51, "P": 53}


def _integer(value, width, minimum):
    if type(value) is not int or not minimum <= value < 10**width:
        raise ValueError("Sucursal o emisión fuera del diseño ARBA.")
    return f"{value:0{width}d}"


def _money(value):
    if not isinstance(value, str) or not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,10})(?:\.[0-9]{1,2})?", value):
        raise ValueError("Importe no canónico, fuera de ancho o con más de dos decimales.")
    return Decimal(value)


def prepare_arba_batch(record, expected):
    """Generate one deterministic ZIP; source base/rate are controls, not TXT fields."""
    identity(record, expected, "IIBB", "902", "ARBA LOCAL MENSUAL")
    cuit = normalize_cuit(expected["cuit"])
    kind, label = expected.get("tipo"), expected.get("lote")
    if (kind not in WIDTH or kind != record.get("tipo") or label != record.get("lote")
            or not isinstance(label, str) or not re.fullmatch(r"[A-Za-z0-9]+", label)):
        raise ValueError("Identidad del lote incorrecta; solo retenciones R y percepciones P.")
    rows = record.get("filas")
    if not isinstance(rows, list) or not rows:
        raise ValueError("No hay deducciones para importar.")
    if set(record) - {"cuit", "periodo", "impuesto", "jurisdiccion", "regimen", "modo", "tipo", "lote", "filas"}:
        raise ValueError("No mezclar otros insumos (incluidos pagos) en el lote de deducciones.")
    seen, lines = set(), []
    total = Decimal("0.00")
    for row in rows:
        common = {"agente", "fecha", "sucursal", "emision", "importe", "operacion", "base", "alicuota"}
        fields = common | ({"comprobante", "letra"} if kind == "P" else set())
        if not isinstance(row, dict) or set(row) != fields or row["operacion"] != "A":
            raise ValueError("Campos ajenos al diseño o modificación/baja no habilitada.")
        agent = normalize_cuit(row["agente"])
        iso = row["fecha"]
        if not isinstance(iso, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", iso):
            raise ValueError("Fecha de deducción inválida.")
        day = date.fromisoformat(iso)
        if iso[:7] != expected["periodo"]:
            raise ValueError("Deducción fuera del período del lote: requiere revisión.")
        branch = _integer(row["sucursal"], 5, 0)
        serial = _integer(row["emision"], 8, 1)
        doc = ""
        negative = False
        if kind == "P":
            code, letter = row["comprobante"], row["letra"]
            if code not in ("F", "R", "C", "D", "V", "E", "H", "I", "O") or letter not in ("A", "B", "C", "F", " "):
                raise ValueError("Tipo o letra de comprobante inválido.")
            doc, negative = code + letter, code in ("C", "H")
        # Same agent/document in a monthly batch requires reconciliation even if amounts/dates differ.
        key = agent, doc, branch, serial
        if key in seen:
            raise ValueError("Comprobante duplicado dentro del lote.")
        seen.add(key)
        value = _money(row["importe"])
        if not (value < 0 if negative else value > 0):
            raise ValueError("Signo incorrecto para el tipo de deducción.")
        base, rate = number(row["base"]), number(row["alicuota"], 4, 3)
        if not base or not 0 < rate <= 100 or abs(value) != (base * rate / 100).quantize(CENT, ROUND_HALF_UP):
            raise ValueError("Importe no coincide con la base y alícuota de control.")
        # Negative sign occupies the first position, including for credit notes.
        value_field = f"{value:014.2f}".replace(".", ",")
        line = f"{agent[:2]}-{agent[2:10]}-{agent[10]}{day:%d/%m/%Y}{doc}{branch}{serial}{value_field}A"
        if len(line) != WIDTH[kind]:
            raise ValueError("Longitud de registro incorrecta.")
        lines.append((key, line))
        total += value
    if total != _money(expected.get("total_control")) or type(expected.get("cantidad_control")) is not int or len(lines) != expected["cantidad_control"]:
        raise ValueError("El total o la cantidad de deducciones difiere del control independiente.")
    stem = f"{cuit}-{expected['periodo'].replace('-', '')}M-{kind}-{label}"
    txt = ("\r\n".join(line for _, line in sorted(lines)) + "\r\n").encode("ascii")
    buffer = BytesIO()
    member = ZipInfo(f"{stem}.TXT", (1980, 1, 1, 0, 0, 0))
    with ZipFile(buffer, "w") as zipped:
        zipped.writestr(member, txt, compress_type=ZIP_DEFLATED)
    data = buffer.getvalue()
    # Official interchange naming only. SHA-256 is kept separately as the trace fingerprint.
    checksum = md5(data, usedforsecurity=False).hexdigest()
    meta = artifact(SOURCE, f"ARBA-{kind}-{WIDTH[kind]}", expected, data,
                    {"filas": len(lines), "neto": f"{total:.2f}"})
    meta.update(archivo=f"{stem}_{checksum}.ZIP", miembro=member.filename,
                aceptacion_portal="NO_VERIFICADA", presentacion="NO_REALIZADA")
    return data, meta


def verify_arba_batch(filename, payload, record, expected):
    """Check transport, destination identity, controls and exact bytes for this preparation."""
    data, manifest = prepare_arba_batch(record, expected)
    if filename != manifest["archivo"] or payload != data:
        raise ValueError("Nombre o bytes del lote no coinciden con la preparación verificada.")
    return manifest


def demo_arba_batches():
    def case(kind, rows, total):
        key = dict(cuit="00000000001", periodo="2026-11", impuesto="IIBB", jurisdiccion="902",
                   regimen="ARBA LOCAL MENSUAL", modo="SOLO_FIXTURES", tipo=kind, lote="LOTE1")
        return dict(key, filas=rows), dict(key, total_control=total, cantidad_control=len(rows))

    row = dict(agente="00000000002", fecha="2026-11-16", sucursal=7, emision=42,
               importe="12.34", operacion="A", base="617.00", alicuota="2.00")
    credit = dict(row, emision=43, importe="-2.00", base="100", comprobante="H", letra="A")
    return case("R", [row], "12.34"), case("P", [dict(row, comprobante="F", letra="A"), credit], "10.34")
