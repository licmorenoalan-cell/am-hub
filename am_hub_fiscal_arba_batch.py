"""ARBA DDJJ Web local mensual: lotes R/P de alta, exclusivamente offline."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from hashlib import md5
from io import BytesIO
import re
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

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
    inspect_fixture_zip(filename, payload)
    return manifest


def inspect_fixture_zip(filename, payload):
    """Independent wire-format check, not a regeneration or portal acceptance."""
    match = re.fullmatch(r"(00[0-9]{9}-(20[0-9]{2}(?:0[1-9]|1[0-2]))M-([RP])-[A-Za-z0-9]+)_([a-f0-9]{32})\.ZIP", filename)
    if (not match or not isinstance(payload, bytes) or len(payload) > 2_000_000
            or md5(payload, usedforsecurity=False).hexdigest() != match[4]):
        raise ValueError("Cabecera o integridad de lote ficticio no verificable.")
    stem, period, kind, _ = match.groups()
    try:
        with ZipFile(BytesIO(payload)) as archive:
            members = archive.infolist()
            if (len(members) != 1 or members[0].filename != stem + ".TXT"
                    or members[0].file_size > 2_000_000 or members[0].flag_bits & 1):
                raise ValueError("El ZIP debe contener solo el TXT esperado.")
            raw = archive.read(members[0]).decode("ascii")
    except (BadZipFile, UnicodeError, NotImplementedError, RuntimeError) as exc:
        raise ValueError("No se pudo comprobar el TXT del lote.") from exc
    lines = raw.split("\r\n")
    if len(lines) < 2 or lines[-1] != "":
        raise ValueError("Terminación de registros inesperada para esta fixture.")
    total, seen = Decimal("0.00"), set()
    for row in lines[:-1]:
        if len(row) != WIDTH[kind] or not re.fullmatch(r"00-[0-9]{8}-[0-9]", row[:13]) or row[-1] != "A":
            raise ValueError("Registro fuera del layout de altas.")
        day = date(int(row[19:23]), int(row[16:18]), int(row[13:15]))
        if row[13:23] != day.strftime("%d/%m/%Y") or day.strftime("%Y%m") != period:
            raise ValueError("Fecha de operación fuera del lote.")
        offset = 25 if kind == "P" else 23
        doc = row[23:offset]
        reference = row[offset:offset+13]
        if (kind == "P" and not re.fullmatch(r"[FRCDVEHIO][ABCF ]", doc)
                or not re.fullmatch(r"[0-9]{13}", reference) or int(reference[5:]) == 0):
            raise ValueError("Comprobante inválido.")
        value = row[offset+13:-1]
        if not re.fullmatch(r"(?:[0-9]{11}|-[0-9]{10}),[0-9]{2}", value):
            raise ValueError("Importe inválido para ARBA.")
        amount = Decimal(value.replace(",", "."))
        negative = doc[:1] in ("C", "H")
        key = (row[:13], doc, reference)
        if not (amount < 0 if negative else amount > 0) or key in seen:
            raise ValueError("Signo inválido o registro duplicado.")
        seen.add(key)
        total += amount
    return {"filas": len(seen), "neto": f"{total:.2f}"}


def demo_arba_batches():
    def case(kind, rows, total):
        key = dict(cuit="00000000001", periodo="2026-11", impuesto="IIBB", jurisdiccion="902",
                   regimen="ARBA LOCAL MENSUAL", modo="SOLO_FIXTURES", tipo=kind, lote="LOTE1")
        return dict(key, filas=rows), dict(key, total_control=total, cantidad_control=len(rows))

    row = dict(agente="00000000002", fecha="2026-11-16", sucursal=7, emision=42,
               importe="12.34", operacion="A", base="617.00", alicuota="2.00")
    credit = dict(row, emision=43, importe="-2.00", base="100", comprobante="H", letra="A")
    return case("R", [row], "12.34"), case("P", [dict(row, comprobante="F", letra="A"), credit], "10.34")
