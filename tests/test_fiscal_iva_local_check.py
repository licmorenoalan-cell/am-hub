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


def test_dual_panel_payable_and_duplicate_filing_block():
    digest = "a" * 32
    ddjj = DDJJ.split("  Saldo técnico")[0] + f"""
 F.2051 V.100  {digest}
 Total del débito fiscal del período   $ 100,00
 Total del crédito fiscal del período   $ 40,00
 Saldo técnico a favor del contribuyente del período anterior   $ 10,00
 Saldo técnico a favor de ARCA   $ 50,00
 Saldo técnico a favor de ARCA   $ 50,00
 Saldo a favor de libre disponibilidad del período anterior neto de usos   $ 8,00
 Total de retenciones, percepciones y pagos a cuenta neto de restituciones   $ 2,00
 Saldo de impuesto a favor de ARCA   $ 40,00
 """
    ack = ACK.replace("Período:", "Consulta de VEP      Período:") + f"Verificador de integridad (algorítmo MD5)\n[{digest}]\n"
    result = compare(ddjj, ack, expected_period="2026-11")
    assert result["presentacion"] == "Acreditada" and not result["re_presentar"]
    assert result["accion"] == "Omitir presentación duplicada" and compare(ddjj, ack, expected_period="2026-11") == result
    assert result["resultado_ddjj"] == "Saldo a pagar informado" and result["pago"] == "Por verificar"
    assert digest not in json.dumps(result)
    assert compare(ddjj, ack.replace(digest, "b"*32))["presentacion"] == "No acreditada"
    assert compare(ddjj.replace("$ 50,00", "$ 51,00", 1), ack)["presentacion"] == "No acreditada"
    assert compare(ddjj, ack, expected_period="2026-10")["presentacion"] == "No acreditada"

    historical = ddjj.replace(
        "Saldo técnico a favor de ARCA   $ 50,00\n Saldo a favor",
        "Determinación de la posición mensual\n Saldo técnico a favor de ARCA   $ 50,00\n Saldo a favor"
    ).replace(
        " Total de retenciones, percepciones y pagos a cuenta neto de restituciones   $ 2,00\n", ""
    ).replace("Saldo de impuesto a favor de ARCA   $ 40,00", "Saldo de impuesto a favor de ARCA   $ 42,00")
    assert compare(historical, ack)["resultado_ddjj"] == "Saldo a pagar informado"
    assert compare(historical.replace("$ 42,00", "$ 40,00"), ack)["presentacion"] == "No acreditada"
    assert compare(historical.replace("Saldo de impuesto", "Ajuste desconocido $ 0,00\n Saldo de impuesto"),
                   ack)["presentacion"] == "No acreditada"
    assert compare(historical.replace("Determinación de la posición mensual", ""),
                   ack)["presentacion"] == "No acreditada"


def test_expanded_panel_can_have_a_technical_debit_and_a_final_credit():
    digest = "b" * 32
    final = "Saldo de libre disponibilidad a favor del contribuyente del período $ 15,00"
    ddjj = DDJJ.split("  Saldo técnico")[0] + f"""
 F.2051 V.100 {digest}
 Total del débito fiscal del período $ 100,00
 Total del crédito fiscal del período $ 40,00
 Saldo técnico a favor del contribuyente del período anterior $ 10,00
 Saldo técnico a favor de ARCA $ 50,00
 Saldo técnico a favor de ARCA $ 50,00
 Saldo a favor de libre disponibilidad del período anterior neto de usos $ 40,00
 Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ 25,00
 {final}
 """
    ack = ACK + f"Verificador de integridad (algorítmo MD5)\n[{digest}]\n"
    report = compare(ddjj, ack, expected_sequence="original")
    assert report["presentacion"] == "Acreditada" and report["resultado_ddjj"] == "Saldo a favor informado"
    assert report["pago"] == "Por verificar" and not report["re_presentar"]
    for changed in (
        ddjj + "\nSaldo de impuesto a favor de ARCA $ 0,00",
        ddjj + "\nSaldo de impuesto a favor de ARCA sin importe",
        ddjj + "\n" + final,
        ddjj.replace("$ 15,00", "$ 14,99"),
        ddjj.replace("$ 50,00", "$ 51,00", 1),
        ddjj.replace(final, ""),
    ):
        assert compare(changed, ack)["presentacion"] == "No acreditada"
    assert compare(ddjj, ack.replace(digest,"c"*32))["presentacion"] == "No acreditada"


def test_expanded_technical_credit_stays_separate_from_final_free_credit():
    digest = "a" * 32
    return_text = DDJJ.split("  Saldo técnico")[0] + f"""
 F.2051 V.100 {digest}
 Total del débito fiscal del período $ 30,00
 Total del crédito fiscal del período $ 40,00
 Saldo técnico a favor del contribuyente del período anterior $ 10,00
 Saldo técnico a favor del contribuyente $ 20,00
 Saldo técnico a favor de ARCA $ 0,00
 Saldo técnico a favor del contribuyente $ 20,00
 Saldo a favor de libre disponibilidad del período anterior neto de usos $ 8,00
 Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ 2,00
 Saldo de libre disponibilidad a favor del contribuyente del período $ 10,00
 """
    receipt = ACK + f"Verificador de integridad (algorítmo MD5)\n[{digest}]\n"
    outcome = compare(return_text, receipt)
    assert outcome["presentacion"] == "Acreditada" and outcome["resultado_ddjj"] == "Saldo a favor informado"
    assert outcome["pago"] == "Por verificar" and not outcome["re_presentar"]
    for broken in (
        return_text.replace("contribuyente $ 20,00", "contribuyente $ 21,00", 1),
        return_text.replace("ARCA $ 0,00", "ARCA $ 1,00"),
        return_text.replace("del período $ 10,00", "del período $ 30,00"),
        return_text.replace("contribuyente $ 20,00", "contribuyente $", 1),
    ):
        assert compare(broken, receipt)["presentacion"] == "No acreditada"
