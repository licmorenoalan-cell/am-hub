from datetime import date, datetime
from dataclasses import replace
import os
from pathlib import Path

import pytest

from am_hub_fiscal_pilot import demo_cases
from am_hub_fiscal_source_contract import Channel, OfflineAcquisition, ReadGrant
from am_hub_fiscal_worker import tick
from scripts.fiscal_browser_fixture import FixtureBrowser, fixture_portal, timed_ticks


DAY = date(2026, 12, 21)


def clock():
    return datetime.fromisoformat("2026-12-21T09:00:00-03:00")


@pytest.fixture
def candidate():
    return replace(demo_cases()[0], evidence=())


@pytest.fixture
def chrome():
    pytest.importorskip("playwright")
    executable = os.environ.get("CHROME_EXECUTABLE",
                                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if not Path(executable).is_file():
        pytest.skip("Set CHROME_EXECUTABLE to run the offline browser acceptance test.")
    return executable


def make_adapter(candidate, client, *, grant=True):
    grants = (ReadGrant(Channel.PERMITTED_BROWSER, candidate.key, client.source, DAY),) if grant else ()
    return OfflineAcquisition((candidate,), client, grants)


def test_two_timed_browser_reads_reconcile_without_duplicate_or_secrets(tmp_path, candidate, chrome):
    path = tmp_path / "fiscal-fixture-browser.sqlite3"
    traces = []
    with fixture_portal(candidate) as (server, requests):
        def dispatch():
            client = FixtureBrowser(server, chrome)
            traces.append(tick(path, make_adapter(candidate, client), clock=clock))

        timed_ticks((dispatch, dispatch))
    assert [r["nuevos_eventos"] for r in traces] == [1, 0]
    assert requests == ["/lookup", "/evidence"] * 2
    row = traces[1]["obligaciones"][0]
    assert row["estado"] == "VEP existente · pago por verificar" and row["borrador"] is None
    assert row["referencia_vep"].startswith("fixture:sha256:")
    assert b"FAKE-QR-NOT-PAYABLE" not in path.read_bytes()
    assert b"fixture_session" not in path.read_bytes()


@pytest.mark.parametrize("screen", ["login", "mfa", "changed", "no-grant"])
def test_suspend_without_retry_or_download(tmp_path, candidate, chrome, screen):
    path = tmp_path / "fiscal-fixture-stop.sqlite3"
    with fixture_portal(candidate, screen=screen) as (server, requests):
        client = FixtureBrowser(server, chrome)
        adapter = make_adapter(candidate, client, grant=screen != "no-grant")
        report = tick(path, adapter, clock=clock)
        second = tick(path, make_adapter(candidate, FixtureBrowser(server, chrome)), clock=clock)
    row = report["obligaciones"][0]
    assert row["estado"] == "Suspendido" and row["requiere_revision"]
    assert row["borrador"] is None and "proximo_reintento" not in row
    assert second["nuevos_eventos"] == 0
    assert requests == ([] if screen == "no-grant" else ["/lookup"])


def test_official_and_import_contract_reject_unverified_or_cross_scope(tmp_path, candidate):
    class Fake:
        def read(self, *_):
            pytest.fail("unauthorized adapter was called")

    for i, channel in enumerate((Channel.OFFICIAL_API, Channel.VERIFIED_IMPORT)):
        client = Fake()
        client.channel = channel
        client.source = "fixture:scope"
        other = replace(candidate.key, holder="otro")
        adapter = OfflineAcquisition((candidate,), client, (ReadGrant(channel, other, client.source, DAY),))
        report = tick(tmp_path / f"fiscal-fixture-scope-{i}.sqlite3", adapter, clock=clock)
        assert report["obligaciones"][0]["estado"] == "Suspendido"
