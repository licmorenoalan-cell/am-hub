"""Offline acceptance runner. Starts its own loopback portal; accepts no URL."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from http.cookies import SimpleCookie
from pathlib import Path
import sched
from tempfile import TemporaryDirectory
from threading import Thread
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from am_hub_fiscal_pilot import Proof
from am_hub_fiscal_source_contract import Channel
from am_hub_fiscal_worker import SuspendedInput


@contextmanager
def fixture_portal(candidate, screen="ok", *, provision="recorded"):
    if provision not in {"recorded", "unpaid_without_vep"}:
        raise ValueError("Resultado ficticio no admitido.")
    key = candidate.key
    record = dict(holder=key.holder, period=key.period, tax=key.tax, jurisdiction=key.jurisdiction,
                  amount=str(candidate.balance), expires="2026-12-27", ref="DEMO-RECIBO",
                  qr="FAKE-QR-NOT-PAYABLE", kind="vep", medium="QR")
    if provision == "unpaid_without_vep":
        record = {**{k: record[k] for k in ("holder", "period", "tax", "jurisdiction", "amount")},
                  "kind": "no_active_vep", "status": "unpaid"}
    artifact = json.dumps(record, sort_keys=True).encode()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            requests.append(url.path)
            if screen in {"login", "mfa"}:
                marker = "signin" if screen == "login" else "second-factor"
                body = f'<form data-fixture="{marker}"><label>Acceso ficticio</label></form>'.encode()
            elif screen == "changed":
                body = b'<main data-fixture="unexpected-v2">Vista distinta</main>'
            elif url.path == "/evidence":
                marker = SimpleCookie(self.headers.get("Cookie", ""))
                if "fixture_session" not in marker or marker["fixture_session"].value != "demo":
                    self.send_error(403)
                    return
                if parse_qs(url.query) != {k: [v] for k, v in record.items()
                                           if k in ("holder", "period", "tax", "jurisdiction")}:
                    self.send_error(404)
                    return
                body = artifact
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Disposition", 'attachment; filename="evidence-fixture.json"')
                self.end_headers()
                self.wfile.write(body)
                return
            elif url.path == "/lookup":
                expected = {k: [v] for k, v in record.items() if k in ("holder", "period", "tax", "jurisdiction")}
                if parse_qs(url.query) != expected:
                    self.send_error(404)
                    return
                from html import escape
                body = (f'<main data-fixture="lookup-v1"><a data-fixture="download" '
                        f'href="/evidence?{escape(url.query, quote=True)}">Descargar evidencia ficticia</a></main>').encode()
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.set_cookie_fixture()
            self.end_headers()
            self.wfile.write(body)

        def set_cookie_fixture(self):
            # Only a locally issued, valueless fixture session marker.
            if screen == "ok":
                self.send_header("Set-Cookie", "fixture_session=demo; HttpOnly; SameSite=Strict; Path=/")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server, requests
        finally:
            server.shutdown()
            thread.join()


class FixtureBrowser:
    channel = Channel.PERMITTED_BROWSER
    source = "fixture:loopback-browser"

    def __init__(self, server, chrome=None):
        if not isinstance(server, ThreadingHTTPServer) or server.server_address[0] != "127.0.0.1":
            raise ValueError("Solo se admite el portal creado dentro de la prueba.")
        self.origin = f"http://127.0.0.1:{server.server_port}"
        self.chrome = chrome

    def read(self, key, day):
        from playwright.sync_api import Error, sync_playwright

        fields = dict(holder=key.holder, period=key.period, tax=key.tax, jurisdiction=key.jurisdiction)
        query = urlencode(fields)
        with TemporaryDirectory(prefix="fiscal-test-profile-") as profile, sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                profile, executable_path=self.chrome, headless=True, accept_downloads=True,
                service_workers="block",
                args=["--disable-background-networking", "--no-first-run"],
            )
            try:
                allowed = {self.origin + "/lookup?" + query, self.origin + "/evidence?" + query}
                ctx.route("**/*", lambda route: route.continue_()
                          if route.request.url in allowed and route.request.method == "GET" else route.abort())
                page = ctx.pages[0]
                response = page.goto(self.origin + "/lookup?" + query, timeout=6000)
                if page.locator('[data-fixture="signin"],[data-fixture="second-factor"]').count():
                    raise SuspendedInput("Login o segundo factor pendiente; no se ingresaron credenciales.")
                lookup = page.locator('main[data-fixture="lookup-v1"]')
                link = lookup.locator('a[data-fixture="download"]')
                if (not response or not response.ok or lookup.count() != 1 or link.count() != 1 or
                    link.get_attribute("href") != "/evidence?" + query):
                    raise SuspendedInput("Pantalla o contrato de descarga distintos a la prueba; revisar.")
                with page.expect_download(timeout=6000) as pending:
                    link.click(timeout=6000)
                item = pending.value
                path = Path(item.path())
                if path.stat().st_size > 8192:
                    raise SuspendedInput("Tamaño de evidencia inesperado.")
                raw = path.read_bytes()
                data = json.loads(raw)
                if not all(data.get(k) == v for k, v in fields.items()):
                    raise SuspendedInput("El archivo no corresponde al titular o período consultado.")
                amount = Decimal(data["amount"])
                if not amount.is_finite() or amount <= 0:
                    raise SuspendedInput("Importe fuera del contrato de prueba.")
                ref = "fixture:sha256:" + sha256(raw).hexdigest()
                if data.get("kind") == "no_active_vep" and data.get("status") == "unpaid":
                    if set(data) != {*fields, "kind", "status", "amount"}:
                        raise SuspendedInput("Constancia ficticia contradictoria sobre ausencia de VEP.")
                    return (Proof(key, "no_active_vep", ref, amount, day, status="unpaid"),)
                if (data.get("kind") != "vep" or data.get("medium") != "QR"
                        or data.get("qr") != "FAKE-QR-NOT-PAYABLE"):
                    raise SuspendedInput("Estado de VEP fuera del contrato ficticio.")
                return (Proof(key, "vep", ref,
                              amount, day, date.fromisoformat(data["expires"]), medium="QR",
                              status="recorded"),)
            except (Error, ValueError, KeyError, TypeError, ArithmeticError, OSError):
                raise SuspendedInput("No se pudo verificar la descarga del portal ficticio.") from None
            finally:
                ctx.close()


def timed_ticks(callbacks):
    """Ephemeral wall clock driver, never registers a service or crontab."""
    scheduler = sched.scheduler(time.time, time.sleep)
    first = time.time() + .25
    for i, callback in enumerate(callbacks):
        scheduler.enterabs(first + i, 1, callback)
    scheduler.run()
