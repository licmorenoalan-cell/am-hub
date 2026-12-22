from dataclasses import replace
from decimal import Decimal

import pytest

from am_hub_fiscal_ccma_consolidated import demo_data, reconcile_fixture
from am_hub_fiscal_browser_draft import FixtureComposer, rehearse
from am_hub_zoho_drafts import ZohoDraftError


def test_ccma_consolidated_is_not_payment_and_does_not_allow_duplicate():
    data = demo_data()
    result = reconcile_fixture(**data)
    assert result["grupos"] == 4 and result["subveps_informados"] == 5
    assert result["total"] == Decimal("100.10")
    assert not result["permite_duplicar"] and result["pago"] == "No verificado"


def test_ccma_requires_period_link_and_group_amounts_not_just_same_total():
    data = demo_data()
    a,b,*other = data["displayed"]
    same_total = (replace(a,amount=a.amount+1),replace(b,amount=b.amount-1),*other)
    for edit in (dict(displayed=same_total), dict(linked_collection_ref="DEMO-CCMA-2"),
                 dict(voucher_cuit="00000000022"), dict(displayed=(a,a,b,*other))):
        with pytest.raises(ValueError):
            reconcile_fixture(**(data | edit))


def test_web_draft_no_recipient_with_attachment_and_no_duplicate_after_readback():
    composer = FixtureComposer()
    args = composer, b"%PDF-DEMO-test", "DEMO-1"
    assert rehearse(*args)==rehearse(*args)
    assert composer.posts == 1 and not composer.sent
    original = composer.drafts["1"]
    for edited in (replace(original,recipients=("fixture@example.com",)),replace(original,attachments=())):
        composer.drafts["1"] = edited
        with pytest.raises(ZohoDraftError):
            rehearse(*args)
    composer.sent["1"] = original
    with pytest.raises(ZohoDraftError):
        rehearse(*args)
    assert composer.posts == 1
