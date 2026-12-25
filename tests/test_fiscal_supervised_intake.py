from datetime import date

import pytest

from am_hub_fiscal_card_schedule import demo_config
from am_hub_fiscal_supervised_intake import Case, assess, inspect, select_case
from test_fiscal_iibb_local_check import ACK, ARBA, CM


def test_existing_card_pins_month_route_and_due():
    demo = demo_config()
    args = dict(client=demo["client_id"], profile=demo["profile_id"], cuit=demo["profiles"][0]["cuit"],
                card=demo["card_ids"][0], period="2026-11", route=("IVA","NACIONAL"), reference="123456789",
                sequence="original", clients=demo["clients"], profiles=demo["profiles"], cards=demo["cards"],
                fixture=True)
    assert select_case(**args).legal_due.year == 2026
    for change in ({"period":"2026-10"},{"route":("IIBB","COMARB")},{"sequence":"cuota"},{"card":"OTHER"}):
        with pytest.raises(ValueError):
            select_case(**dict(args,**change))


@pytest.mark.parametrize("route,expected", [
    (("IVA","NACIONAL"),"awaiting_evidence"), (("IIBB","COMARB"),"needs_review"),
    (("IIBB","BUENOS AIRES"),"review_notice"), (("IIBB","CABA"),"manual_layout_review"),
    (("MONOTRIBUTO","NACIONAL"),"separate_portal_balance_review"),
    (("AUTONOMOS","NACIONAL"),"separate_portal_balance_review"),
    (("GANANCIAS","NACIONAL"),"separate_portal_balance_review"),
])
def test_routes_keep_payment_vep_and_writer_independent(route,expected):
    seq = "original" if route[0] in {"IVA","IIBB"} else "cuota"
    ref = "9999999991" if route[1] == "COMARB" else "999999990"
    case = Case("card","00000000019","2026-10",route,date(2026,11,15),ref,seq)
    files = {"COMARB":dict(detail=CM,receipt="not a verified SIFERE receipt"),
             "BUENOS AIRES":dict(detail=ARBA,receipt=ACK)}
    report = assess(case,**files.get(route[1],{}))
    assert report["state"] == expected
    assert (report["presentation"] == "document_match") == (route[1] == "BUENOS AIRES")
    assert report["draft"] == "not_authorized" and report["payment"] == "not_verified"


def test_arba_rejects_wrong_case_or_duplicate_pdf(tmp_path):
    case = Case("card","00000000019","2026-11",("IIBB","BUENOS AIRES"), date(2026,12,15),"999999990","original")
    assert assess(case,detail=ARBA,receipt=ACK)["state"] == "needs_review"
    tmp_path.chmod(0o700)
    with pytest.raises(ValueError):
        inspect(case,tmp_path.resolve(),detail="same.pdf",receipt="same.pdf")


def test_sifere_receipt_must_match_cm03_and_does_not_imply_payment():
    case = Case("demo","00000000019","2026-10",("IIBB","COMARB"),date(2026,11,16),
                "9999999991","original","a"*64)
    ticket = """Acuse de recibo de DJ
Organismo Recaudador: SIFERE CONVENIO MULTILATERAL
Formulario: 5866 v600 - CM PRESENTACION Y
                  PAGO
CUIT: 00-00000001-9
Período: 2026-10
Nro. de Transacción: 9999999991
Fecha de presentación: 2026-11-03 Hora: 11:23:45
"""
    assert assess(case,receipt=ticket)["state"] == "matched_receipt_detail_pending"
    assert assess(case,detail=CM)["state"] == "separate_receipt_required"
    matched = assess(case,detail=CM,receipt=ticket)
    assert matched["presentation"] == "document_match" and matched["totals_correlated"]
    assert matched["payment"] == matched["vep"] == "not_verified" and matched["draft"] == "not_authorized"
    wrapped = ticket.replace("SIFERE CONVENIO MULTILATERAL", "SIFERE CONVENIO\n MULTILATERAL").replace(
        "CM PRESENTACION Y\n                  PAGO", "CM PRESENTACION\n Y PAGO")
    assert assess(case, receipt=wrapped)["state"] == "matched_receipt_detail_pending"
    assert assess(case, detail=CM, receipt=wrapped) == matched
    assert assess(case, receipt=wrapped.replace("MULTILATERAL", "LOCAL"))["state"] == "needs_review"
    for changed in (ticket.replace("2026-10","2026-11"),ticket.replace("9999999991","9999999992"),
                    ticket + "\nRechazado",ticket + "\nNro. de Transacción: 9999999991",
                    ticket.replace("00-00000001-9","00-00000002-7")):
        assert assess(case,detail=CM,receipt=changed)["presentation"] == "unverified"
    assert assess(case,detail=CM.replace("secuencia: original","secuencia: rectificativa 1"),
                  receipt=ticket)["presentation"] == "unverified"
