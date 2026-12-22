from datetime import date
from hashlib import sha256

import pytest

from am_hub_fiscal_external_receipt import review_external_receipt
from am_hub_fiscal_supervised_intake import Case


def test_external_receipt_pins_exact_month_voucher_amount_and_hash_but_never_imputes():
    case = Case("fixture","00000000019","2026-10",("MONOTRIBUTO","NACIONAL"),
                date(2026,10,20),"123456789","cuota")
    image = b"\x89PNG\r\n\x1a\nsynthetic receipt bytes"
    evidence = dict(provider="mercado_pago",period="2026-10",vep="123456789",amount="19.22",
                    paid_on="2026-10-20",sha256=sha256(image).hexdigest())
    def check(receipt, bytes_=image):
        return review_external_receipt(case,expected_amount="19.22",receipt=receipt,file_bytes=bytes_)
    result = check(evidence)
    assert result["payment"] == "external_receipt_matched" and result["fiscal_imputation"]=="not_verified"
    assert result["vep"]=="existing_no_reissue" and result["draft"]=="not_authorized"
    for key,value in [("period","2026-11"),("vep","123456780"),("amount","19.23"),("sha256","a"*64)]:
        with pytest.raises(ValueError):
            check(dict(evidence,**{key:value}))
    with pytest.raises(ValueError):
        check(evidence,image+b"x")
