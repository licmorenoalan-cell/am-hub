import json

import pytest

from am_hub_fiscal_iibb_local_check import arba, cm03, summarize

ACK = """declaracion jurada
impuesto sobre los ingresos brutos
datos de la dj
formulario:
tipo de dj:
regimen:
nro. de comprobante:
fecha de imputacion:
c.u.i.t.:
tipo de presentacion:
periodo:
monto a pagar/ saldo a favor:
constancia de presentacion de dj
el presente comprobante es valido ante cualquier requerimiento/ presentacion que deba efectuarse
con el mismo ante terceros.
agencia de recaudacion
provincia de buenos aires
r-606m
original
mensual
999999990
03/11/2026
00-00000001-9
obligacion principal
2026 / 10
$-150,00
"""
ARBA = """comprobante declaracion jurada
saldo de la dj (id - art. 208, etc.)
r-606m
00-00000001-9
demo
999999990
original
cerrada
15/11/2026
03/11/2026
10/2026
$-150,00
$0,00
$340,00
$125,00
$0,00
$0,00
$125,00
"""
CM = """convenio multilateral
cuit: 00-00000001-9     verificador: 999999
anticipo: 202610
secuencia: original
ddjj presentada el 03/11/2026 nro de transacción: 9999999991
jurisdicciones incluidas
jurisdicción anticipo deducciones fisco a pagar
capital $ 90,00  $ 0,00  $ 0,00  $ 0,00  $ 90,00  $ 90,00
buenos aires $ 80,00  $ 0,00  $ 0,00  $ 0,00  $ 80,00  $ 80,00
totales $ 170,00  $ 0,00  $ 0,00  $ 0,00  $ 170,00  $ 170,00
total a pagar: $ 170,00
"""


def test_arba_pins_identity_period_date_transaction_and_own_balance_row():
    good = arba(ARBA, ACK)
    for r in (ACK.replace("999999990", "999999991"), ACK.replace("2026 / 10", "2026 / 11"),
              ACK.replace("00-00000001-9", "00-00000002-7"), ACK.replace("03/11/2026", "04/11/2026")):
        with pytest.raises(ValueError):
            arba(ARBA, r)
    assert good[2] == "Conciliado"
    revision = arba(ARBA.replace("$-150,00", "$-125,00"), ACK)
    assert summarize([good, revision])[0]["saldos"] == "Revisión de saldo"


def test_cm03_requires_detail_and_reconciles_aggregate_without_confusing_payment():
    item = cm03(CM)
    other = cm03(CM.replace("total a pagar: $ 170,00", "total a pagar: $ 190,00"))
    assert other[2] == "Revisión de saldo"
    with pytest.raises(ValueError):
        cm03("Listado de declaraciones 202610 · Presentada · 9999999991")
    with pytest.raises(ValueError):
        cm03(CM.replace("buenos aires", "capital"))
    summary = summarize([item, item])
    assert len(summary) == 1 and summary[0]["casos"] == 1 and summary[0]["pago"] == "Por verificar"
    assert all(token not in json.dumps(summary) for token in ("00-00000001-9", "9999999991", "170,00"))
