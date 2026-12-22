from datetime import date

import pytest

from am_hub_fiscal_supervised_intake import Case, assess
from am_hub_fiscal_supervised_observation import reconcile_observation


def test_agip_historical_receipt_stays_pending_sequence():
    case = Case("demo","00000000019","2026-10",("IIBB","CABA"),date(2026,11,15),"1234567","original")
    text = """Acuse de Presentación
Formulario: 5220 v100 -IIBB Ciudad
CUIT: 00-00000001-9
Impuesto: 5100 IIBB
Periodo: 10/2026
Nro. de Transacción: 1234567
"""
    row = assess(case,receipt=text)
    assert row["state"] == "matched_receipt_sequence_pending"
    assert row["presentation"] == "unverified" and row["payment"] == "not_verified"
    assert assess(case,receipt=text.replace("1234567","2234567"))["state"] == "needs_review"
    assert assess(case,receipt=text+"Borrador")["state"] == "needs_review"


@pytest.mark.parametrize("tax,source,installment", [("AUTONOMOS","CCMA",None),("GANANCIAS","SCT","3")])
def test_transcript_reconciles_balance_but_requires_distinct_payment(tax,source,installment):
    case = Case("demo","00000000019","2026-10",(tax,"NACIONAL"),date(2026,11,15),"123456789","cuota")
    observed = dict(source=source,tax=tax,period=case.period,cuit=case.cuit,reference=case.reference,
                    legal_due="2026-11-15",observed_on="2026-11-18",source_sha256="a"*64,
                    balance="4.00",balance_kind="debt",installment=installment,
                    vep=dict(reference=case.reference,status="issued",expires_on="2026-11-22",sha256="b"*64),
                    payment=None)
    first = reconcile_observation(case,observed)
    assert (first["balance"],first["vep"],first["payment"]) == ("debt","issued","not_verified")
    assert reconcile_observation(case,dict(observed,balance="0.00",balance_kind="zero"))["payment"] == "not_verified"
    payment = dict(reference="OTHER-1",status="imputed",amount="2.00",sha256="c"*64,
                   cuit=case.cuit,tax=tax,period=case.period,installment=installment)
    assert reconcile_observation(case,dict(observed,payment=payment))["payment"]=="operator_observed_imputation"
    for wrong in [dict(period="2026-11"),dict(source="OTHER"),dict(payment=dict(payment,sha256="b"*64)),
                  dict(payment=dict(payment,period="2026-11")),
                  dict(vep=dict(observed["vep"],expires_on="2026-11-17"))]:
        with pytest.raises(ValueError):
            reconcile_observation(case,dict(observed,**wrong))
