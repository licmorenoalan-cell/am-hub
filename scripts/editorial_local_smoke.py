"""Browser smoke test against app.py, on loopback with synthetic fixture data.

Requires playwright, Chrome, and application dependencies. Run from repo root
with python scripts/editorial_local_smoke.py. Never uses production settings.
"""

import base64
import csv
import os
import re
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from am_hub_editorial_period import month_label, weeks_in_month
from sqlalchemy import create_engine
from am_hub_editorial import Access, Editorial, META, now, planned_piece
from am_hub_editorial_tracking_resources import save_tracking, share_tracking
from am_hub_editorial_service_plan import mutate_service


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
                 [("Cuenta Demo A", "Activo", "Si", "Si", "No"), ("Cuenta Demo B", "Activo", "No", "No", "No"),
                  ("Cuenta Demo C", "Activo", "Si", "No", "No")])
        csv_file(folder, "usuarios", "username,password,role,name,cliente,activo,idioma", [
            ("editorial-admin", "SoloFixture123", "admin_general", "Alan Moreno", "", "Si", "es"),
            *([("alan", "SoloFixture123", "admin_general", "Admin QA", "", "Si", "es")]
              if "--reschedule" in sys.argv else []),
            ("editorial-a", "SoloFixture123", "cliente", "Auditor A", "Cuenta Demo A", "Si", "es"),
            ("editorial-b", "SoloFixture123", "cliente", "Auditor B", "Cuenta Demo B", "Si", "es"),
            ("editorial-c", "SoloFixture123", "cliente", "Auditor C", "Cuenta Demo C", "Si", "es"),
            ("editorial-team", "SoloFixture123", "equipo", "Staff Demo", "", "Si", "es"),
            ("editorial-a2", "SoloFixture123", "cliente", "Segundo perfil demo", "Cuenta Demo A", "Si", "es"),
            ("editorial-out", "SoloFixture123", "equipo", "Equipo no asignado", "", "Si", "es")])
        csv_file(folder, "asignaciones_equipo", "id,username,cliente,activo", [
            ("1", "editorial-team", "Cuenta Demo A", "Si")])
        current_day = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
        active_month = current_day.replace(day=1)
        earlier_month = (active_month - timedelta(days=1)).replace(day=1)
        earlier_weeks = weeks_in_month(earlier_month)
        if "--report-month" in sys.argv:
            csv_file(folder, "reportes", "id,cliente,mes,estado,que_funciono", [
                ("old-nov", "Cuenta Demo A", earlier_month.strftime("%Y-%m"), "Publicado", "Historial anterior A"),
                ("old-dec", "Cuenta Demo A", active_month.strftime("%Y-%m"), "Borrador", "Historial actual A"),
                ("old-c", "Cuenta Demo C", earlier_month.strftime("%Y-%m"), "Publicado", "Historial privado C"),
            ])
        csv_file(folder, "contenidos", "id,cliente,fecha,canal,formato,tema,objetivo,copy,link_canva,estado,comentario_cliente", [
            ("1","Cuenta Demo A",earlier_weeks[0][0],"Instagram","Feed","Historial aprobado","","","https://www.canva.com/design/fixture","Aprobado",""),
            ("2","Cuenta Demo A",earlier_weeks[0][0],"Instagram","Feed","Borrador anterior privado","","","","En diseño",""),
            ("3","Cuenta Demo A",earlier_weeks[1][0],"LinkedIn","Feed","Segunda semana","","","","Publicado",""),
            ("4","Cuenta Demo C",earlier_weeks[0][0],"Instagram","Feed","Otra cuenta privada","","","","Publicado","")])
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        env = {k: v for k, v in os.environ.items() if k not in (
            "DATABASE_URL", "AM_HUB_ADMIN_PASSWORD", "AM_HUB_ADMIN_USER")}
        env.pop("AM_HUB_EDITORIAL_CLIENTS", None)
        env.update(AM_HUB_DATA_DIR=tmp, AM_HUB_EDITORIAL_LOCAL_DB=str(folder/"editorial.db"),
                   AM_HUB_EDITORIAL_V2="1",
                   STREAMLIT_BROWSER_GATHER_USAGE_STATS="false")
        if any(flag in sys.argv for flag in ("--role-views", "--marketing", "--reschedule", "--review-pdf")):
            csv_file(folder, "campanias", "id,cliente,campania,estado",
                     [("1","Cuenta Demo C","Pauta de prueba","Entregada"),
                      ("2","Cuenta Demo A","Campaña interna","Borrador")])
            csv_file(folder, "materiales", "id,cliente,solicitud,estado",
                     [("mat-a","Cuenta Demo A","Grabación pedida","Solicitado"),
                      ("mat-b","Cuenta Demo C","Insumo de otra cuenta","Solicitado")])
            csv_file(folder, "cuenta_corriente", "id,cliente,mes,concepto,importe,moneda,estado,comprobante_nombre,comprobante_base64",
                     [("1","Cuenta Demo A","2026-12","Honorarios A",350,"ARS","Pendiente","demo-a.pdf","JVBERi0="),
                      ("1","Cuenta Demo C","2026-12","Honorarios C",400,"ARS","Pagado","demo-otra.pdf","JVBERi0=")])
            db = create_engine(f"sqlite:///{folder/'editorial.db'}")
            META.create_all(db)
            repo = Editorial(db, Access("Demo", "staff", ("Cuenta Demo A",)), "Cuenta Demo A")
            item = repo.save_piece(planned_piece("Pieza compartida de prueba", now(), "Instagram", "Feed", "Texto"))
            repo.transition([(item, 1)], "Enviado")
            if "--review-pdf" in sys.argv:
                from reportlab.pdfgen import canvas

                pdf = canvas.Canvas(str(folder/"comparativa-prueba.pdf"))
                for page in (1, 2):
                    pdf.drawString(72, 700, f"Comparativa ficticia - página {page}")
                    pdf.showPage()
                pdf.save()
            if "--reschedule" in sys.argv:
                visitor = Editorial(db, Access("Cliente QA", "cliente", ("Cuenta Demo A",)), "Cuenta Demo A")
                visitor.transition([(item, 2)], "Aprobado")
            repo.save_piece(planned_piece("Pieza secreta de prueba", now(), "Instagram", "Feed", "Texto"))
            tracking_id = save_tracking(repo, "Pedido de logo de prueba", "Pendiente", None, "", "", "", "Pasar logo.")
            share_tracking(repo, tracking_id, 1)
            save_tracking(repo, "Pedido no compartido", "Pendiente", None, "", "", "", "No mostrar.")
            mutate_service(repo, 0, "save", {
                "description": "Ficha visible de prueba", "internal": "Nota interna de prueba",
                "goals": [{"label":"Cuota demo", "channel":"Instagram", "formats":["Feed", "Carrusel"],
                           "window":"Semanal", "mode":"Condicional", "target":3, "start":active_month.isoformat(),
                           "end":(active_month + timedelta(days=8)).isoformat(), "note":"Si hay material de prueba"}],
            })
            mutate_service(repo, 1, "share")
            period = active_month.strftime("%Y-%m")
            repo.save_strategy(period, 0, {"objective":"Estrategia visible de prueba", "audience":"Empresas"}, {})
            repo.share_strategy(period, 1)
            other_repo = Editorial(db, Access("Demo", "staff", ("Cuenta Demo B","Cuenta Demo C")), "Cuenta Demo C")
            other_repo.save_strategy(period, 0, {"objective":"Estrategia interna de prueba", "audience":"Empresas"}, {})
            save_tracking(other_repo, "Tarjeta interna de prueba", "Pendiente", None, "", "", "", "No mostrar.")
            db.dispose()
        url = f"http://127.0.0.1:{port}"
        with (folder/"server.log").open("w+") as logs:
            launcher = ["-m", "streamlit"]
            if "--idle-session" in sys.argv:
                launcher = ["-c", "from streamlit.web.cli import main; import am_hub_idle_session as idle; "
                            "idle.IDLE_SECONDS=6; main()"]
            server = subprocess.Popen([sys.executable, *launcher, "run", "app.py",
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
                        ctx = browser.new_context(viewport=dict(width=size, height=980 if size < 768 else 1160),
                                                  accept_downloads=True)
                        # No internet or production endpoint is available to the fixtures.
                        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url)
                                  or route.request.url.startswith("data:") else route.abort())
                        page = ctx.new_page()
                        page.set_default_timeout(8000)
                        started = time.perf_counter()
                        page.goto(url)
                        expect(page.get_by_label("Usuario")).to_be_visible(timeout=25000)
                        print(f"PERF {user} {size} login_visible {(time.perf_counter()-started)*1000:.0f}ms", flush=True)
                        page.get_by_label("Usuario").press_sequentially(user)
                        page.get_by_label("Contraseña").press_sequentially("SoloFixture123")
                        page.get_by_label("Contraseña").press("Tab")
                        started = time.perf_counter()
                        page.get_by_role("button", name="Ingresar").click()
                        expect(page.get_by_test_id("stSidebar")).to_be_attached(timeout=10000)
                        print(f"PERF {user} {size} login_sidebar {(time.perf_counter()-started)*1000:.0f}ms", flush=True)
                        return page
                    def goto(page, item):
                        sidebar = page.get_by_test_id("stSidebar")
                        if item in ("Contenidos", "Reportes") and sidebar.get_by_role(
                                "radio", name="Marketing digital", exact=True).count():
                            goto(page, "Marketing digital")
                            tab(page, "Calendario" if item == "Contenidos" else "Reportes")
                            return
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
                    def tab(page, label):
                        if page.get_by_test_id("stSidebar").get_by_role("radio", name="Estrategia", exact=True).count():
                            goto(page, label)
                            return
                        if label == "Seguimiento" and not page.get_by_test_id("stSidebar").get_by_role(
                                "radio", name="Marketing digital", exact=True).count():
                            label = "Seguimiento con cliente"
                        page.get_by_test_id("stMain").get_by_text(label, exact=True).first.click()
                    def action(page, label):
                        page.get_by_role("button", name=label, exact=True).click()
                    def week(page, choice):
                        combo = page.get_by_role("combobox", name=re.compile("Semana$")).filter(visible=True)
                        if combo.get_attribute("aria-label") == f"Selected {choice}. Semana":
                            return
                        combo.press("ArrowDown")
                        expect(combo).to_have_attribute("aria-expanded", "true")
                        combo.fill(choice)
                        page.get_by_role("option", name=choice, exact=True).click()
                    def month(page, day):
                        combo = page.get_by_role("combobox", name=re.compile("Mes$"))
                        if combo.get_attribute("aria-label") == f"Selected {month_label(day)}. Mes":
                            return
                        combo.click()
                        combo.fill(month_label(day))
                        page.get_by_role("option", name=month_label(day), exact=True).click()
                        expect(combo).to_have_accessible_name(f"Selected {month_label(day)}. Mes")
                    def week_for(page, day):
                        lo, hi = next((lo, hi) for lo, hi in weeks_in_month(day.replace(day=1)) if lo <= day <= hi)
                        week(page, f"{lo:%d/%m} al {hi:%d/%m}")
                    if "--fiscal-pilot" in sys.argv:
                        admin = sign_in("editorial-admin", 1440)
                        goto(admin, "Liquidaciones")
                        admin.get_by_text("Piloto fiscal · simulación", exact=True).click()
                        expect(admin.get_by_text(re.compile("12 obligaciones únicas"))).to_be_visible()
                        admin.get_by_text("Ver cobertura de tarjetas recurrentes (prueba)", exact=True).click()
                        expect(admin.get_by_text(re.compile("El diario y el disparo por horario se prueban fuera del portal"))).to_be_visible()
                        combo = admin.get_by_role("combobox", name=re.compile("Obligación para revisión interna"))
                        combo.click()
                        combo.fill("Titular-A")
                        admin.get_by_role("option", name=re.compile("Titular-A")).click()
                        admin.get_by_text("Simular revisión de esta obligación", exact=True).click()
                        expect(admin.get_by_text("Borrador interno de prueba", exact=True)).to_be_visible()
                        with admin.expect_download() as pending:
                            action(admin, "Descargar resultados y auditoría de prueba")
                        import json
                        report = json.loads(Path(pending.value.path()).read_text())
                        assert report["escrituras"] == 0
                        assert sum(r["revision_simulada"] for r in report["auditoria"]) == 1
                        assert any(r["estado"] == "VEP en tránsito" for r in report["obligaciones"])
                        assert all(r["version"] for r in report["auditoria"])
                        admin.get_by_text("Ensayar Monotributo diciembre 2026", exact=True).click()
                        expect(admin.get_by_text("Contraste ficticio de CCMA", exact=False)).to_be_visible()
                        with admin.expect_download() as mono_pending:
                            action(admin, "Descargar resultados y auditoría de prueba")
                        mono = json.loads(Path(mono_pending.value.path()).read_text())
                        states = {r["estado"] for r in mono["obligaciones"]}
                        assert {"Pago acreditado", "Débito en curso", "VEP oficial reutilizable", "VEP vencido",
                                "Sin saldo", "Bloqueado", "Evidencia incompleta"} <= states
                        assert mono["escrituras"] == 0
                        admin.get_by_text("Ensayar DDJJ de IVA e Ingresos Brutos", exact=True).click()
                        expect(admin.get_by_text("Ensayo de presentaciones:", exact=False)).to_be_visible()
                        expect(admin.get_by_text("Revisión humana requerida:", exact=False)).to_be_visible()
                        with admin.expect_download() as ddjj_pending:
                            action(admin, "Descargar auditoría DDJJ de prueba")
                        ddjj = json.loads(Path(ddjj_pending.value.path()).read_text())
                        assert len(ddjj["obligaciones"]) == 12 and ddjj["escrituras"] == 0
                        assert not any(ddjj["efectos_externos"].values())
                        assert sum(r["preparacion"]["presentacion"].startswith("DDJJ presentada")
                                   for r in ddjj["obligaciones"]) == 5
                        assert sum(r["preparacion"]["pago"] == "Por verificar" for r in ddjj["obligaciones"]) == 4
                        assert any(r["preparacion"]["presentacion"] == "Presentación no acreditada" and
                                   r["preparacion"]["pago"] == "No evaluado" for r in ddjj["obligaciones"])
                        assert any(r["preparacion"]["pago"] == "Pago verificado (prueba)" and
                                   not r["preparacion"]["revision_humana"] for r in ddjj["obligaciones"])
                        admin.get_by_text("Ensayar entrega de IVA a borrador", exact=True).click()
                        expect(admin.get_by_text("Buzón local ficticio.", exact=False)).to_be_visible()
                        expect(admin.get_by_text("Borrador verificado · no enviado", exact=False).first).to_be_visible()
                        client = sign_in("editorial-a", 390)
                        expect(client.get_by_text("Piloto fiscal · simulación", exact=True)).to_have_count(0)
                        browser.close()
                        print("OK: Liquidaciones → Piloto fiscal, borrador y auditoría descargable; cliente sin piloto.")
                        return
                    if "--review-pdf" in sys.argv:
                        def detail(page, client=False):
                            goto(page, "Calendario" if client else "Marketing digital")
                            if not client:
                                tab(page, "Calendario")
                            piece = page.get_by_text("Pieza compartida de prueba", exact=True).first
                            expect(piece).to_be_visible()
                            # Isolate the matching card from other weekly pieces.
                            piece.locator("xpath=ancestor::*[@data-testid='stVerticalBlock'][1]").get_by_role(
                                "button", name="Ver detalle").first.click()

                        admin = sign_in("editorial-admin", 1440)
                        detail(admin)
                        admin.get_by_text("Documentos de revisión (PDF)", exact=True).click()
                        admin.locator('input[type="file"][accept*=".pdf"]').set_input_files(folder/"comparativa-prueba.pdf")
                        action(admin, "Guardar PDF privado")
                        panel = admin.get_by_test_id("stExpander").filter(
                            has=admin.get_by_text("Documentos de revisión (PDF)", exact=True))
                        share = panel.get_by_role("button", name="Compartir este PDF con el cliente")
                        expect(share).to_be_attached()
                        viewer = sign_in("editorial-a", 390)
                        detail(viewer, client=True)
                        expect(viewer.get_by_text("Documentos de revisión (PDF)", exact=True)).to_have_count(0)
                        if not share.is_visible():
                            panel.get_by_text("Documentos de revisión (PDF)", exact=True).click()
                        share.click()
                        viewer = sign_in("editorial-a", 390)
                        detail(viewer, client=True)
                        viewer.get_by_text("Documentos de revisión (PDF)", exact=True).click()
                        action(viewer, "Abrir PDF")
                        expect(viewer.get_by_role("img", name="Página 1 del PDF")).to_be_visible(timeout=12000)
                        viewer.get_by_role("combobox", name=re.compile("Página$")).click()
                        viewer.get_by_role("option", name="2", exact=True).click()
                        expect(viewer.get_by_role("img", name="Página 2 del PDF")).to_be_visible(timeout=12000)
                        download = viewer.frame_locator('iframe[srcdoc*="Descargar PDF"]').get_by_role(
                            "link", name="Descargar PDF")
                        expect(download).to_be_visible(timeout=12000)
                        with viewer.expect_download() as dl:
                            download.click()
                        assert dl.value.path().read_bytes() == (folder/"comparativa-prueba.pdf").read_bytes()
                        other = sign_in("editorial-c", 390)
                        goto(other, "Calendario")
                        expect(other.get_by_text("Pieza compartida de prueba", exact=True)).to_have_count(0)
                        browser.close()
                        print("OK: Marketing digital → Calendario, PDF privado, compartido explícito, 2 páginas y aislamiento.")
                        return
                    if "--reschedule" in sys.argv:
                        for width in (1440, 390):
                            admin = sign_in("alan", width)
                            goto(admin, "Marketing digital")
                            tab(admin, "Calendario")
                            board = admin.locator(".st-key-editorial_compact_week")
                            expect(board.locator(".am-board-day")).to_have_count(7)
                            item = board.get_by_text("Pieza compartida de prueba", exact=True)
                            expect(item).to_be_visible()
                            assert board.evaluate("el => el.scrollWidth <= el.clientWidth + 3")
                            item.locator("xpath=ancestor::*[@data-testid='stMarkdown'][1]/parent::*/following-sibling::*[1]").get_by_role(
                                "button", name="Ver detalle").click()
                            expect(admin.get_by_role("heading", name="Pieza compartida de prueba")).to_be_visible()
                            action(admin, "Editar")
                            day_input = admin.get_by_test_id("stDateInput").filter(has_text="Fecha prevista").locator("input")
                            previous = datetime.strptime(day_input.input_value(), "%Y/%m/%d").date()
                            new = previous + timedelta(days=1 if width == 1440 else -1)
                            day_input.fill(new.strftime("%Y/%m/%d"))
                            day_input.press("Enter")
                            if admin.get_by_role("button", name="Guardar cambios").is_visible():
                                action(admin, "Guardar cambios")
                            expect(admin.get_by_role("button", name="Marcar programación interna")).to_be_visible()
                            admin.get_by_text("Historial y versiones", exact=True).click()
                            expect(admin.get_by_text("Fecha de publicación actualizada", exact=False).first).to_be_visible()
                            expect(admin.get_by_text(re.compile(f"→ {new:%d/%m/%Y}"))).to_be_visible()
                        browser.close()
                        print("OK: acceso admin, calendario semanal y reprogramación sin pérdida de aprobación (escritorio y móvil).")
                        return
                    if "--idle-session" in sys.argv:
                        admin = sign_in("editorial-admin", 1440)
                        logout = admin.get_by_role("button", name="Cerrar sesión", exact=True)
                        expect(logout).to_be_visible()
                        monitor = admin.frame_locator('iframe[title*="am_hub_idle_activity"]')
                        expect(monitor.locator("title")).to_be_attached()
                        time.sleep(3.4)
                        admin.keyboard.press("ArrowLeft")  # trusted input, no widget submit
                        time.sleep(3.4)
                        expect(logout).to_be_visible(timeout=1000)
                        expect(admin.get_by_text("La sesión se cerró por inactividad.", exact=False)).to_be_visible(
                            timeout=12000)
                        expect(admin.get_by_label("Usuario")).to_be_visible()
                        browser.close()
                        print("OK: app.py en Chrome: actividad real extiende; inactividad vuelve al ingreso.")
                        return
                    if "--report-month" in sys.argv:
                        def select_report_month(page, value):
                            label = month_label(value)
                            combo = page.get_by_role("combobox", name=re.compile("Mes del informe$"))
                            expect(combo).to_have_count(1)
                            if combo.get_attribute("aria-label") != f"Selected {label}. Mes del informe":
                                combo.click()
                                combo.fill(label)
                                page.get_by_role("option", name=label, exact=True).click()
                            expect(combo).to_have_accessible_name(f"Selected {label}. Mes del informe")
                            expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning")
                            expect(page.get_by_text(f"Período del informe: {value:%m/%Y}", exact=True)).to_be_visible()

                        admin = sign_in("editorial-admin", 1440)
                        goto(admin, "Marketing digital")
                        tab(admin, "Reportes")
                        select_report_month(admin, active_month)
                        select_report_month(admin, earlier_month)
                        admin.get_by_role("button", name="Generar borrador", exact=True).press("Enter")
                        notes = admin.get_by_role("textbox", name="Lectura del mes y próximos pasos")
                        try:
                            notes.fill("Nota de un solo mes.")
                        except Exception:
                            print(admin.get_by_test_id("stMain").inner_text())
                            raise
                        notes.press("Tab")
                        action(admin, "Guardar edición")
                        expect(admin.get_by_text("Edición guardada.", exact=True)).to_be_visible()
                        action(admin, "Preparar PDF")
                        with admin.expect_download() as download:
                            admin.frame_locator('iframe[srcdoc]').get_by_text("Descargar PDF").click()
                        assert download.value.suggested_filename == f"informe-{earlier_month:%Y-%m}.pdf"
                        from pypdf import PdfReader
                        assert "Nota de un solo mes." in PdfReader(download.value.path()).pages[0].extract_text()
                        select_report_month(admin, active_month)
                        expect(notes).to_have_count(0)
                        action(admin, "Generar borrador")
                        expect(notes).to_have_value("")
                        tab(admin, "Calendario")
                        expect(admin.get_by_role("combobox", name=re.compile("Mes$"))).to_have_accessible_name(
                            f"Selected {month_label(active_month)}. Mes")
                        tab(admin, "Reportes")
                        select_report_month(admin, earlier_month)
                        expect(notes).to_have_value("Nota de un solo mes.")
                        action(admin, "Carga de PDF anterior")
                        expect(admin.get_by_role("textbox", name="Período", exact=True)).to_have_count(0)
                        expect(admin.get_by_role("combobox", name=re.compile("Reporte$"))).to_have_accessible_name(
                            f"Selected Cuenta Demo A · {earlier_month:%Y-%m}. Reporte")
                        select_report_month(admin, active_month)
                        expect(admin.get_by_role("combobox", name=re.compile("Reporte$"))).to_have_accessible_name(
                            f"Selected Cuenta Demo A · {active_month:%Y-%m}. Reporte")
                        team = sign_in("editorial-team", 390)
                        goto(team, "Marketing digital")
                        tab(team, "Reportes")
                        select_report_month(team, earlier_month)
                        expect(team.get_by_role("textbox", name="Lectura del mes y próximos pasos")).to_have_value(
                            "Nota de un solo mes.")
                        select_report_month(team, active_month)
                        expect(team.get_by_role("textbox", name="Lectura del mes y próximos pasos")).to_have_value("")
                        client = sign_in("editorial-a", 390)
                        goto(client, "Reportes")
                        expect(client.get_by_label("Mes del informe")).to_have_count(0)
                        expect(client.get_by_text("Nota de un solo mes.", exact=True)).to_have_count(0)
                        browser.close()
                        print("OK: mes independiente, borradores y PDF por período, historial filtrado y cliente sin cambios.")
                        return
                    if "--content-request" in sys.argv:
                        client = sign_in("editorial-a", 390)
                        goto(client, "Calendario")
                        expect(client.get_by_role("button", name="Pedir contenido")).to_have_count(0)
                        goto(client, "Seguimiento")
                        action(client, "Pedir contenido")
                        client.get_by_role("textbox", name="Tema o título").fill("Contenido ficticio")
                        client.get_by_role("textbox", name="Detalle (opcional)").fill("Preparar un ejemplo de prueba.")
                        client.get_by_role("textbox", name="Enlace HTTPS (opcional)").fill("https://example.org/referencia")
                        action(client, "Enviar pedido")
                        expect(client.get_by_text("Pedido recibido. El equipo lo va a revisar.", exact=True)).to_be_visible()
                        expect(client.get_by_role("heading", name="Contenido ficticio")).to_be_visible()
                        expect(client.get_by_text("Preparar un ejemplo de prueba.", exact=True)).to_be_visible()
                        expect(client.get_by_role("link", name="Abrir enlace")).to_have_attribute("href", "https://example.org/referencia")
                        expect(client.get_by_role("button", name="Editar", exact=True)).to_have_count(0)
                        team = sign_in("editorial-team", 1280)
                        goto(team, "Marketing digital")
                        tab(team, "Seguimiento")
                        expect(team.get_by_role("heading", name="Contenido ficticio")).to_be_visible()
                        action(team, "Ver detalle")
                        expect(team.get_by_text("Preparar un ejemplo de prueba.", exact=True)).to_be_visible()
                        tab(team, "Calendario")
                        expect(team.get_by_role("heading", name="Contenido ficticio")).to_have_count(0)
                        other = sign_in("editorial-c", 390)
                        goto(other, "Seguimiento")
                        expect(other.get_by_role("button", name="Pedir contenido")).to_be_visible()
                        expect(other.get_by_text("Contenido ficticio", exact=True)).to_have_count(0)
                        browser.close()
                        print("OK: petición desde Seguimiento, equipo, Calendario intacto y aislamiento.")
                        return
                    if "--marketing" in sys.argv:
                        team = sign_in("editorial-team", 390)
                        goto(team, "Marketing digital")
                        surface = team.get_by_test_id("stMain")
                        expect(surface.get_by_role("button", name="Editar ficha", exact=True)).to_be_visible()
                        for label in ("Inicio", "Calendario", "Estrategia", "Seguimiento", "Reportes"):
                            expect(surface.get_by_role("button", name=label, exact=True)).to_be_visible()
                        expect(team.get_by_test_id("stSidebar").get_by_text("Cuenta Demo A", exact=True).first).to_be_attached()
                        expect(team.get_by_test_id("stSidebar").get_by_text("Cuenta Demo C", exact=True)).to_have_count(0)
                        expect(surface.get_by_text("Nota interna de prueba", exact=True)).not_to_be_visible()
                        action(team, "Editar ficha")
                        expect(surface.get_by_role("button", name="Guardar borrador", exact=True)).to_be_visible()
                        goal = surface.locator(".st-key-am_goal_row_0")
                        expect(goal.get_by_role("spinbutton", name="Cantidad")).to_have_value("3")
                        goal.get_by_role("spinbutton", name="Cantidad").fill("5")
                        goal.get_by_role("spinbutton", name="Cantidad").press("Tab")
                        action(team, "Agregar meta")
                        extra = surface.locator(".st-key-am_goal_row_1")
                        extra.get_by_text("Detalles · meta 2", exact=True).click()
                        extra.get_by_role("button", name="Quitar meta del borrador").click()
                        expect(extra).to_have_count(0)
                        expect(goal.get_by_role("spinbutton", name="Cantidad")).to_have_value("5")
                        for i, channel, instruction in ((2, "Facebook", "Replicar Instagram"),
                                                        (3, "Instagram", "Día por medio")):
                            action(team, "Agregar meta")
                            item = surface.locator(f".st-key-am_goal_row_{i}")
                            expect(item.get_by_role("spinbutton", name="Cantidad (opcional)")).to_have_value("")
                            if channel == "Facebook":
                                item.get_by_role("combobox", name=re.compile("Canal$")).click()
                                team.get_by_role("option", name=channel, exact=True).click()
                            else:
                                item.get_by_role("button", name=re.compile("^Feed,")).click()
                                item.get_by_role("combobox", name=re.compile("Formato$")).click()
                                team.get_by_role("option", name="Story", exact=True).click()
                            note = item.get_by_role("textbox", name="Pauta o condición")
                            note.fill(instruction)
                            note.press("Tab")
                        summary = surface.get_by_role("textbox", name="¿Qué contrató el cliente?")
                        summary.fill("Cambio de prueba privado")
                        summary.press("Tab")
                        action(team, "Guardar borrador")
                        expect(surface.get_by_role("button", name="Compartir con el cliente", exact=True)).to_be_visible()
                        client = sign_in("editorial-a", 390)
                        expect(client.get_by_role("table", name="Contenido contratado")).to_be_visible()
                        expect(client.get_by_text("3 por semana *", exact=True)).to_be_visible()
                        expect(client.get_by_text("Cambio de prueba privado", exact=True)).to_have_count(0)
                        expect(client.get_by_role("radio", name="Marketing digital")).to_have_count(0)
                        tab(team, "Calendario")
                        expect(surface.get_by_text("Propuestas IA · internas", exact=True)).to_be_visible()
                        tab(team, "Estrategia")
                        expect(surface.get_by_text("Estrategia visible de prueba", exact=True)).to_be_visible()
                        tab(team, "Seguimiento")
                        expect(surface.get_by_role("button", name="Nuevo seguimiento")).to_be_visible()
                        tab(team, "Reportes")
                        expect(surface.get_by_role("heading", name="Informes mensuales")).to_be_visible()
                        expect(surface.get_by_role("button", name="Carga de PDF anterior")).to_be_visible()
                        assert surface.evaluate("el => el.scrollWidth <= el.clientWidth + 3")
                        admin = sign_in("editorial-admin", 1280)
                        goto(admin, "Marketing digital")
                        expect(admin.get_by_role("button", name="Editar ficha")).to_be_visible()
                        expect(admin.get_by_role("table", name="Contenido contratado")).to_be_visible()
                        action(admin, "Editar ficha")
                        admin_goal = admin.get_by_test_id("stMain").locator(".st-key-am_goal_row_0")
                        expect(admin_goal.get_by_role("spinbutton", name="Cantidad")).to_have_value("5")
                        admin_goal.get_by_text("Detalles · meta 1", exact=True).click()
                        expect(admin_goal.get_by_role("textbox", name="Nombre de la pieza (opcional)")).to_have_value("Cuota demo")
                        expect(admin_goal.get_by_role("textbox", name="Pauta o condición")).to_have_value("Si hay material de prueba")
                        expect(admin_goal.get_by_role("combobox", name=re.compile("Modalidad$"))).to_have_accessible_name(
                            "Selected Condicional. Modalidad")
                        expect(admin_goal.get_by_text("Carrusel", exact=True)).to_be_visible()
                        dates = admin_goal.get_by_test_id("stDateInput").locator("input")
                        expect(dates.nth(0)).to_have_value(active_month.strftime("%Y/%m/%d"))
                        expect(dates.nth(1)).to_have_value((active_month + timedelta(days=8)).strftime("%Y/%m/%d"))
                        for i, instruction in ((1, "Replicar Instagram"), (2, "Día por medio")):
                            item = admin.get_by_test_id("stMain").locator(f".st-key-am_goal_row_{i}")
                            expect(item.get_by_role("textbox", name="Pauta o condición")).to_have_value(instruction)
                            expect(item.get_by_role("spinbutton", name="Cantidad (opcional)")).to_have_value("")
                        expect(admin.get_by_role("radio", name="Contenidos", exact=True)).to_have_count(0)
                        expect(admin.get_by_role("radio", name="Reportes", exact=True)).to_have_count(0)
                        browser.close()
                        print("OK: Marketing digital, roles, navegación a 390 px y borradores.")
                        return
                    if "--role-views" in sys.argv:
                        client = sign_in("editorial-a", 390)
                        expect(client.get_by_text("Qué necesita tu atención", exact=True)).to_be_visible()
                        summary = client.get_by_role("table", name="Contenido contratado")
                        expect(summary.get_by_text("3 por semana *", exact=True)).to_be_visible()
                        expect(summary.get_by_text("Instagram", exact=True)).to_be_visible()
                        assert summary.evaluate("el => el.scrollWidth <= el.clientWidth + 2")
                        assert client.get_by_test_id("stMain").evaluate("el => el.scrollWidth <= el.clientWidth + 3")
                        assert client.evaluate("""() => {
                            const card = document.querySelector('.am-svc');
                            const attention = [...document.querySelectorAll('h3')].find(h => h.textContent.includes('Qué necesita tu atención'));
                            return card.getBoundingClientRect().bottom <= attention.getBoundingClientRect().top;
                        }""")
                        if os.environ.get("AM_HUB_SMOKE_SERVICE_MOBILE_PNG"):
                            client.locator(".am-svc").screenshot(path=os.environ["AM_HUB_SMOKE_SERVICE_MOBILE_PNG"])
                        expect(client.get_by_text("Nota interna de prueba", exact=True)).to_have_count(0)
                        action(client, "Ver estrategia")
                        expect(client.get_by_text("Estrategia visible de prueba", exact=True)).to_be_visible()
                        goto(client, "Calendario")
                        expect(client.get_by_role("combobox", name=re.compile("Mes$"))).to_be_visible()
                        expect(client.get_by_role("button", name="Seguimiento con cliente")).to_have_count(0)
                        expect(client.get_by_role("button", name="Estrategia", exact=True)).to_have_count(0)
                        goto(client, "Reportes")
                        expect(client.get_by_role("heading", name="Informes mensuales")).to_be_visible()
                        goto(client, "Inicio")
                        expect(client.get_by_role("radio", name="Campañas")).to_have_count(0)
                        expect(client.get_by_text("Pedido no compartido", exact=True)).to_have_count(0)
                        action(client, "Ver solicitud de insumo")
                        expect(client.get_by_role("heading", name="Pedido de logo de prueba")).to_be_visible()
                        expect(client.get_by_role("textbox", name="Observación para AM")).to_be_visible()
                        goto(client, "Inicio")
                        action(client, "Revisar aprobaciones")
                        expect(client.get_by_role("heading", name="Pieza compartida de prueba")).to_be_visible()
                        expect(client.get_by_text("Pieza secreta de prueba", exact=True)).to_have_count(0)
                        goto(client, "Inicio")
                        action(client, "Ver pedidos de material")
                        expect(client.get_by_text("Grabación pedida", exact=True)).to_be_visible()
                        expect(client.get_by_text("Insumo de otra cuenta", exact=True)).to_have_count(0)
                        other = sign_in("editorial-c", 390)
                        expect(other.get_by_role("radio", name="Campañas")).to_be_attached()
                        expect(other.get_by_text("Qué necesita tu atención", exact=True)).to_be_visible()
                        expect(other.get_by_text("Todavía no hay cantidades contratadas compartidas.", exact=True)).to_be_visible()
                        expect(other.get_by_text("Estrategia interna de prueba", exact=False)).to_have_count(0)
                        expect(other.get_by_text("Tarjeta interna de prueba", exact=True)).to_have_count(0)
                        admin = sign_in("editorial-admin", 1280)
                        goto(admin, "Vista cliente")
                        expect(admin.get_by_text("Qué necesita tu atención", exact=True)).to_be_visible()
                        desktop_summary = admin.get_by_role("table", name="Contenido contratado")
                        expect(desktop_summary).to_be_visible()
                        assert desktop_summary.evaluate("el => el.scrollWidth <= el.clientWidth + 2")
                        if os.environ.get("AM_HUB_SMOKE_SERVICE_DESKTOP_PNG"):
                            admin.locator(".am-svc").screenshot(path=os.environ["AM_HUB_SMOKE_SERVICE_DESKTOP_PNG"])
                        expect(admin.get_by_role("button", name="Ver solicitud de insumo")).to_be_disabled()
                        expect(admin.get_by_text("Pedido no compartido", exact=True)).to_have_count(0)
                        action(admin, "Cuenta corriente")
                        expect(admin.get_by_role("button", name="Marcar como pagado")).to_have_count(0)
                        admin.get_by_text("Comprobantes cargados", exact=True).click()
                        expect(admin.get_by_text(re.compile("Descargar demo-a.pdf"))).to_be_visible()
                        expect(admin.get_by_text(re.compile("demo-otra.pdf"))).to_have_count(0)
                        goto(admin, "Administración")
                        expect(admin.get_by_role("radio", name="Edición rápida")).to_be_attached()
                        team = sign_in("editorial-team", 1280)
                        goto(team, "Reportes")
                        expect(team.get_by_role("heading", name="Informes mensuales")).to_be_visible()
                        expect(team.get_by_role("button", name="Carga de PDF anterior", exact=True)).to_be_visible()
                        expect(team.get_by_role("radio", name="Tareas internas")).to_be_attached()
                        browser.close()
                        print("OK: Inicio, accesos a insumos/aprobaciones, pauta, vista previa y reportes del equipo.")
                        return
                    if "--weekly-ideas" in sys.argv:
                        team = sign_in("editorial-team", 1280)
                        goto(team, "Contenidos")
                        team.get_by_text("Propuestas IA · internas", exact=True).click()
                        expect(team.get_by_text(re.compile("Contexto por completar"))).to_be_visible()
                        def select(label, choice):
                            combo = team.get_by_role("combobox", name=re.compile(label+"$"))
                            combo.click()
                            team.get_by_role("option", name=choice, exact=True).click()
                        select("Acción", "Agregar propuesta")
                        for label, value in (("Título", "Propuesta semanal ficticia"), ("Ángulo práctico", "Caso concreto"),
                                             ("Bajada", "Texto listo para revisar.")):
                            widget = team.get_by_role("textbox", name=label, exact=True)
                            widget.fill(value)
                            widget.press("Tab")
                        select("Origen", "Pedido del cliente")
                        action(team, "Guardar propuesta")
                        select("Acción", "Ver propuestas")
                        expect(team.get_by_text("Propuesta semanal ficticia", exact=True)).to_be_visible()
                        expect(team.get_by_role("heading", name="Propuesta semanal ficticia")).to_have_count(0)
                        select("Gestionar propuesta", "Pasar al calendario")
                        action(team, "Crear borrador privado")
                        expect(team.get_by_role("heading", name="Propuesta semanal ficticia")).to_be_visible()
                        action(team, "Ver detalle")
                        expect(team.get_by_text("Referencia interna de la propuesta", exact=True)).to_be_visible()
                        expect(team.get_by_role("button", name="Compartir para revisión")).to_be_visible()
                        client = sign_in("editorial-a", 390)
                        goto(client, "Calendario")
                        expect(client.get_by_text("Propuestas IA · internas", exact=True)).to_have_count(0)
                        expect(client.get_by_text("Propuesta semanal ficticia", exact=True)).to_have_count(0)
                        other = sign_in("editorial-c", 390)
                        goto(other, "Calendario")
                        expect(other.get_by_text("Propuestas IA · internas", exact=True)).to_have_count(0)
                        expect(other.get_by_text("Propuesta semanal ficticia", exact=True)).to_have_count(0)
                        browser.close()
                        print("OK: propuesta interna del equipo, borrador real y sin exposición a clientes.")
                        return
                    if "--calendar-periods" in sys.argv:
                        team = sign_in("editorial-team", 1280)
                        goto(team, "Contenidos")
                        expect(team.get_by_role("combobox", name=re.compile("Mes$"))).to_have_accessible_name(
                            f"Selected {month_label(active_month)}. Mes")
                        month(team, earlier_month)
                        expect(team.get_by_text("Historial aprobado", exact=True)).to_be_visible()
                        expect(team.get_by_text("Borrador anterior privado", exact=True)).to_be_visible()
                        expect(team.get_by_text("Segunda semana", exact=True)).to_be_visible()
                        expect(team.get_by_text("Otra cuenta privada", exact=True)).to_have_count(0)
                        week_for(team, earlier_weeks[1][0])
                        expect(team.get_by_text("Segunda semana", exact=True)).to_be_visible()
                        expect(team.get_by_text("Historial aprobado", exact=True)).to_have_count(0)
                        client = sign_in("editorial-a", 390)
                        goto(client, "Calendario")
                        month(client, earlier_month)
                        expect(client.get_by_text("Historial aprobado", exact=True)).to_be_visible()
                        expect(client.get_by_role("link", name="Ver diseño")).to_have_attribute(
                            "href", "https://www.canva.com/design/fixture")
                        expect(client.get_by_text("Borrador anterior privado", exact=True)).to_have_count(0)
                        week_for(client, earlier_weeks[1][0])
                        expect(client.get_by_text("Segunda semana", exact=True)).to_be_visible()
                        expect(client.get_by_text("Historial aprobado", exact=True)).to_have_count(0)
                        expect(client.get_by_text("Otra cuenta privada", exact=True)).to_have_count(0)
                        assert client.get_by_test_id("stMain").evaluate("el => el.scrollWidth <= el.clientWidth + 3")
                        browser.close()
                        print("OK: mes actual, histórico, dos semanas, equipo, cliente y móvil.")
                        return
                    if "--tracking-resources" in sys.argv:
                        team = sign_in("editorial-team", 390)
                        goto(team, "Contenidos")
                        tab(team, "Seguimiento")
                        action(team, "Nuevo seguimiento")
                        team.get_by_role("textbox", name="Título del seguimiento").fill("Seguimiento de prueba")
                        team.get_by_text("Archivos y enlaces", exact=True).click()
                        team.get_by_role("textbox", name="Agregar enlace HTTPS").fill("https://example.org/guia")
                        team.get_by_role("textbox", name="Nombre del enlace").fill("Guía de ejemplo")
                        media = b"%PDF-1.4\n% Demo\n"
                        team.locator('input[type="file"]').set_input_files(
                            {"name": "privado.pdf", "mimeType": "application/pdf", "buffer": media})
                        action(team, "Guardar seguimiento")
                        expect(team.get_by_text("privado.pdf", exact=True)).to_be_visible()
                        action(team, "Preparar descarga de privado.pdf")
                        expect(team.get_by_text("privado.pdf", exact=True)).to_be_visible()
                        with team.expect_download() as saved:
                            try:
                                team.frame_locator('iframe[srcdoc]').get_by_text("Descargar archivo").click()
                            except Exception:
                                print(team.get_by_test_id("stMain").aria_snapshot(), file=sys.stderr)
                                raise
                        assert Path(saved.value.path()).read_bytes() == media
                        action(team, "Compartir actualización")
                        client = sign_in("editorial-a", 390)
                        goto(client, "Calendario")
                        tab(client, "Seguimiento")
                        action(client, "Ver detalle")
                        expect(client.get_by_text("Archivos y enlaces", exact=True)).to_have_count(0)
                        action(team, "Volver al seguimiento")
                        action(team, "Editar")
                        team.get_by_text("Archivos y enlaces", exact=True).click()
                        team.get_by_role("textbox", name="Dirección HTTPS").fill("https://example.org/actualizada")
                        team.get_by_text("Incluir al compartir", exact=True).first.click()
                        team.get_by_text("Quitar de la tarjeta", exact=True).last.click()
                        action(team, "Guardar seguimiento")
                        expect(team.get_by_text("privado.pdf", exact=True)).to_have_count(0)
                        expect(team.get_by_role("button", name="Compartir actualización")).to_be_disabled()
                        team.get_by_text("Confirmo los archivos y enlaces que verá el cliente", exact=True).click()
                        action(team, "Compartir actualización")
                        goto(client, "Aprobaciones")
                        goto(client, "Calendario")
                        tab(client, "Seguimiento")
                        link_label = client.get_by_text("Guía de ejemplo", exact=True)
                        detail_button = client.get_by_role("button", name="Ver detalle", exact=True)
                        expect(link_label.or_(detail_button)).to_be_visible()
                        if detail_button.is_visible():
                            detail_button.click()
                        expect(client.get_by_text("Guía de ejemplo", exact=True)).to_be_visible()
                        expect(client.get_by_role("link", name="Abrir enlace")).to_have_attribute(
                            "href", "https://example.org/actualizada")
                        expect(client.get_by_text("privado.pdf", exact=True)).to_have_count(0)
                        other = sign_in("editorial-c", 390)
                        goto(other, "Calendario")
                        tab(other, "Seguimiento")
                        expect(other.get_by_text("Seguimiento de prueba", exact=True)).to_have_count(0)
                        browser.close()
                        print("OK: recursos en móvil, descarga, edición, retiro, confirmación y aislamiento.")
                        return
                    admin = sign_in("editorial-admin", 1280)
                    started = time.perf_counter()
                    goto(admin, "Contenidos")
                    expect(admin.get_by_role("button", name="Filtros", exact=True)).to_be_visible()
                    print(f"PERF desktop contenidos {(time.perf_counter()-started)*1000:.0f}ms", flush=True)
                    if os.environ.get("AM_HUB_SMOKE_EMPTY_DESKTOP_PNG"):
                        admin.screenshot(path=os.environ["AM_HUB_SMOKE_EMPTY_DESKTOP_PNG"])
                    tab(admin, "Inicio")
                    admin.get_by_role("button", name="Editar ficha", exact=True).click()
                    admin.get_by_text("Exclusiones y observaciones", exact=True).click()
                    for label, value in [("¿Qué contrató el cliente?", "Servicio editorial de prueba"),
                                         ("Qué incluye", "Planificación y piezas de prueba"),
                                         ("Notas privadas del equipo", "Ficha interna: no compartir")]:
                        widget = admin.get_by_role("textbox", name=label, exact=True)
                        widget.fill(value)
                        widget.press("Tab")
                    expect(admin.get_by_role("button", name="Compartir con el cliente", exact=True)).to_have_count(0)
                    admin.get_by_role("button", name="Agregar meta", exact=True).click()
                    admin.get_by_text("Detalles · meta 1", exact=True).click()
                    goal = admin.get_by_role("textbox", name="Nombre de la pieza (opcional)", exact=True)
                    goal.fill("Feed de prueba")
                    goal.press("Tab")
                    qty = admin.get_by_role("spinbutton", name="Cantidad", exact=True)
                    qty.fill("4")
                    qty.press("Tab")
                    expect(admin.get_by_text("Instagram · Feed de prueba · 4 por semana", exact=True)).to_be_visible()
                    admin.get_by_role("button", name="Agregar enlace", exact=True).click()
                    for label, value in [("Nombre del enlace", "Guía ficticia"), ("Enlace HTTPS", "http://example.com/prueba")]:
                        widget = admin.get_by_role("textbox", name=label, exact=True)
                        widget.fill(value)
                        widget.press("Tab")
                    admin.get_by_role("button", name="Guardar borrador", exact=True).click()
                    expect(admin.get_by_text(re.compile("Usá un enlace HTTPS"))).to_be_visible()
                    expect(admin.get_by_role("textbox", name="Nombre del enlace")).to_have_value("Guía ficticia")
                    url_field = admin.get_by_role("textbox", name="Enlace HTTPS", exact=True)
                    url_field.fill("https://example.com/prueba")
                    url_field.press("Tab")
                    goto(admin, "Materiales")
                    goto(admin, "Contenidos")
                    expect(admin.get_by_role("textbox", name="¿Qué contrató el cliente?")).to_have_value("Servicio editorial de prueba")
                    expect(admin.get_by_role("textbox", name="Enlace HTTPS")).to_have_value("https://example.com/prueba")
                    admin.get_by_role("button", name="Guardar borrador", exact=True).click()
                    expect(admin.get_by_role("button", name="Compartir con el cliente", exact=True)).to_be_visible()
                    expect(admin.get_by_role("link", name=re.compile("Guía ficticia"))).to_be_visible()
                    # Build the calendar first; the tracking form is exercised after
                    # the editorial/mobile checks so its data cannot mask regressions.
                    action(admin, "Crear estrategia")
                    for label, value in [("Objetivo del mes", "Mostrar experiencia con casos prácticos."),
                                         ("Audiencia", "Equipos y empresas"),
                                         ("Pilares de contenido", "Educación práctica"),
                                         ("Insumos y dependencias", "CONTROL INTERNO DE PRUEBA")]:
                        widget = admin.get_by_role("textbox", name=label, exact=True)
                        widget.fill(value)
                        widget.press("Tab")
                    admin.get_by_role("button", name="Guardar estrategia").click()
                    expect(admin.get_by_role("button", name="Compartir estrategia con el cliente")).to_be_visible()
                    action(admin, "Editar foco semanal")
                    focus = admin.get_by_role("textbox", name="Foco semanal", exact=True)
                    focus.press_sequentially("Casos breves para Instagram")
                    focus.press("Tab")
                    admin.get_by_role("button", name="Guardar foco").click()
                    today = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
                    next_monday = today + timedelta(days=7 - today.weekday())
                    focus_week = admin.get_by_role("combobox", name=re.compile(r"\. Semana$")).filter(visible=True)
                    focus_week.click()
                    admin.get_by_role("option", name=next_monday.isoformat(), exact=True).click()
                    expect(focus_week).to_have_accessible_name(
                        f"Selected {next_monday.isoformat()}. Semana")
                    focus = admin.get_by_role("textbox", name="Foco semanal", exact=True)
                    expect(focus).to_have_value("")
                    focus.press_sequentially("Guías para la semana elegida")
                    focus.press("Tab")
                    admin.get_by_role("button", name="Guardar foco").click()
                    action(admin, "Volver")
                    tab(admin, "Calendario")
                    expect(admin.get_by_role("button", name="Nueva pieza", exact=True)).to_be_visible()
                    week_for(admin, next_monday)
                    tab(admin, "Estrategia")
                    expect(admin.get_by_text("Instagram: Guías para la semana elegida", exact=True)).to_be_visible()
                    tab(admin, "Calendario")
                    admin.get_by_text("Agendar jornada", exact=True).click()
                    for label, value in [("Nombre de la jornada", "Grabación de prueba"),
                                         ("Responsable de la jornada", "Equipo ficticio"),
                                         ("Locación (interna por defecto)", "Sala interna de prueba"),
                                         ("Agenda y lista de tomas (visible al compartir)", "Grabar dos entrevistas.")]:
                        widget = admin.get_by_role("textbox", name=label, exact=True)
                        widget.fill(value)
                        widget.press("Tab")
                    admin.get_by_role("button", name="Guardar jornada").press("Enter")
                    expect(admin.get_by_role("heading", name="Grabación de prueba")).to_be_visible()
                    admin.get_by_text("Nueva pieza", exact=True).click()
                    admin.get_by_role("textbox", name="Título", exact=True).fill("Pieza sintética semanal")
                    copy = admin.get_by_role("textbox", name="Copy", exact=True)
                    copy.fill("Primera línea\n\nTexto de demo, sin información real.")
                    copy.press("Tab")
                    pixel = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR3sAAAAASUVORK5CYII=")
                    video = os.environ.get("AM_HUB_TEST_VIDEO")
                    media = ({"name": "demo.mp4", "mimeType": "video/mp4", "buffer": Path(video).read_bytes()}
                             if video else {"name": "demo.png", "mimeType": "image/png", "buffer": pixel})
                    admin.locator('input[type="file"]').set_input_files(media)
                    expect(admin.get_by_text(media["name"], exact=True)).to_be_visible()
                    admin.get_by_role("button", name="Crear borrador").click()
                    expect(admin.get_by_role("heading", name="Pieza sintética semanal")).to_be_visible()
                    client = sign_in("editorial-a", 390)
                    goto(client, "Plan de trabajo")
                    client.get_by_role("button", name="Ver estrategia y agenda editorial").click()
                    expect(client.get_by_text("No hay piezas ni jornadas para esta vista.")).to_be_visible()
                    if os.environ.get("AM_HUB_SMOKE_EMPTY_MOBILE_PNG"):
                        client.screenshot(path=os.environ["AM_HUB_SMOKE_EMPTY_MOBILE_PNG"])
                    tab(client, "Estrategia")
                    expect(client.get_by_text("Todavía no hay estrategia compartida.", exact=True)).to_be_visible()
                    expect(client.get_by_text("Servicio contratado", exact=True)).to_have_count(0)
                    tab(admin, "Inicio")
                    admin.get_by_role("button", name="Compartir con el cliente", exact=True).click()
                    expect(admin.get_by_text("Visibilidad en el portal", exact=True)).to_be_visible()
                    tab(admin, "Estrategia")
                    action(admin, "Compartir estrategia con el cliente")
                    expect(admin.get_by_role("button", name="Compartir estrategia con el cliente")).to_have_count(0)
                    tab(admin, "Calendario")
                    action(admin, "Ver jornada")
                    admin.get_by_role("button", name="Compartir jornada con el cliente").click()
                    expect(admin.get_by_role("button", name="Compartir jornada con el cliente")).to_have_count(0)
                    action(admin, "Volver a la agenda")
                    action(admin, "Ver detalle")
                    admin.get_by_role("button", name="Compartir para revisión").click()
                    expect(admin.get_by_role("button", name="Compartir para revisión")).to_have_count(0)
                    goto(client, "Aprobaciones")
                    expect(client.get_by_role("heading", name="Pieza sintética semanal")).to_be_visible()
                    started = time.perf_counter()
                    action(client, "Ver imagen o video")
                    preview = client.frame_locator('iframe[srcdoc]')
                    if video:
                        player = preview.locator("video")
                        expect(player).to_be_visible()
                        player.evaluate("v => v.readyState >= 1 ? true : new Promise((ok, fail) => {v.addEventListener('loadedmetadata',ok,{once:true}); v.addEventListener('error',fail,{once:true})})")
                        assert player.evaluate("v => v.videoWidth > 0 && v.duration >= 5")
                    else:
                        image = preview.get_by_alt_text("Creatividad")
                        expect(image).to_be_visible()
                        assert image.evaluate("im => im.src.startsWith('data:image/png;base64,')")
                    print(f"PERF mobile preview {(time.perf_counter()-started)*1000:.0f}ms", flush=True)
                    client.get_by_role("button", name="Aprobar versión").click()
                    expect(client.get_by_role("button", name="Aprobar versión")).to_have_count(0)
                    other = sign_in("editorial-b", 390)
                    expect(other.get_by_test_id("stSidebar").get_by_text("Calendario", exact=True)).to_have_count(0)
                    expect(other.get_by_test_id("stSidebar").get_by_text("Aprobaciones", exact=True)).to_have_count(0)
                    team = sign_in("editorial-team", 1280)
                    goto(team, "Contenidos")
                    expect(team.get_by_role("button", name="Filtros", exact=True)).to_be_visible()
                    assert "Cuenta Demo C" not in team.get_by_test_id("stSidebar").inner_text()
                    workspace = team.get_by_test_id("stMain")
                    tab(team, "Estrategia")
                    expect(team.get_by_role("heading", name=re.compile("^Estrategia ·"))).to_be_visible()
                    tab(team, "Reportes")
                    expect(team.get_by_role("heading", name="Informes mensuales", exact=True)).to_be_visible()
                    tab(team, "Calendario")
                    team.set_viewport_size(dict(width=390, height=980))
                    tab(team, "Inicio")
                    team.get_by_role("button", name="Editar ficha", exact=True).click()
                    expect(team.get_by_role("textbox", name="¿Qué contrató el cliente?")).to_have_value("Servicio editorial de prueba")
                    team.get_by_role("button", name="Agregar meta", exact=True).click()
                    team.get_by_text("Detalles · meta 2", exact=True).click()
                    def choose(label, option):
                        team.locator(".st-key-am_goal_row_1").get_by_role(
                            "combobox", name=re.compile(re.escape(label)+r"$")).click()
                        team.get_by_role("option", name=option, exact=True).click()
                    choose("Modalidad", "Condicional")
                    choose("Frecuencia", "Mensual")
                    team.get_by_role("button", name="Guardar borrador", exact=True).click()
                    expect(team.get_by_text(re.compile("Indicá de qué depende"))).to_be_visible()
                    condition = team.locator(".st-key-am_goal_row_1").get_by_role("textbox", name="Pauta o condición")
                    condition.fill("Solo si hay material de prueba")
                    condition.press("Tab")
                    team.get_by_role("button", name="Guardar borrador", exact=True).click()
                    expect(team.get_by_role("button", name="Compartir con el cliente", exact=True)).to_be_visible()
                    assert workspace.evaluate("el => el.scrollWidth <= el.clientWidth + 3")
                    tab(team, "Calendario")
                    team.set_viewport_size(dict(width=1280, height=1160))
                    started = time.perf_counter()
                    goto(client, "Calendario")
                    tab(client, "Calendario")
                    month(client, next_monday)
                    week_for(client, next_monday)
                    first_piece = client.get_by_role("heading", name="Pieza sintética semanal")
                    expect(first_piece).to_be_visible()
                    print(f"PERF mobile calendario_first_piece {(time.perf_counter()-started)*1000:.0f}ms", flush=True)
                    started = time.perf_counter()
                    month(client, today)
                    week_for(client, today)
                    expect(first_piece).to_have_count(0)
                    month(client, next_monday)
                    week_for(client, next_monday)
                    expect(first_piece).to_be_visible()
                    client.get_by_test_id("stMain").evaluate("el => el.scrollTop = 0")
                    first_piece_top = first_piece.evaluate("el => el.getBoundingClientRect().top")
                    assert 0 < first_piece_top < 750, f"Primera pieza fuera del primer tramo: {first_piece_top}px"
                    if os.environ.get("AM_HUB_SMOKE_MOBILE_PNG"):
                        client.screenshot(path=os.environ["AM_HUB_SMOKE_MOBILE_PNG"])
                    if os.environ.get("AM_HUB_SMOKE_DESKTOP_PNG"):
                        team.screenshot(path=os.environ["AM_HUB_SMOKE_DESKTOP_PNG"])
                    goto(client, "Inicio")
                    expect(client.get_by_role("table", name="Contenido contratado").get_by_text(
                        "4 por semana", exact=True)).to_be_visible()
                    expect(client.get_by_text("Ficha interna: no compartir", exact=True)).to_have_count(0)
                    expect(client.get_by_text("Solo si hay material de prueba", exact=False)).to_have_count(0)
                    expect(client.get_by_role("button", name="Editar ficha", exact=True)).to_have_count(0)
                    assert client.get_by_test_id("stMain").evaluate("el => el.scrollWidth <= el.clientWidth + 3")
                    print(f"Primera pieza en el calendario móvil (sin scroll): {first_piece_top:.0f}px", flush=True)
                    goto(client, "Materiales")
                    goto(client, "Calendario")
                    tab(client, "Estrategia")
                    expect(client.get_by_text("Mostrar experiencia con casos prácticos.", exact=True)).to_be_visible()
                    expect(client.get_by_text("Instagram: Guías para la semana elegida", exact=True)).to_be_visible()
                    tab(client, "Calendario")
                    expect(client.get_by_role("heading", name="Grabación de prueba")).to_be_visible()
                    action(client, "Ver jornada")
                    expect(client.get_by_text("Grabar dos entrevistas.", exact=True)).to_be_visible()
                    expect(client.get_by_text("Sala interna de prueba", exact=False)).to_have_count(0)
                    action(client, "Volver a la agenda")
                    expect(client.get_by_text("CONTROL INTERNO DE PRUEBA", exact=True)).to_have_count(0)
                    expect(client.get_by_text("En referencia", exact=True)).to_have_count(0)
                    expect(client.get_by_text("Historial aprobado", exact=True)).to_have_count(0)
                    month(client, earlier_month)
                    expect(client.get_by_text("Historial aprobado", exact=True)).to_be_visible()
                    expect(client.get_by_text("Borrador anterior privado", exact=False)).to_have_count(0)
                    month(client, next_monday)
                    week_for(client, next_monday)
                    assert client.get_by_test_id("stMain").evaluate("el => el.scrollWidth <= el.clientWidth + 3")
                    if os.environ.get("AM_HUB_SMOKE_MOBILE_PNG"):
                        client.get_by_test_id("stMain").evaluate("el => el.scrollTop = 0")
                        client.screenshot(path=os.environ["AM_HUB_SMOKE_MOBILE_PNG"])
                    if os.environ.get("AM_HUB_SMOKE_DESKTOP_PNG"):
                        team.get_by_test_id("stMain").evaluate("el => el.scrollTop = 0")
                        team.screenshot(path=os.environ["AM_HUB_SMOKE_DESKTOP_PNG"])
                    piece = team.get_by_role("heading", name="Pieza sintética semanal", exact=True)
                    expect(piece).to_be_visible()
                    action(team, "Ver detalle")
                    action(team, "Editar")
                    revised = team.get_by_role("textbox", name="Título", exact=True)
                    revised.fill("Pieza sintética revisada")
                    revised.press("Tab")
                    team.get_by_role("button", name="Guardar cambios").click()
                    expect(team.get_by_role("heading", name="Pieza sintética revisada", exact=True)).to_be_visible()
                    team.get_by_role("button", name="Compartir para revisión").click()
                    expect(team.get_by_role("button", name="Compartir para revisión")).to_have_count(0)
                    goto(client, "Aprobaciones")
                    expect(client.get_by_role("heading", name="Pieza sintética revisada")).to_be_visible()
                    change = client.get_by_role("textbox", name="Motivo del cambio")
                    change.fill("Ajustar el ejemplo de portada")
                    change.press("Tab")
                    client.get_by_role("button", name="Pedir cambios", exact=True).click()
                    expect(client.get_by_text("No hay piezas para esta vista.", exact=True)).to_be_visible()
                    action(admin, "Volver a la agenda")
                    week_for(admin, next_monday)
                    tab(admin, "Seguimiento")
                    admin.get_by_text("Nuevo seguimiento", exact=True).click()
                    admin.get_by_text("Avance e insumos", exact=True).click()
                    tracking_title = admin.get_by_role("textbox", name="Título del seguimiento")
                    tracking_title.fill("Guía de aplicación digital de la marca")
                    tracking_title.press("Tab")
                    expect(admin.get_by_text("Tipo de seguimiento", exact=True)).to_have_count(0)
                    admin.get_by_role("combobox", name=re.compile(r"Responsable$")).click()
                    for choice in ("Alan Moreno · Equipo AM", "Staff Demo · Equipo AM", "Auditor A · Cliente",
                                   "Segundo perfil demo · Cliente", "Sin asignar"):
                        expect(admin.get_by_role("option", name=choice, exact=True)).to_be_visible()
                    for choice in ("Equipo no asignado · Equipo AM", "Auditor B · Cliente", "Auditor C · Cliente"):
                        expect(admin.get_by_role("option", name=choice, exact=True)).to_have_count(0)
                    admin.get_by_role("option", name="Segundo perfil demo · Cliente", exact=True).click()
                    request = admin.get_by_role("textbox", name="Insumo a pedir al cliente")
                    request.fill("Compartí una referencia ficticia.")
                    request.press("Tab")
                    admin.get_by_role("button", name="Guardar seguimiento").click()
                    expect(admin.get_by_role("heading", name="Guía de aplicación digital de la marca")).to_be_visible()
                    expect(admin.get_by_text("Cliente · Segundo perfil demo", exact=True)).to_be_visible()
                    action(admin, "Volver al seguimiento")
                    expect(admin.get_by_text("Pendientes sin vencimiento", exact=True)).to_be_visible()
                    expect(admin.get_by_role("textbox", name="Título del seguimiento")).to_have_count(0)
                    admin.get_by_role("button", name="Editar", exact=True).click()
                    deadline = admin.get_by_test_id("stDateInput").filter(
                        has=admin.get_by_text("Vencimiento", exact=True)).locator("input")
                    deadline.fill(next_monday.strftime("%Y/%m/%d"))
                    deadline.press("Enter")
                    expect(deadline).to_have_value(next_monday.strftime("%Y/%m/%d"))
                    admin.get_by_role("button", name="Guardar seguimiento").press("Enter")
                    expect(admin.get_by_role("textbox", name="Título del seguimiento")).to_have_count(0)
                    action(admin, "Volver al seguimiento")
                    expect(admin.get_by_text("Vencimientos de la semana", exact=True)).to_be_visible()
                    goto(client, "Calendario")
                    tab(client, "Seguimiento")
                    expect(client.get_by_role("heading", name="Guía de aplicación digital de la marca")).to_have_count(0)
                    action(admin, "Ver detalle")
                    admin.get_by_role("button", name="Compartir actualización").click()
                    expect(admin.get_by_role("button", name="Compartir actualización")).to_have_count(0)
                    goto(client, "Aprobaciones")
                    goto(client, "Calendario")
                    tab(client, "Seguimiento")
                    expect(client.get_by_text(re.compile(next_monday.strftime("%d/%m/%Y")))).to_be_visible()
                    expect(client.get_by_text("Cliente · Segundo perfil demo", exact=True)).to_be_visible()
                    expect(client.get_by_role("button", name="Editar", exact=True)).to_have_count(0)
                    expect(client.get_by_role("textbox", name="Observación para AM")).to_have_count(0)
                    client.get_by_role("button", name="Aportar insumo").click()
                    note = client.get_by_role("textbox", name="Observación para AM")
                    note.fill("Referencia ficticia para revisar")
                    note.press("Tab")
                    client.locator('input[type="file"]').set_input_files(
                        {"name": "insumo.png", "mimeType": "image/png", "buffer": pixel})
                    expect(client.get_by_text("insumo.png", exact=True)).to_be_visible()
                    client.get_by_role("button", name="Enviar insumo a AM").click()
                    expect(client.get_by_text("Referencia ficticia para revisar", exact=True)).to_be_visible()
                    expect(client.get_by_role("button", name="Enviar insumo a AM")).to_have_count(0)
                    goto(admin, "Materiales")
                    goto(admin, "Contenidos")
                    if not admin.get_by_text("Historial de insumos recibidos", exact=True).is_visible():
                        tab(admin, "Seguimiento")
                        if admin.get_by_role("button", name="Ver detalle", exact=True).is_visible():
                            admin.get_by_role("button", name="Ver detalle", exact=True).click()
                    expect(admin.get_by_text("AM · insumo recibido", exact=False)).to_be_visible()
                    admin.get_by_text("Preparar descarga privada", exact=True).click()
                    with admin.expect_download() as tracking_download:
                        admin.frame_locator('iframe[srcdoc]').get_by_text("Descargar insumo").click()
                    assert Path(tracking_download.value.path()).read_bytes() == pixel
                    goto(admin, "Reportes")
                    admin.get_by_role("button", name="Generar borrador").click()
                    close = admin.get_by_role("button", name="Cerrar versión guardada")
                    expect(close).to_be_visible()
                    admin.get_by_text("Muestras manuales · enlaces públicos", exact=True).click()
                    for field, value in [("Nombre de la muestra", "Referencia web ficticia"),
                                         ("Enlace público HTTPS", "https://example.org/publicacion")]:
                        widget = admin.get_by_role("textbox", name=field, exact=True)
                        widget.fill(value)
                        widget.press("Tab")
                    admin.get_by_text("Confirmo que el enlace ya es público", exact=True).click()
                    admin.get_by_role("button", name="Guardar muestra", exact=True).press("Enter")
                    expect(admin.get_by_text(re.compile(r"^Referencia web ficticia\b"))).to_be_visible()
                    goto(client, "Reportes")
                    expect(client.get_by_text("Todavía no hay informes mensuales compartidos.")).to_be_visible()
                    goto(client, "Calendario")
                    notes = admin.get_by_role("textbox", name="Lectura del mes y próximos pasos")
                    notes.press_sequentially("Texto del informe de prueba.")
                    notes.press("Tab")
                    admin.get_by_role("button", name="Guardar edición").click()
                    expect(admin.get_by_text("Edición guardada.", exact=True)).to_be_visible()
                    expect(notes).to_have_value("Texto del informe de prueba.")
                    expect(admin.get_by_text("Texto del informe de prueba.", exact=True).and_(
                        admin.locator("div"))).to_be_visible()
                    admin.get_by_text("Confirmar cierre interno", exact=True).click()
                    expect(close).to_be_enabled()
                    close.click()
                    closed = admin.get_by_text("Versión 1 · Cerrado · interno", exact=True)
                    expect(closed).to_be_visible()
                    expect(close).to_have_count(0)
                    goto(client, "Reportes")
                    expect(client.get_by_text("Todavía no hay informes mensuales compartidos.")).to_be_visible()
                    closed.click()
                    admin.get_by_text("Revisé que este informe no incluye información interna", exact=False).click()
                    admin.get_by_role("button", name="Compartir con el cliente").click()
                    goto(client, "Calendario")
                    goto(client, "Reportes")
                    expect(client.get_by_text("Texto del informe de prueba.")).to_be_visible()
                    separate = sign_in("editorial-c", 390)
                    goto(separate, "Calendario")
                    expect(separate.get_by_text("Servicio contratado", exact=True)).to_have_count(0)
                    expect(separate.get_by_text(re.compile(r"^En curso ·"))).to_have_count(0)
                    goto(separate, "Reportes")
                    expect(separate.get_by_text("Todavía no hay informes mensuales compartidos.")).to_be_visible()
                    client.get_by_text("Preparar PDF", exact=True).click()
                    download = client.frame_locator('iframe[srcdoc]').get_by_text("Descargar PDF")
                    with client.expect_download() as saved:
                        download.click()
                    pdf = Path(saved.value.path()).read_bytes()
                    assert pdf.startswith(b"%PDF-") and len(pdf) > 1000
                    from pypdf import PdfReader
                    pages = PdfReader(saved.value.path()).pages
                    pdf_text = " ".join(" ".join(page.extract_text().split()) for page in pages)
                    assert "Avance del servicio contratado" in pdf_text and "Feed de prueba" in pdf_text
                    assert "Red Formato Previstas Publicadas Pendientes" in pdf_text
                    assert "Muestras del mes" in pdf_text and "Referencia web ficticia" in pdf_text
                    assert "Calendario y publicaciones" not in pdf_text
                    expect(client.get_by_text("Calendario y publicaciones (automático)", exact=True)).to_have_count(0)
                    assert "Ficha interna: no compartir" not in pdf_text
                    if os.environ.get("AM_HUB_SMOKE_PDF"):
                        saved.value.save_as(os.environ["AM_HUB_SMOKE_PDF"])
                    browser.close()
                    print("OK: login, edición equipo, aprobación y cambios, foco, aislamiento, móvil y PDF.")
            except Exception:
                logs.seek(0)
                print(logs.read()[-5000:], file=sys.stderr)
                if (folder/"editorial.db").is_file():
                    with sqlite3.connect(folder/"editorial.db") as db:
                        print("Fixture report state:", db.execute(
                            "SELECT client, id, revision, json_type(body, '$.draft'), json_array_length(body, '$.closed') "
                            "FROM amhub_editorial_documents WHERE kind = 'report'").fetchall(), file=sys.stderr)
                raise
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    main()
