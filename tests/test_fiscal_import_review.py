from dataclasses import replace
import pytest

from am_hub_fiscal_import_review import LAYOUTS, ReceiptFixture, review
from am_hub_fiscal_loadfiles import demo_artifacts,demo_retenciones


@pytest.mark.parametrize("route,inputs",list(zip(LAYOUTS,(*demo_artifacts(),demo_retenciones()))))
def test_documented_input_and_separate_receipt_per_scope(route, inputs):
    record, expected=inputs
    expected=dict(expected,declaracion_fixture=dict(secuencia=0,saldo="231.65",credito="0.00"))
    raw, manifest, initial=review(route,record,expected)
    dest=dict(manifest["contexto"],modo="SOLO_FIXTURES",pantalla=LAYOUTS[route][1],sha256=manifest["sha256"])
    exact=ReceiptFixture(manifest["contexto"],LAYOUTS[route][2],0,"DEMO-ACUSE-TEST",True,"231.65","0.00")
    assert initial["presentacion"]=="No acreditada" and raw
    exact_result=review(route,record,expected,destination=dest,receipts=(exact,))[2]
    assert exact_result["presentacion"].startswith("Acuse conciliado")
    assert (exact_result["portal"],exact_result["pago"],exact_result["borrador"])==(
        "No consultado","No verificado","No verificado")
    for bad in (replace(exact,sequence=1),replace(exact,balance="0.00"), replace(exact,accepted=False),
                replace(exact,context=dict(exact.context,periodo="2026-12"))):
        assert review(route,record,expected,destination=dest,receipts=(bad,))[2]["presentacion"].startswith("Revisión humana")
    with pytest.raises(ValueError,match="Destino"):
        review(route,record,expected,destination=dict(dest,jurisdiccion="902"))


def test_cm03_rounding_is_explicit_and_not_claimed_as_final_balance():
    record, expected=demo_artifacts()[0]
    _, manifest, _=review("cm03",record,dict(expected,impuesto_sin_ajustes_control="31.50"))
    assert manifest["impuesto_sin_ajustes_control"]=="31.50"
    with pytest.raises(ValueError,match="redondeo"):
        review("cm03",record,dict(expected,impuesto_sin_ajustes_control="31.51"))
