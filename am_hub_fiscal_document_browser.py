"""Strict browser document contract; concrete transport uses intercepted fixtures only."""
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
from html import escape
from pathlib import Path
import re
from typing import Protocol

from am_hub_fiscal_worker import SuspendedInput

SERVICES = {
    "IVA-F2051": {"ddjj", "acuse"}, "SIFERE-CM03": {"ddjj", "acuse"},
    "ARBA-LOCAL": {"ddjj", "acuse"}, "AGIP-ESICOL": {"ddjj", "acuse"},
    "CCMA": {"constancia", "vep"},
}
ORIGIN = "http://127.0.0.1:19627"


@dataclass(frozen=True)
class Scope:
    cuit: str
    period: str
    service: str
    reference: str


@dataclass(frozen=True)
class ReadGrant:
    scope: Scope
    kinds: frozenset
    expires: date


@dataclass(frozen=True)
class Document:
    scope: Scope
    kind: str
    payload: bytes


class BrowserDocuments(Protocol):
    def read(self, scope: Scope, grant: ReadGrant, kind: str, day: date) -> Document: ...


def _authorize(scope, grant, kind, day):
    if (scope != grant.scope or day > grant.expires
            or kind not in SERVICES.get(scope.service, ()) or kind not in grant.kinds
            or not re.fullmatch(r"00[0-9]{9}",scope.cuit)
            or not re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",scope.period)
            or not re.fullmatch(r"DEMO-[A-Z0-9-]{1,40}",scope.reference)):
        raise SuspendedInput("Falta autorización exacta de consulta y descarga.")


def fixture_pdf(document):
    """Synthetic envelope, deliberately not a parser for government PDFs."""
    return ("%PDF-DEMO\n" + "\n".join([*asdict(document.scope).values(),document.kind]) + "\n").encode() + document.payload


class FixtureBrowserDocuments:
    def __init__(self, visible_scope, document, *, state="ready", chrome=None):
        self.visible_scope, self.document, self.state, self.chrome = visible_scope,document,state,chrome
        self.downloads = 0

    def read(self, scope, grant, kind, day):
        _authorize(scope,grant,kind,day)
        from playwright.sync_api import Error, sync_playwright

        lookup, download = ORIGIN+"/record", ORIGIN+"/read.pdf"
        attrs = " ".join(f'data-{k}="{escape(v,quote=True)}"' for k,v in asdict(self.visible_scope).items())
        page_html = (f'<main {attrs}><a data-kind="{escape(self.document.kind,quote=True)}" '
                     'href="/read.pdf">Descargar</a></main>')
        if self.state != "ready":
            if self.state not in {"login","mfa","captcha","changed"}:
                raise SuspendedInput("Estado de prueba no reconocido.")
            page_html = f'<main data-blocked="{self.state}"></main>'
        expected = fixture_pdf(self.document)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True,executable_path=self.chrome,
                                             args=["--disable-background-networking"])
                context = browser.new_context(accept_downloads=True,service_workers="block")
                try:
                    def intercept(request):
                        url = request.request.url
                        if request.request.method != "GET" or url not in (lookup,download):
                            return request.abort()
                        if url == lookup:
                            return request.fulfill(status=200,content_type="text/html",body=page_html)
                        self.downloads += 1
                        return request.fulfill(status=200,content_type="application/pdf",
                                               headers={"Content-Disposition":"attachment; filename=fixture.pdf"},body=expected)
                    context.route("**/*",intercept)
                    page = context.new_page()
                    page.goto(lookup,timeout=4000)
                    main = page.locator("main")
                    if (main.count()!=1 or main.get_attribute("data-blocked") is not None
                            or any(main.get_attribute("data-"+k)!=v for k,v in asdict(scope).items())):
                        raise SuspendedInput("Sesión, servicio o identidad visible no verificables.")
                    link = main.locator("a")
                    if link.count()!=1 or link.get_attribute("href")!="/read.pdf" or link.get_attribute("data-kind")!=kind:
                        raise SuspendedInput("Descarga no coincide con el documento autorizado.")
                    with page.expect_download(timeout=4000) as pending:
                        link.click(timeout=4000)
                    path = Path(pending.value.path())
                    if path.stat().st_size > 8192:
                        raise SuspendedInput("Documento fuera del tamaño admitido.")
                    raw = path.read_bytes()
                    prefix = fixture_pdf(Document(scope,kind,b""))
                    if not raw.startswith(prefix) or len(raw)==len(prefix) or sha256(raw).digest()!=sha256(expected).digest():
                        raise SuspendedInput("La evidencia descargada no coincide con el alcance.")
                    return Document(scope,kind,raw[len(prefix):])
                finally:
                    context.close()
                    browser.close()
        except (Error,OSError):
            raise SuspendedInput("Lectura interrumpida; no se acreditó evidencia.") from None
