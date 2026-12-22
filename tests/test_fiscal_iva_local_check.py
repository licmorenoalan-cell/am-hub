import json

from am_hub_fiscal_iva_local_check import compare


DDJJ = """IVA Simple
  CUIT                 Denominación
  00-00000001-9        DEMO
  Período              Secuencia
  202611               Original
  Fecha de presentación          Nro. de transacción
  15/12/2026                     9999999990
  Saldo técnico a favor de ARCA   $ 0,00
  Saldo de libre disponibilidad a favor del contribuyente del período   $ 158,50
"""
ACK = """Acuse de recibo
Formulario: 2051 DEMO
CUIT: 00-00000001-9
Período: 2026-11
Fecha de presentación: 2026-12-15 Hora: 10:00:00
Nro. de transacción: 9999999990
"""


def test_local_checker_reports_only_comparison_and_does_not_infer_payment():
    result = compare(DDJJ, ACK)
    assert result["presentacion"] == "Acreditada" and result["pago"] == "Por verificar"
    assert result["controles"]["secuencia_vinculada"] and result["controles"]["saldos_en_ddjj"]
    assert not result["controles"]["saldos_en_acuse"]
    assert result["resultado_ddjj"] == "Saldo a favor informado"
    serialized = json.dumps(result)
    assert all(value not in serialized for value in ("00-00000001-9", "9999999990", "158,50"))


def test_missing_and_mismatched_receipt_never_accredit_or_show_payment_pending():
    for ack in ("", ACK.replace("9999999990", "9999999991"), ACK.replace("2026-11", "2026-10"),
                ACK.replace("00-00000001-9", "00-00000002-7"), ACK + "\nRechazado"):
        result = compare(DDJJ, ack)
        assert result["presentacion"] == "No acreditada" and result["pago"] == "No evaluado"
