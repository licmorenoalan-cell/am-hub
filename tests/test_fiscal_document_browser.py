from dataclasses import replace
from datetime import date, timedelta
import os
from pathlib import Path

import pytest

from am_hub_fiscal_document_browser import Document, FixtureBrowserDocuments, ReadGrant, Scope
from am_hub_fiscal_worker import SuspendedInput


DAY = date(2026,12,22)


@pytest.fixture
def chrome():
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    path = os.environ.get("CHROME_EXECUTABLE","/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if not Path(path).is_file():
        with sync_playwright() as pw:
            path = pw.chromium.executable_path
    if not Path(path).is_file():
        pytest.skip("Chromium de prueba no instalado.")
    return path


@pytest.mark.parametrize("service,kind",[("IVA-F2051","acuse"),("SIFERE-CM03","ddjj"),
    ("ARBA-LOCAL","acuse"),("AGIP-ESICOL","ddjj"),("CCMA","constancia")])
def test_read_exact_document_via_headless_browser(service,kind,chrome):
    scope=Scope("00000000019","2026-11",service,"DEMO-001")
    doc=Document(scope,kind,b"synthetic")
    reader=FixtureBrowserDocuments(scope,doc,chrome=chrome)
    assert reader.read(scope,ReadGrant(scope,frozenset({kind}),DAY),kind,DAY)==doc
    assert reader.downloads==1


def test_grant_must_match_before_browser_launch():
    scope=Scope("00000000019","2026-11","IVA-F2051","DEMO-001")
    reader=FixtureBrowserDocuments(scope,Document(scope,"acuse",b"synthetic"),chrome="/not-a-browser")
    for grant in (ReadGrant(scope,frozenset({"ddjj"}),DAY),
                  ReadGrant(scope,frozenset({"acuse"}),DAY-timedelta(days=1))):
        with pytest.raises(SuspendedInput,match="autorización exacta"):
            reader.read(scope,grant,"acuse",DAY)
    assert reader.downloads==0


def test_portal_stops_on_wrong_scope_mfa_and_captcha(chrome):
    scope=Scope("00000000019","2026-11","IVA-F2051","DEMO-001")
    doc=Document(scope,"acuse",b"synthetic")
    grant=ReadGrant(scope,frozenset({"acuse"}),DAY)
    for visible,state in ((replace(scope,cuit="00000000022"),"ready"),(replace(scope,period="2026-10"),"ready"),
                          (replace(scope,service="ARBA-LOCAL"),"ready"),(scope,"mfa"),(scope,"captcha")):
        reader=FixtureBrowserDocuments(visible,doc,state=state,chrome=chrome)
        with pytest.raises(SuspendedInput):
            reader.read(scope,grant,"acuse",DAY)
        assert reader.downloads==0
    mismatch=FixtureBrowserDocuments(scope,replace(doc,scope=replace(scope,reference="DEMO-002")),chrome=chrome)
    with pytest.raises(SuspendedInput,match="evidencia descargada"):
        mismatch.read(scope,grant,"acuse",DAY)
