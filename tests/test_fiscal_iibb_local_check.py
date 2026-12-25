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
Nº Formulario: 5866
Estado: PRESENTADA
Datos Presentación Arca: DDJJ presentada el 03/11/2026 - 11:23:45 ante ARCA, Nº de Transacción: 9999999991
jurisdicciones incluidas
jurisdicción anticipo impuesto determinado valores restan valores suman a favor contribuyente a favor fisco a pagar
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


# Synthetic official-schema examples only; no real identifiers or account data.
SIFERE_ACK = """Acuse de recibo de DJ
Organismo Recaudador: SIFERE CONVENIO MULTILATERAL
Formulario: 5866 v600 - CM PRESENTACION Y PAGO
CUIT: 00-00000001-9
Período: 2026-10
Nro. de Transacción: 9999999991
Fecha de presentación: 2026-11-03 Hora: 11:23:45
"""


def cm_pair(detail=CM, receipt=SIFERE_ACK, **changes):
    from datetime import date
    from am_hub_fiscal_iibb_local_check import check_cm03_pair
    pins = dict(expected_cuit="00000000019", expected_period="2026-10",
                expected_transaction="9999999991", expected_sequence="original",
                observed_on=date(2026,11,4))
    return check_cm03_pair(detail, receipt, **dict(pins, **changes))


def test_cm03_plain_layout_and_version_qualified_pair():
    # Wrapped labels and the different extraction order of the same official
    # jurisdiction heading are accepted, but not an unrecognized header.
    layout = CM.replace("Nº Formulario:", "       Nº Formulario:").replace(
        "Estado: PRESENTADA", "Sede: 901                         Estado: PRESENTADA").replace(
        "jurisdicción anticipo impuesto determinado valores restan valores suman a favor contribuyente a favor fisco a pagar",
        "jurisdicción   anticipo   valores restan  valores suman a favor a favor fisco a pagar\n impuesto  contribuyente\n determinado")
    receipt = SIFERE_ACK.replace("SIFERE CONVENIO MULTILATERAL", "SIFERE CONVENIO\n MULTILATERAL").replace(
        "CM PRESENTACION Y PAGO","CM PRESENTACION\n Y\n PAGO")
    assert cm_pair() == cm_pair(layout, receipt)
    assert cm_pair(CM.replace("5866","5866 v600")) == cm_pair()
    assert cm_pair(CM.replace("secuencia: original", "secuencia: rectificativa 1"),
                   expected_sequence="rectificativa 1")[2] == "Conciliado"


@pytest.mark.parametrize("old,new",[
    ("03/11/2026","31/10/2026"),              # filing on the last day of the period
    ("03/11/2026","03/10/2026"),              # filing within open period
    ("03/11/2026","05/11/2026"),              # beyond approved observation date
    ("03/11/2026","31/11/2026"),              # malformed calendar date
    ("Nº Formulario: 5866","Nº Formulario: 9999"),
    ("Nº Formulario: 5866","Nº Formulario: 5866 v999"),
    ("Nº Formulario: 5866",""),
    ("Estado: PRESENTADA","Estado: Pendiente"),
    ("Estado: PRESENTADA","Estado: Presentada provisional"),
    ("Estado: PRESENTADA",""),
    ("11:23:45","24:00:00"),
    (" - 11:23:45",""),                      # older/unverified layout with no time
    ("anticipo: 202610","anticipo: 202613"),
    ("anticipo: 202610","anticipo: 202609"),
    ("jurisdicción anticipo impuesto determinado valores restan valores suman a favor contribuyente a favor fisco a pagar",
     "jurisdicción anticipo deducciones fisco a pagar"), # cannot assume order
    ("capital $ 90,00","texto sin identificar\ncapital $ 90,00"),
    ("buenos aires $ 80,00","renglón omitido\nbuenos aires $ 80,00"),
])
def test_cm03_pair_holds_wrong_form_status_date_and_table(old,new):
    with pytest.raises(ValueError):
        cm_pair(CM.replace(old,new))


@pytest.mark.parametrize("old,new",[
    ("2026-11-03","2026-11-04"),
    ("11:23:45","11:23:46"),
    ("2026-11-03","2026-10-31"),
    ("2026-11-03","2026-11-05"),
    ("5866 v600","5866 v601"),
    ("5866 v600","5866"),
    ("Fecha de presentación: 2026-11-03 Hora: 11:23:45",""),
    ("2026-10","2026-09"),
])
def test_cm03_pair_holds_wrong_receipt_timestamp_version_period(old,new):
    with pytest.raises(ValueError):
        cm_pair(receipt=SIFERE_ACK.replace(old,new))


@pytest.mark.parametrize("detail_extra,receipt_extra",[
    ("\nNº Formulario: 5866",""),
    ("\nNº Formulario: ",""),
    ("\nEstado: PRESENTADA",""),
    ("\nEstado: PENDIENTE",""),
    ("\nDatos Presentación Arca: texto inválido",""),
    ("\nNº de Transacción: 9999999991",""),
    ("\nanticipo: no identificado",""),
    ("","\nFormulario: 5866 v601"),
    ("","\nEstado: Pendiente"),
    ("","\nFecha de presentación: sin datos"),
    ("","\nFecha de presentación: 2026-11-03 Hora: 11:23:45"),
    ("","\nNro. de Transacción: 9999999991"),
])
def test_cm03_pair_rejects_duplicate_or_malformed_labels(detail_extra,receipt_extra):
    with pytest.raises(ValueError):
        cm_pair(CM+detail_extra,SIFERE_ACK+receipt_extra)


def test_cm03_future_observation_does_not_override_real_clock():
    from datetime import date
    with pytest.raises(ValueError):
        cm_pair(observed_on=date(2099,1,1))


@pytest.mark.parametrize("extra", [
    "\njurisdicciones incluidas\nmisiones $ 10,00 $ 0,00 $ 0,00 $ 0,00 $ 10,00 $ 10,00",
    "\nmisiones $ 10,00 $ 0,00 $ 0,00 $ 0,00 $ 10,00 $ 10,00",
    "\notro total monetario $ 10,00",
    "\nimporte oculto $ .10,00",
    "\nTotal a pagar: no informado",
    "\nDato CUIT: 00-00000002-7",
])
def test_cm03_detail_rejects_trailing_amounts_duplicate_sections_and_hidden_ids(extra):
    with pytest.raises(ValueError):
        cm_pair(CM+extra)


@pytest.mark.parametrize("extra", [
    "\nPresentación no aceptada",
    "\nDDJJ no presentada",
    "\nDeclaración jurada: no\n aprobada",
    "\nPresentación no se ha aceptado",
    "\nDato CUIT: 00-00000002-7",
    "\nimporte $ 0,00",
])
def test_cm03_receipt_rejects_negative_status_hidden_ids_and_monetary_rows(extra):
    with pytest.raises(ValueError):
        cm_pair(receipt=SIFERE_ACK+extra)


@pytest.mark.parametrize("malformed", [".90,00","09,00","0.90,00","90.,00","9.0,00","9,0","90.00","90,000"])
def test_cm03_requires_canonical_argentine_money(malformed):
    with pytest.raises(ValueError):
        cm_pair(CM.replace("$ 90,00","$ "+malformed))


def test_cm03_grouped_thousands_and_generic_footer_still_valid():
    # Grouped thousands are parsed in both detail and aggregate, preserving
    # the exact six column sums; generic legal non-filing instructions are
    # not a denial state.
    detail = CM.replace("$ 90,00","$ 1.090,00").replace("$ 170,00","$ 1.170,00")
    assert cm_pair(detail, SIFERE_ACK+"\nSi no se presenta la declaración, se aplicará la normativa.")[2] == "Conciliado"


@pytest.mark.parametrize("extra", [
    "\nDatos adicionales Estado: No aceptada",
    "\nFecha de recepción: 2026-11-03 Estado: PENDIENTE",
    "\nObservación: DDJJ denegada",
    "\nObservación: Presentación no admitida",
])
def test_cm03_receipt_rejects_structured_or_explicit_denial_anywhere(extra):
    with pytest.raises(ValueError):
        cm_pair(receipt=SIFERE_ACK+extra)


def test_cm03_official_wrapping_and_unrelated_descriptions_not_denials():
    ack = SIFERE_ACK.replace("SIFERE CONVENIO MULTILATERAL","SIFERE CONVENIO\n MULTILATERAL")
    ack += "\nLas consultas históricas sobre presentaciones denegadas se gestionan por separado."
    assert cm_pair(receipt=ack)[2]=="Conciliado"


def test_cm03_rejects_unknown_geography_and_duplicate_aliases_not_exact_account_coverage():
    with pytest.raises(ValueError):
        cm_pair(CM.replace("buenos aires","provincia inventada"))
    with pytest.raises(ValueError):
        cm_pair(CM.replace("buenos aires","caba"))  # duplicate of legacy capital
    # These are real geographic labels but cannot prove which registrations
    # the taxpayer actually holds; the independent SIFERE gate remains mandatory.
    assert cm_pair(CM.replace("buenos aires","misiones"))[2]=="Conciliado"


@pytest.mark.parametrize("extra", [
    "\nResultado: ERROR en la presentación",
    "\nResultado: Fallida",
    "\nLa presentación fue denegada",
    "\nResultado: NO ACEPTADO",
    "\nObservación: ERROR en la presentación",
    "\nObservación: Fallida",
    "\nLa DDJJ ha sido denegada",
    "\nLa declaración jurada no fue admitida",
    "\nLa presentación está pendiente",
    "\nResultado: estado desconocido",
    "\nDatos adicionales Resultado: No aceptado",
])
def test_cm03_explicit_result_or_denial_is_not_document_match(extra):
    for detail,receipt in ((CM+extra,SIFERE_ACK),(CM,SIFERE_ACK+extra)):
        with pytest.raises(ValueError):
            cm_pair(detail,receipt)


def test_cm03_unrelated_hypothetical_legal_text_does_not_invalidate_accepted_layout():
    ack=SIFERE_ACK+"\nSi la presentación hubiera sido denegada, consulte a la autoridad.\n"         "Las consultas históricas por errores de presentación se tramitan por separado.\n"         "Observación: consulte los resultados de su trámite."
    assert cm_pair(receipt=ack)[2]=="Conciliado"
