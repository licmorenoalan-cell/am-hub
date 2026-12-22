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
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            executable = pw.chromium.executable_path
        if not Path(executable).is_file():
            if os.environ.get("CI"):
                pytest.fail("Falta Chromium para el ensayo fiscal obligatorio en CI.")
            pytest.skip("Instalá Chromium con Playwright o configurá CHROME_EXECUTABLE.")
    return executable


def make_adapter(candidate, client, *, grant=True):
    grants = (ReadGrant(Channel.PERMITTED_BROWSER, candidate.key, client.source, DAY),) if grant else ()
    return OfflineAcquisition((candidate,), client, grants)


def test_dedicated_browser_state_persists_across_login_outage_and_restart(tmp_path, candidate, chrome):
    from datetime import timedelta
    from am_hub_fiscal_browser_worker import BrowserJournal
    tmp_path.chmod(0o700)
    candidate = replace(candidate,key=replace(candidate.key,holder="DEMO-BROWSER"))
    mode = ["login"]
    now = clock()
    with fixture_portal(candidate, lambda: mode[0]) as (server, requests):
        adapter = FixtureBrowser(server, chrome)
        args = ("00000000019", candidate.key, adapter)
        assert BrowserJournal(tmp_path.resolve()).tick(*args,now) == "sesion_pausada"
        mode[0] = "outage"
        assert BrowserJournal(tmp_path.resolve()).tick(*args,now) == "sesion_pausada"
        assert requests == ["/lookup"]
        assert BrowserJournal(tmp_path.resolve()).tick(*args,now,resume=True) == "reintento_programado"
        mode[0] = "ok"
        assert BrowserJournal(tmp_path.resolve()).tick(*args,now) == "reintento_programado"
        assert BrowserJournal(tmp_path.resolve()).tick(*args,now+timedelta(minutes=2)) == "verificado"
        assert BrowserJournal(tmp_path.resolve()).tick(*args,now+timedelta(minutes=3)) == "verificado"
        assert requests.count("/evidence")==1
        assert BrowserJournal(tmp_path.resolve()).status()["evidencias"]==1
        assert len(list(tmp_path.glob("perfil-*")))==1
        with pytest.raises(ValueError,match="otro titular"):
            BrowserJournal(tmp_path.resolve()).tick(args[0],replace(candidate.key,holder="DEMO-OTRO"),adapter,now)


def test_dedicated_browser_never_downloads_for_wrong_visible_holder(tmp_path, candidate, chrome):
    from am_hub_fiscal_browser_worker import BrowserJournal
    tmp_path.chmod(0o700)
    candidate = replace(candidate,key=replace(candidate.key,holder="DEMO-BROWSER"))
    work = BrowserJournal(tmp_path.resolve())
    with fixture_portal(candidate, "wrong_holder") as (server, requests):
        for cuit in ("00000000019","00000000021"):
            assert work.tick(cuit,candidate.key,FixtureBrowser(server,chrome),clock()) == "revision_requerida"
        assert "/evidence" not in requests and len(list(tmp_path.glob("perfil-*")))==2


def test_admin_browser_smoke_exposes_verified_pause_and_download(chrome,monkeypatch):
    import json
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("AMHUB_FIXTURE_CHROME",chrome)
    deadline = 25
    app = AppTest.from_string("""
import streamlit as st
from am_hub_fiscal_pilot_ui import render
st.session_state.role = "admin_general"
render(st)
""",default_timeout=deadline).run()
    app.button[0].click().run(timeout=deadline)
    assert not app.exception
    report = json.loads(app.json[0].value)
    assert report["pausa"] == report["reinicio_sin_permiso"] == "sesion_pausada"
    assert report["reanudacion"] == "verificado" and report["descargas"] == 1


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
