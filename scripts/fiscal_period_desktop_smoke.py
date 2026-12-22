"""Open real app.py in a local browser with a synthetic login, OFF then ON."""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
TOGGLE = "Simular próxima cuota y seguimiento de VEP"


def run(browser, folder, enabled, screenshot):
    base = folder / ("enabled" if enabled else "disabled")
    base.mkdir(mode=0o700)
    home = base / "home"
    home.mkdir(mode=0o700)
    (base / "clientes.csv").write_text("cliente,estado,servicio_contabilidad\nCuenta fiscal demo,Activo,Si\n")
    (base / "usuarios.csv").write_text("username,password,role,name,cliente,activo,idioma\n"
                                      "fiscal-demo,SoloFixture123,admin_general,Admin fixture,,Si,es\n")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    url = f"http://127.0.0.1:{port}/"
    env = {name: os.environ[name] for name in ("PATH","LANG","TMPDIR") if name in os.environ}
    env.update(HOME=str(home), AM_HUB_DATA_DIR=str(base), STREAMLIT_BROWSER_GATHER_USAGE_STATS="false")
    if enabled:
        env["AMHUB_FISCAL_ROUTE_READINESS_PREVIEW"] = "1"
        env["AMHUB_FISCAL_CCMA_MANUAL_EXPORT"] = "1"
        env["AMHUB_FISCAL_PERIOD_PREVIEW"] = "1"
        env["AMHUB_FISCAL_CCMA_TICKET_PREVIEW"] = "1"
    with (base / "server.log").open("w+") as log:
        server = subprocess.Popen([sys.executable,"-m","streamlit","run",str(ROOT/"app.py"),
                                   "--server.address","127.0.0.1","--server.port",port,
                                   "--server.headless","true"],cwd=home,env=env,stdout=log,stderr=log)
        context = None
        try:
            for _ in range(80):
                if server.poll() is not None:
                    raise RuntimeError("local_server_exit")
                try:
                    with urlopen(url+"_stcore/health",timeout=1) as health:
                        if health.status == 200:
                            break
                except OSError:
                    time.sleep(0.2)
            else:
                raise RuntimeError("local_server_timeout")
            context = browser.new_context(viewport={"width":1440,"height":1050})
            context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
            page = context.new_page()
            page.goto(url)
            user, password = page.get_by_label("Usuario"), page.get_by_label("Contraseña")
            expect(user).to_be_visible(timeout=40000)
            user.press_sequentially("fiscal-demo")
            password.press_sequentially("SoloFixture123")
            password.press("Tab")
            page.get_by_role("button",name="Ingresar").click()
            sidebar = page.get_by_test_id("stSidebar")
            sidebar.get_by_text("Liquidaciones",exact=True).last.click(timeout=20000)
            main = page.get_by_test_id("stMain")
            expect(main.get_by_text("Aviso DDJJ / VEP",exact=True)).to_be_visible()
            expect(main.get_by_text("cargador único DDJJ / VEP",exact=False)).to_be_visible()
            main.get_by_text("Liquidación y papel de trabajo",exact=True).click()
            expect(main.get_by_text("Período",exact=True).first).to_be_visible()
            main.get_by_text("Piloto fiscal · simulación",exact=True).click()
            expect(main.get_by_text("Datos ficticios.",exact=False)).to_be_visible()
            toggle = main.get_by_text(TOGGLE,exact=True)
            ticket = main.get_by_text("Orden de consulta CCMA · prueba",exact=True)
            manual = main.get_by_text("Preparar alcance para consulta CCMA supervisada",exact=True)
            if enabled:
                manual.click()
                manual_export = main.get_by_role("button", name="Descargar solicitud sin firmar")
                expect(manual_export).to_have_count(0)
                for label,value in [
                    ("ID exacto del cliente","TEST-C"),("ID exacto del perfil","TEST-P"),
                    ("CUIT representado (11 dígitos)","99999999995"),("Período (AAAA-MM)","2026-12"),
                    ("Número del VEP ya existente","123"),
                ]:
                    main.get_by_label(label,exact=True).fill(value)
                main.get_by_text("Cotejé que corresponde a una cuota mensual del titular representado",exact=True).click()
                main.get_by_role("button",name="Preparar solicitud sin firmar").click()
                with page.expect_download() as downloaded:
                    manual_export.click()
                request = json.loads(Path(downloaded.value.path()).read_bytes())
                assert request["access"] == "balance_only_no_download" and "signature" not in request
                manual.click()
                ticket.click()
                export = main.get_by_role("button", name="Exportar solicitud de prueba")
                expect(export).to_have_count(0)
                main.get_by_text("Revisé el alcance de esta orden de prueba",exact=True).click()
                with page.expect_download() as downloaded:
                    export.click()
                request = json.loads(Path(downloaded.value.path()).read_bytes())
                assert request["access"] == "balance_only" and request["period"] == "2026-12"
                assert request["client"] == "DEMO-CLIENT" and "signature" not in request
                ticket.click()
                toggle.click()
                expect(main.get_by_test_id("stDataFrame")).to_be_visible()
                combo = main.get_by_role("combobox",name=re.compile("Ver evidencia anterior"))
                combo.click()
                page.get_by_role("option",name="DEMO-B",exact=True).click(timeout=10000)
                expect(main.get_by_text("Recuperar el QR oficial del mismo VEP en su detalle; no generar otro.",exact=True)).to_be_visible()
                main.get_by_text("Simular recuperación del QR del mismo VEP",exact=True).click()
                expect(main.get_by_text("Documentación disponible para revisar un borrador ficticio; no se creó.",exact=True)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if screenshot:
                    page.screenshot(path=screenshot)
                toggle.click()
            else:
                expect(toggle).to_have_count(0)
                expect(ticket).to_have_count(0)
                expect(manual).to_have_count(0)
            main.get_by_text("Comparar cobertura fiscal por obligación",exact=True).click()
            matrix_export = main.get_by_role("button",name="Descargar matriz de prueba")
            if enabled:
                expect(matrix_export).to_be_visible()
            else:
                expect(matrix_export).to_have_count(0)
                expect(main.get_by_text("Tarjetas ficticias y evidencia simulada.",exact=False)).to_be_visible()
            expect(page.get_by_test_id("stException")).to_have_count(0)
            print(f"desktop {'ON' if enabled else 'OFF'} verified")
        except Exception:
            log.seek(0)
            print(log.read()[-5000:], file=sys.stderr)
            raise
        finally:
            if context:
                context.close()
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshot")
    parser.add_argument("--chrome", default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    args = parser.parse_args()
    if (ROOT/".streamlit/secrets.toml").exists():
        raise SystemExit("Refusing a checkout with Streamlit secrets.")
    with TemporaryDirectory(prefix="amhub-fiscal-desktop-") as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chrome,headless=True,
                                     args=["--disable-background-networking"])
        try:
            for enabled in (False,True):
                run(browser,Path(tmp),enabled,args.screenshot if enabled else None)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
