from copy import deepcopy
from hashlib import md5, sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from am_hub_fiscal_arba_batch import demo_arba_batches, prepare_arba_batch, verify_arba_batch
from am_hub_fiscal_worker import SuspendedInput


@pytest.mark.parametrize("index,kind,expected_lines", [
    (0, "R", ["00-00000000-216/11/2026" + "00007" + "00000042" + "00000000012,34" + "A"]),
    (1, "P", [
        "00-00000000-216/11/2026FA" + "00007" + "00000042" + "00000000012,34" + "A",
        "00-00000000-216/11/2026HA" + "00007" + "00000043" + "-0000000002,00" + "A",
    ]),
])
def test_arba_exact_layout(index, kind, expected_lines):
    record, expected = demo_arba_batches()[index]
    payload, manifest = prepare_arba_batch(record, expected)
    stem = f"00000000001-202611M-{kind}-LOTE1"
    assert manifest["archivo"] == f"{stem}_{md5(payload, usedforsecurity=False).hexdigest()}.ZIP"
    with ZipFile(BytesIO(payload)) as zipped:
        assert zipped.namelist() == [f"{stem}.TXT"]
        assert zipped.read(f"{stem}.TXT") == ("\r\n".join(expected_lines) + "\r\n").encode("ascii")
    assert manifest["sha256"] == sha256(payload).hexdigest()
    assert manifest["aceptacion_portal"] == "NO_VERIFICADA"
    assert verify_arba_batch(manifest["archivo"], payload, record, expected) == manifest
    record["filas"].reverse()
    assert prepare_arba_batch(record, expected) == (payload, manifest)
    with pytest.raises(ValueError):
        verify_arba_batch(manifest["archivo"], payload + b"!", record, expected)
    with pytest.raises(ValueError):
        verify_arba_batch(manifest["archivo"].replace("202611", "202612"), payload, record, expected)


@pytest.mark.parametrize("field,value", [
    ("fecha", "2026-10-31"), ("fecha", "2026-11-31"), ("alicuota", "2.01"),
    ("alicuota", "100.001"), ("base", "0"), ("importe", "12.345"), ("importe", "-12.34"),
    ("importe", "100000000000.00"), ("sucursal", 100000), ("emision", 0),
    ("sucursal", True), ("operacion", "M"), ("pago", "12.34"),
])
def test_arba_rejects_unreconciled_or_wrong_layout(field, value):
    record, expected = demo_arba_batches()[0]
    record["filas"][0][field] = value
    with pytest.raises(ValueError):
        prepare_arba_batch(record, expected)


def test_arba_blocks_non_fixture_identity():
    record, expected = demo_arba_batches()[0]
    record["filas"][0]["agente"] = "11000000001"
    with pytest.raises(SuspendedInput):
        prepare_arba_batch(record, expected)


def test_arba_checks_context_duplicates_and_independent_totals():
    original, controls = demo_arba_batches()[0]
    for field, value in (("cuit", "00000000003"), ("jurisdiccion", "901"), ("periodo", "2026-12"),
                         ("regimen", "CM03"), ("modo", "REAL"), ("tipo", "P"), ("pagos", [])):
        with pytest.raises(ValueError):
            prepare_arba_batch(dict(original, **{field: value}), controls)
    with pytest.raises(ValueError):
        prepare_arba_batch(original, dict(controls, total_control="12.35"))
    with pytest.raises(ValueError):
        prepare_arba_batch(original, dict(controls, cantidad_control=2))
    record = deepcopy(original)
    record["filas"].append(dict(record["filas"][0], fecha="2026-11-17"))
    with pytest.raises(ValueError, match="duplicado"):
        prepare_arba_batch(record, dict(controls, cantidad_control=2, total_control="24.68"))


def test_arba_perception_sign_and_rounding():
    record, expected = demo_arba_batches()[1]
    record["filas"][1].update(base="100.25", importe="-2.01")
    prepare_arba_batch(record, dict(expected, total_control="10.33"))
    record["filas"][1]["importe"] = "2.01"
    with pytest.raises(ValueError, match="Signo"):
        prepare_arba_batch(record, expected)
