from dataclasses import replace
import json
import pytest

from am_hub_fiscal_import_review import LAYOUTS, LotReceiptFixture, ReceiptFixture, review
from am_hub_fiscal_loadfiles import demo_artifacts,demo_retenciones
from am_hub_fiscal_arba_batch import demo_arba_batches


@pytest.mark.parametrize("route,inputs",list(zip(LAYOUTS,(*demo_artifacts(),demo_retenciones(),*demo_arba_batches()))))
def test_documented_input_and_separate_receipt_per_scope(route, inputs):
    record, expected=inputs
    expected=dict(expected,declaracion_fixture=dict(secuencia=0,saldo="231.65",credito="0.00"))
    raw, manifest, initial=review(route,record,expected)
    dest=dict(manifest["contexto"],modo="SOLO_FIXTURES",pantalla=LAYOUTS[route][1],sha256=manifest["sha256"])
    if route.startswith("arba_"):
        dest["archivo"] = manifest["archivo"]
        with pytest.raises(ValueError,match="Destino"):
            review(route,record,expected,destination=dict(dest,archivo="otro.ZIP"))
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
        review(route,record,expected,destination=dict(dest,jurisdiccion="999"))


def test_arba_retention_file_cannot_be_loaded_as_perception():
    with pytest.raises(ValueError,match="tipo de lote"):
        review("arba_percepciones",*demo_arba_batches()[0])


def test_arba_acceptance_requires_exact_lot_and_is_independent_from_ddjj():
    record,expected=demo_arba_batches()[1]
    route="arba_percepciones"
    expected=dict(expected,declaracion_fixture=dict(secuencia=0,saldo="0.00",credito="2.50"))
    _,manifest,_=review(route,record,expected)
    context=manifest["contexto"]
    dest=dict(context,modo="SOLO_FIXTURES",pantalla=LAYOUTS[route][1],sha256=manifest["sha256"],archivo=manifest["archivo"])
    lot=LotReceiptFixture(context,"P",manifest["archivo"],manifest["sha256"],"aceptado",
                          "DEMO-LOTE-1",2,"10.34",0)
    receipt=ReceiptFixture(context,"R-606M",0,"DEMO-ACUSE-1",True,"0.00","2.50")
    lot_only=review(route,record,expected,destination=dest,lot_receipts=(lot,))[2]
    ddjj_only=review(route,record,expected,destination=dest,receipts=(receipt,))[2]
    assert lot_only["lote"].startswith("Aceptación conciliada") and lot_only["presentacion"]=="No acreditada"
    assert ddjj_only["lote"]=="Aceptación no acreditada" and ddjj_only["presentacion"].startswith("Acuse conciliado")
    assert lot_only["pago"]=="No verificado" and lot_only["borrador"]=="No verificado"
    assert review(route,record,expected,destination=dest,receipts=(lot,),lot_receipts=(receipt,))[2]["lote"].startswith("Revisión humana")
    for wrong in ((lot,lot), (replace(lot,rejected=1),), (replace(lot,state="pendiente"),),
                  (replace(lot,rows=1),), (replace(lot,net="10.35"),), (replace(lot,kind="R"),),
                  (replace(lot,sha256="a"*64),), (replace(lot,filename="otro.ZIP"),),
                  (replace(lot,context=dict(context,cuit="00000000008")),)):
        assert review(route,record,expected,destination=dest,lot_receipts=wrong)[2]["lote"].startswith("Revisión humana")


def test_arba_pilot_screen_distinguishes_lot_acceptance_from_filing():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string("""
import streamlit as st
from am_hub_fiscal_pilot_ui import render
st.session_state.role = "admin_general"
render(st)
""").run()
    app.checkbox[2].check().run()
    app.selectbox[0].select("Lote aceptado").run()
    assert not app.exception and "sin carga real" in app.json[0].value and "No acreditada" in app.json[0].value
    app.selectbox[0].select("Solo acuse DDJJ").run()
    assert not app.exception
    result = json.loads(app.json[0].value)
    assert result["lote"] == "Aceptación no acreditada"
    assert "sin presentación real" in result["presentacion"]


def test_cm03_rounding_is_explicit_and_not_claimed_as_final_balance():
    record, expected=demo_artifacts()[0]
    _, manifest, _=review("cm03",record,dict(expected,impuesto_sin_ajustes_control="31.50"))
    assert manifest["impuesto_sin_ajustes_control"]=="31.50"
    with pytest.raises(ValueError,match="redondeo"):
        review("cm03",record,dict(expected,impuesto_sin_ajustes_control="31.51"))
