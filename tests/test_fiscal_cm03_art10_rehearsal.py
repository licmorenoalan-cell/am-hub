"""Synthetic Art. 10 contrast; no real taxpayer data or current tax inference."""
from datetime import date
from hashlib import sha256
from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from am_hub_fiscal_cm03_art10_rehearsal import (
    LIQUIDATION, MARKER, ROLES, review_historical_art10_fixture,
)

OWNER = "00000000019"
OTHER = "00000000027"
REF = "9999999990"
PERIOD = "2026-10"
DAY = date(2026, 12, 20)


def pdf(text, pages=1):
    buf = BytesIO()
    c = canvas.Canvas(buf, invariant=True)
    for _ in range(pages):
        cursor = c.beginText(16, 800)
        cursor.setFont("Courier", 7)
        cursor.setLeading(10)
        for row in text.splitlines():
            cursor.textLine(row)
        c.drawText(cursor)
        c.showPage()
    c.save()
    return buf.getvalue()


def original():
    return "\n".join([
        "IMPUESTO SOBRE LOS INGRESOS BRUTOS", "CONVENIO MULTILATERAL",
        "DJ MENSUAL - CM03",
        "CUIT: 00-00000001-9 N° Verificador: 999999",
        "Razón social: DEMO TITULAR N° Formulario: 5866",
        "Sede: 902 Estado: PRESENTADA", "Anticipo: 202610", "Secuencia: Original",
        "Datos Presentación Arca: DDJJ presentada el 15/11/2026 - 10:00:00 ante ARCA, Nº de Transacción: " + REF,
        "Jurisdicciones incluidas",
        "Jurisdicción Anticipo Valores Restan Valores Suman A Favor A Favor Fisco A Pagar",
        "Impuesto Contribuyente", "Determinado",
        *[label + " " + "$ 0,00 " * 5 + "$ 0,00" for label in ("CABA", "BUENOS AIRES", "TOTALES")],
        "Total a pagar: $ 0,00",
        "El que suscribe DEMO REPRESENTANTE, DNI Nro.: 00000000027 en carácter de ADMINISTRADOR declara que los datos consignados en este",
        "formulario son correctos y completos, y que esta declaración se ha realizado utilizando el software/aplicativo aprobado por la Comisión Arbitral,",
        "sin omitir ni falsear dato alguno que deba contener siendo fiel expresión de la verdad.",
    ])


def receipt():
    return "\n".join([
        "Presentación de DJ por Internet", "Acuse de recibo de DJ", "Organismo Recaudador: SIFERE CONVENIO",
        "MULTILATERAL", "Formulario: 5866 v600 - CM PRESENTACION", "Y PAGO",
        "CUIT: 00-00000001-9", "Impuesto: 5825 - CM GCBA", "Concepto: 19 - OBLIGACION",
        "MENSUAL/ANUAL", "Subconcepto: 19 - OBLIGACION", "MENSUAL/ANUAL",
        "Período: 2026-10", "Nro. verificador: 999999", "Cantidad de registros: 99",
        "Fecha de Presentación: 2026-11-15 Hora: 10:00:00", "Nro. de Transacción: " + REF,
        "Código de Control: DEMO01", "Usuario autenticado por: ARCA (ClaveFiscal)",
        "Presentada por el Usuario: 00000000027", "[F5866.00000000019.txt]",
        "Verificador de integridad (algorítmo MD5)", "[" + "a" * 32 + "]",
        "Conserve este Acuse de Recibo como comprobante de presentación",
        "Datos sujetos a verificación",
    ])


def detail(jur):
    label = "Ciudad Autónoma de Buenos Aires" if jur == "901" else "Buenos Aires"
    base, rate = ("123.456,78", "0,00") if jur == "901" else ("0,00", "4,00")
    return "\n".join([
        "DEMO REPRESENTANTE (00-00000002-7) representando a",
        "DEMO TITULAR (00-00000001-9)",
        "Información presentación CM03 (Jurisdicción " + jur + " - " + label + ")",
        "10/2026 Datos Coef. Otras",
        "Anticipo - 0 Presentación Juris 0,0000 DDJJs y 10/2026 - 0 | 15/11/2026 | 5866 - Pres entac ion Y PagoTotal",
        "(15/11/2026) Pagos País",
        "Base Imponible e Impuesto a Liquidar",
        "Art Cod TF Ppal Descripción de la Actividad Base Ajte a la Base Imp Alícuota Impuesto",
        "Act Imponible Base Neta",
        f"10 123456 DEMO ACTIVIDAD FICTICIA ${base} 0,00 ${base} {rate}% $0,00",
        "DEMO DETALLE ACTIVIDAD",
        f"Total ${base} $0,00 ${base} $0,00", "Liquidación Mensual",
        *[label + " 0,00" for label in LIQUIDATION], "Im presión: PDF", MARKER,
    ])


def sample():
    return dict(ddjj=pdf(original()), acuse=pdf(receipt()), jur901=pdf(detail("901")), jur902=pdf(detail("902")))


def run(files=None, *, pins=None, owner=OWNER, period=PERIOD, reference=REF, observed=DAY, today=DAY):
    files = sample() if files is None else files
    pins = {role: sha256(value).hexdigest() for role, value in files.items()} if pins is None else pins
    return review_historical_art10_fixture(files, pins, owner=owner, period=period,
                                           expected_reference=reference, observed_on=observed, today=today)


def safe(report):
    assert report["calculation"] == "HOLD"
    assert report["external_actions"] == 0
    assert not report["detail_transaction_linked"]
    assert not any(v for k, v in report.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert OWNER not in str(report) and OTHER not in str(report) and REF not in str(report)


def test_art10_positive_base_at_zero_rate_not_discarded():
    r = run()
    safe(r)
    assert r["disposition"] == "fixture_historical_art10_contextual_match", r
    j1, j2 = (r["reported_jurisdictions"][j] for j in ("901", "902"))
    assert j1["reported_base"] == j1["reported_net"] == "123456.78"
    assert j1["reported_rate"] == j1["reported_tax"] == "0.00"
    assert j1["positive_base_at_reported_zero_rate"]
    assert j2["reported_base"] == "0.00" and j2["reported_rate"] == "4.00"
    assert not j2["positive_base_at_reported_zero_rate"]
    assert not r["national_total_in_detail_verified"] and not r["tf_principal_text_available"]
    assert "real_art10_native_original_receipt_and_jurisdiction_prints_not_verified" in r["holds"]


@pytest.mark.parametrize("role,old,new", [
    ("jur901", "10 123456", "2 123456"),
    ("jur901", "10 123456", "14 123456"),
    ("jur901", "10 123456", "10 654321"),
    ("jur901", "Jurisdicción 901", "Jurisdicción 902"),
    ("jur901", "Ciudad Autónoma de Buenos Aires", "Buenos Aires"),
    ("jur901", "DEMO TITULAR (00-00000001-9)", "DEMO TITULAR (00-00000002-7)"),
    ("jur901", "DEMO REPRESENTANTE (00-00000002-7)", "DEMO TITULAR (00-00000001-9)"),
    ("jur901", "10/2026 Datos", "11/2026 Datos"),
    ("jur901", "Anticipo - 0", "Anticipo - 1"),
    ("jur901", "15/11/2026", "16/11/2026"),
    ("jur901", "Juris 0,0000", "Juris 2,0000"),
    ("jur901", "PagoTotal", "PagoTotal Estado: Rechazada"),
    ("jur901", MARKER, ""),
    ("jur901", "DEMO ACTIVIDAD FICTICIA", "DEMO ACTIVIDAD DISTINTA"),
    ("jur901", "DEMO DETALLE ACTIVIDAD", "Otra observación"),
    ("jur901", "$123.456,78 0,00", "$123.456,78 1,00"),
    ("jur901", "$123.456,78 0,00 $123.456,78", "$123.456,78 0,00 $123.456,79"),
    ("jur901", "$123.456,78 0,00 $123.456,78", "$123.456,78 0,00 $123456,78"),
    ("jur901", "0,00% $0,00", "4,00% $0,00"),
    ("jur901", "0,00% $0,00", "0,00% $1,00"),
    ("jur901", "Total $123.456,78", "Total $123.456,79"),
    ("jur901", "subtotal a favor del contribuyente 0,00", "subtotal a favor del contribuyente 1,00"),
    ("jur901", "total retenciones soportadas 0,00", "total retenciones soportadas 1,00"),
    ("jur901", "m onto a pagar 0,00", "m onto a pagar 1,00"),
    ("jur901", "Im presión: PDF", "Im presión: PDF\nOtra observación"),
    ("jur902", "4,00% $0,00", "0,00% $0,00"),
    ("jur902", "4,00% $0,00", "101,00% $0,00"),
    ("ddjj", "Estado: PRESENTADA", "Estado: Borrador"),
    ("ddjj", "Secuencia: Original", "Secuencia: Rectificativa 1"),
    ("ddjj", "BUENOS AIRES $ 0,00", "SANTA FE $ 0,00"),
    ("ddjj", "CABA $ 0,00", "CABA $ 1,00"),
    ("acuse", "Nro. verificador: 999999", "Nro. verificador: 999998"),
    ("acuse", REF, "9999999991"),
    ("acuse", "Fecha de Presentación: 2026-11-15", "Fecha de Presentación: 2026-11-16"),
    ("acuse", "[F5866.00000000019.txt]", "[F5866.00000000027.txt]"),
])
def test_exact_fixture_source_and_context_fail_closed(role, old, new):
    text = original() if role == "ddjj" else receipt() if role == "acuse" else detail(role[-3:])
    assert old in text
    files = sample()
    files[role] = pdf(text.replace(old, new, 1))
    r = run(files); safe(r)
    assert r["disposition"] == "HOLD" and "reported_jurisdictions" not in r


@pytest.mark.parametrize("mutation", [
    "wrong_pin", "single_bad_pin", "duplicate", "missing", "extra", "swapped", "multi_page",
    "owner", "period", "reference", "future", "preclose",
])
def test_exact_pins_and_scope_fail_closed(mutation):
    f = sample(); kw = {}
    if mutation == "wrong_pin": kw["pins"] = dict.fromkeys(ROLES, "a" * 64)
    elif mutation == "single_bad_pin":
        kw["pins"] = {role: sha256(raw).hexdigest() for role, raw in f.items()}
        kw["pins"]["jur901"] = "f" * 64
    elif mutation == "duplicate": f["jur902"] = f["jur901"]
    elif mutation == "missing": del f["jur902"]
    elif mutation == "extra": f["national"] = pdf("Unexpected")
    elif mutation == "swapped": f["jur901"], f["jur902"] = f["jur902"], f["jur901"]
    elif mutation == "multi_page": f["jur902"] = pdf(detail("902"), pages=2)
    elif mutation == "owner": kw["owner"] = OTHER
    elif mutation == "period": kw["period"] = "2026-09"
    elif mutation == "reference": kw["reference"] = "9999999991"
    elif mutation == "future": kw["observed"] = date(2026, 12, 21)
    else: kw["observed"] = date(2026, 10, 31)
    r = run(f, **kw); safe(r)
    assert r["disposition"] == "HOLD"


def test_real_scope_stops_before_pdf_parser(monkeypatch):
    import am_hub_fiscal_cm03_art10_rehearsal as mod
    def trap(*args, **kwargs):
        pytest.fail("real owner must be rejected before extraction")
    monkeypatch.setattr(mod, "_pdf", trap)
    # Synthetic non-00 prefix with the checksum calculated at runtime;
    # no actual taxpayer case or identifier is used.
    from am_hub_fiscal_onboarding import validate_cuit
    prefix = "9900000000"
    check = _checksum_only_synthetic(prefix)
    assert validate_cuit(check) == check
    r = run(owner=check); safe(r)
    assert r["reason"] == "fixture_scope_or_real_capture_required"

def _checksum_only_synthetic(prefix):
    digit = 11 - sum(int(n) * w for n, w in zip(prefix, (5,4,3,2,7,6,5,4,3,2))) % 11
    return prefix + str(0 if digit == 11 else (9 if digit == 10 else digit))


def test_historical_coefficients_are_reported_not_art2_distribution():
    files = sample()
    files["jur901"] = pdf(detail("901").replace("Juris 0,0000", "Juris 0,1200"))
    files["jur902"] = pdf(detail("902").replace("Juris 0,0000", "Juris 0,3400"))
    r = run(files); safe(r)
    assert r["disposition"] == "fixture_historical_art10_contextual_match"
    assert r["reported_jurisdictions"]["901"]["reported_coefficient"] == "0.1200"
    assert r["reported_jurisdictions"]["902"]["reported_coefficient"] == "0.3400"
    assert not r["current_treatment_verified"] and not r["authority_verified"]
