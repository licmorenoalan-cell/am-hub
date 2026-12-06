"""Browser smoke test against app.py, on loopback with synthetic fixture data.

Requires playwright, Chrome, and application dependencies. Run from repo root
with python scripts/editorial_local_smoke.py. Never uses production settings.
"""

import base64
import csv
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def csv_file(root, name, columns, rows):
    with (root / (name + ".csv")).open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(columns.split(","))
        w.writerows(rows)


def main():
    chrome = os.environ.get("CHROME_EXECUTABLE", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if (ROOT / ".streamlit/secrets.toml").exists() or (Path.home() / ".streamlit/secrets.toml").exists():
        raise SystemExit("Run without Streamlit secrets to ensure isolation.")
    with tempfile.TemporaryDirectory(prefix="amhub-editorial-") as tmp:
        folder = Path(tmp)
        csv_file(folder, "clientes", "cliente,estado,servicio_digital,servicio_consultoria,servicio_contabilidad",
                 [("Cuenta Demo A", "Activo", "Si", "No", "No"), ("Cuenta Demo B", "Activo", "Si", "No", "No")])
        csv_file(folder, "usuarios", "username,password,role,name,cliente,activo,idioma", [
            ("editorial-admin", "SoloFixture123", "admin_general", "Equipo Demo", "", "Si", "es"),
            ("editorial-a", "SoloFixture123", "cliente", "Auditor A", "Cuenta Demo A", "Si", "es"),
            ("editorial-b", "SoloFixture123", "cliente", "Auditor B", "Cuenta Demo B", "Si", "es")])
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        env = {k: v for k, v in os.environ.items() if k not in (
            "DATABASE_URL", "AM_HUB_ADMIN_PASSWORD", "AM_HUB_ADMIN_USER")}
        env.update(AM_HUB_DATA_DIR=tmp, AM_HUB_EDITORIAL_LOCAL_DB=str(folder/"editorial.db"),
                   AM_HUB_EDITORIAL_V2="1", STREAMLIT_BROWSER_GATHER_USAGE_STATS="false")
        url = f"http://127.0.0.1:{port}"
        with (folder/"server.log").open("w+") as logs:
            server = subprocess.Popen([sys.executable, "-m", "streamlit", "run", "app.py",
                                       "--server.address=127.0.0.1", "--server.port="+port,
                                       "--server.headless=true"], cwd=ROOT, env=env, stdout=logs, stderr=logs)
            try:
                for _ in range(50):
                    try:
                        with urlopen(url + "/_stcore/health", timeout=1):
                            break
                    except OSError:
                        time.sleep(.2)
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(executable_path=chrome, headless=True)
                    def sign_in(user, size):
                        ctx = browser.new_context(viewport=dict(width=size, height=950), accept_downloads=True)
                        # No internet or production endpoint is available to the fixtures.
                        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url)
                                  or route.request.url.startswith("data:") else route.abort())
                        page = ctx.new_page()
                        page.set_default_timeout(8000)
                        page.goto(url)
                        page.get_by_label("Usuario").press_sequentially(user)
                        page.get_by_label("Contraseña").press_sequentially("SoloFixture123")
                        page.get_by_label("Contraseña").press("Tab")
                        page.get_by_role("button", name="Ingresar").click()
                        expect(page.get_by_test_id("stSidebar")).to_be_attached(timeout=10000)
                        return page
                    def goto(page, item):
                        sidebar = page.get_by_test_id("stSidebar")
                        option = sidebar.get_by_text(item, exact=True).last
                        control = page.locator(
                            '[data-testid="stExpandSidebarButton"], [data-testid="collapsedControl"], '
                            '[data-testid="stSidebarCollapsedControl"]').filter(visible=True).first
                        if sidebar.get_attribute("aria-expanded") == "false" and control.is_visible():
                            control.click()
                        try:
                            option.click()
                        except Exception:
                            print(page.get_by_test_id("stAppViewContainer").inner_text()[:1500])
                            raise
                        if page.viewport_size["width"] < 768 and sidebar.get_attribute("aria-expanded") == "true":
                            sidebar.locator('[data-testid="stSidebarCollapseButton"] button, [data-testid="stSidebarHeader"] button').first.click()
                    admin = sign_in("editorial-admin", 1280)
                    goto(admin, "Contenidos")
                    admin.get_by_text("Nueva pieza", exact=True).click()
                    admin.get_by_role("textbox", name="Título", exact=True).fill("Pieza sintética semanal")
                    copy = admin.get_by_role("textbox", name="Copy", exact=True)
                    copy.fill("Primera línea\n\nTexto de demo, sin información real.")
                    copy.press("Tab")
                    pixel = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR3sAAAAASUVORK5CYII=")
                    admin.locator('input[type="file"]').set_input_files(
                        {"name": "demo.png", "mimeType": "image/png", "buffer": pixel})
                    expect(admin.get_by_text("demo.png", exact=True)).to_be_visible()
                    admin.get_by_role("button", name="Crear borrador").click()
                    expect(admin.get_by_role("heading", name="Pieza sintética semanal")).to_be_visible()
                    client = sign_in("editorial-a", 390)
                    goto(client, "Calendario")
                    expect(client.get_by_text("No hay piezas para esta vista.")).to_be_visible()
                    admin.get_by_role("button", name="Compartir para revisión").click()
                    expect(admin.get_by_role("button", name="Compartir para revisión")).to_have_count(0)
                    goto(client, "Aprobaciones")
                    expect(client.get_by_role("heading", name="Pieza sintética semanal")).to_be_visible()
                    client.get_by_text("Mostrar imagen o video privado", exact=True).click()
                    image = client.frame_locator('iframe[srcdoc]').get_by_alt_text("Creatividad")
                    expect(image).to_be_visible()
                    assert image.evaluate("im => im.src.startsWith('data:image/png;base64,')")
                    client.get_by_role("button", name="Aprobar versión").click()
                    expect(client.get_by_role("button", name="Aprobar versión")).to_have_count(0)
                    other = sign_in("editorial-b", 390)
                    goto(other, "Calendario")
                    expect(other.get_by_text("No hay piezas para esta vista.")).to_be_visible()
                    goto(client, "Calendario")
                    expect(client.get_by_role("heading", name="Pieza sintética semanal")).to_be_visible()
                    assert client.get_by_test_id("stMain").evaluate("el => el.scrollWidth <= el.clientWidth + 3")
                    goto(admin, "Reportes")
                    admin.get_by_role("button", name="Generar borrador").click()
                    expect(admin.get_by_role("button", name="Guardar y cerrar versión")).to_be_visible()
                    notes = admin.get_by_role("textbox", name="Lectura del mes y próximos pasos")
                    notes.fill("Texto del informe de prueba.")
                    notes.press("Tab")
                    admin.get_by_role("button", name="Guardar y cerrar versión").click()
                    goto(client, "Reportes")
                    expect(client.get_by_text("Todavía no hay informes mensuales compartidos.")).to_be_visible()
                    admin.get_by_text("Versión 1 · Cerrado · interno", exact=True).click()
                    admin.get_by_text("Revisé que este informe no incluye información interna", exact=False).click()
                    admin.get_by_role("button", name="Compartir con el cliente").click()
                    goto(client, "Calendario")
                    goto(client, "Reportes")
                    expect(client.get_by_text("Texto del informe de prueba.")).to_be_visible()
                    client.get_by_text("Preparar PDF", exact=True).click()
                    download = client.frame_locator('iframe[srcdoc]').get_by_text("Descargar PDF")
                    with client.expect_download() as saved:
                        download.click()
                    pdf = Path(saved.value.path()).read_bytes()
                    assert pdf.startswith(b"%PDF-") and len(pdf) > 1000
                    if os.environ.get("AM_HUB_SMOKE_PDF"):
                        saved.value.save_as(os.environ["AM_HUB_SMOKE_PDF"])
                    browser.close()
                    print("OK: login, menús reales, borrador privado, aprobación, aislamiento, móvil y PDF.")
            except Exception:
                logs.seek(0)
                print(logs.read()[-5000:], file=sys.stderr)
                raise
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    main()
