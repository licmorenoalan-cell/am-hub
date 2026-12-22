from copy import deepcopy
import pytest
from xml.etree import ElementTree as ET

from am_hub_fiscal_loadfiles import (
    cm03, demo_artifacts, demo_retenciones, iva_exentas, iva_retenciones,
    verify_cm03, verify_fixture_destination,
)


def test_documented_cm03_xml_shape_and_exact_bound_context():
    cm, _ = demo_artifacts()
    raw, trace = cm03(*cm)
    root = ET.fromstring(raw)
    assert root.tag == "ddjjSifereWeb"
    assert [child.tag for child in root] == ["cabecera", "facturacion", "actividades"]
    assert root.find("cabecera").attrib == dict(id="0", cuit="00000000001", periodo="202611",
                                               timestamp="0", coeficienteDistribucion="0.3750", articulo14="NO")
    assert root.find("./actividades/actividad").attrib == dict(regimenArticulo="2", cuacm="620100",
            tratamientoFiscal="0", baseImponible="1050.00", ajusteBaseImponible="0.00", alicuota="03.00")
    assert trace == verify_cm03(raw, *cm)
    assert trace["contexto"]["jurisdiccion"] == "901"
    screen = dict(trace["contexto"], modo="SOLO_FIXTURES", pantalla="Actividades por Jurisdicción")
    assert verify_fixture_destination(raw, trace, screen).startswith("Preflight")
    for change in ({"jurisdiccion": "902"}, {"periodo": "2026-12"}, {"cuit": "00000000002"}):
        with pytest.raises(ValueError, match="Destino"):
            verify_fixture_destination(raw, trace, dict(screen, **change))
    assert "jurisdiccion" not in root.find("cabecera").attrib
    for manipulated in (raw.replace(b"202611", b"202612"), raw.replace(b"00000000001", b"00000000002"),
                        raw.replace(b"1050.00", b"1051.00"), raw.replace(b"cuacm", b"CUACM"),
                        b"<!DOCTYPE foo>" + raw):
        with pytest.raises(ValueError):
            verify_cm03(manipulated, *cm)


@pytest.mark.parametrize("change", [
    {"periodo": "2026-10"}, {"cuit": "00000000002"}, {"jurisdiccion": "902"}, {"regimen": "LOCAL"},
    {"coeficiente": "0.4000"}, {"ingresos_gravados": "2801"}, {"modo": "PRODUCCION"},
    {"deducciones": [{"ref": "CERT-DEMO"}, {"ref": "CERT-DEMO"}]}, {"articulo14": True},
])
def test_cm03_refuses_invalid_or_unsupported_inputs(change):
    (record, expected), _ = demo_artifacts()
    with pytest.raises(ValueError):
        cm03(dict(record, **change), expected)


def test_duplicate_and_wrong_rate_rejected():
    (record, expected), _ = demo_artifacts()
    for row in (record["actividades"][0], dict(record["actividades"][0], alicuota="4.00")):
        copy = deepcopy(record)
        copy["actividades"] = [row, *copy["actividades"]] if row == copy["actividades"][0] else [row]
        with pytest.raises(ValueError):
            cm03(copy, expected)


def test_iva_subset_official_field_count_and_comma_separator():
    _, (record, expected) = demo_artifacts()
    output, trace = iva_exentas(record, expected)
    assert output == b"620100;3;;;;;;318,74\r\n"
    assert len(output.strip().split(b";")) == 8
    assert trace["solo_fixture"] and trace["totales"] == {"neto_exento_no_gravado": "318.74"}
    for bad in (dict(record, jurisdiccion="CABA"), dict(record, periodo="2026-12"),
                dict(record, operaciones=[dict(record["operaciones"][0], es_exportacion=True)]),
                dict(record, operaciones=[dict(record["operaciones"][0], neto_exento_no_gravado="6.00")])):
        with pytest.raises(ValueError):
            iva_exentas(bad, expected)


def test_retenciones_csv_has_nine_columns_and_distinct_technical_and_final_control():
    record, expected = demo_retenciones()
    raw, trace = iva_retenciones(record, expected)
    assert raw == b"767;9999;00000000002;;2026-11-19;1;00021-00000042;823;118,35\r\n"
    assert len(raw.strip().split(b";")) == 9
    assert trace["totales"] == dict(retenciones="118.35", saldo_tecnico_control="350.00",
                                    saldo_final_control="231.65")
    with pytest.raises(ValueError, match="duplicado"):
        iva_retenciones(dict(record, retenciones=record["retenciones"] * 2), expected)
    with pytest.raises(ValueError, match="Saldo técnico"):
        iva_retenciones(record, dict(expected, saldo_final_control="350.00"))
    with pytest.raises(ValueError, match="subconjunto"):
        iva_retenciones(dict(record, retenciones=[dict(record["retenciones"][0], fecha="2026-12-01")]), expected)
