import io
import base64
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from pypdf import PdfReader
from streamlit.testing.v1 import AppTest

from am_hub_demo_readonly import PERIOD, SESSION, SCHOOLS, active, invite_label, proof, report_bytes, report_data

ACCESS = "sample-key-only-for-test"


class DemoReadonlyTests(unittest.TestCase):
    def test_access_fails_closed(self):
        now = datetime(2026, 12, 15, tzinfo=timezone.utc)
        digest = proof(ACCESS)
        self.assertFalse(active("", "2099-12-19T12:00:00Z", now))
        self.assertFalse(active(digest, "2026-12-14T12:00:00Z", now))
        self.assertFalse(active(digest, "2026-12-19T12:00:00", now))
        self.assertTrue(active(digest, "2026-12-19T12:00:00Z", now))

    def test_safe_label(self):
        value = base64.urlsafe_b64encode("Red Educativa Demo".encode()).decode().rstrip("=")
        self.assertEqual(invite_label(f"am1.{value}." + "a" * 43), "Red Educativa Demo")
        self.assertEqual(invite_label("am1.PHNjcmlwdD4." + "a" * 43), "Demo para redes educativas")

    def test_filters_and_actual_pdf(self):
        all_rows = report_data("Toda la red")["auto"]["calendar"]
        self.assertEqual(sum(x["planificado"] for x in all_rows), 6)
        self.assertEqual(sum(x["planificado"] for x in report_data(SCHOOLS[0])["auto"]["calendar"]), 3)
        pdf = PdfReader(io.BytesIO(report_bytes(SCHOOLS[0])))
        text = "".join(p.extract_text() for p in pdf.pages)
        self.assertIn("Datos ficticios", text)
        self.assertIn(PERIOD, text)
        self.assertIn(SCHOOLS[0], text)
        self.assertNotIn(SCHOOLS[1], text)

    @patch.dict(os.environ, {"AM_READONLY_DEMO_SHA256": proof(ACCESS), "AM_READONLY_DEMO_EXPIRES": "2099-12-19T12:00:00Z"})
    def test_actual_app_demo_route_and_read_only(self):
        t = AppTest.from_file("app.py", default_timeout=20)
        t.query_params["demo"] = "read-only"
        t.query_params["tracking_client"] = "Otro cliente"
        t.query_params["tracking_card"] = "otra-tarjeta"
        t.run()
        self.assertFalse(t.exception)
        self.assertEqual(t.title[0].value, "Demo para redes educativas")
        self.assertFalse(t.radio)
        t.text_input[0].set_value("bad code"); t.button[0].click().run()
        self.assertTrue(t.error)
        self.assertFalse(t.radio)
        t.text_input[0].set_value(ACCESS); t.button[0].click().run()
        self.assertFalse(t.exception)
        self.assertIn(SESSION, t.session_state)
        t.radio(key="_demo_section").set_value("Calendario").run()
        self.assertFalse(t.exception)
        self.assertIn("Cómo elegir jardín", " ".join(m.value for m in t.markdown))
        t.selectbox(key="_demo_school").set_value(SCHOOLS[1]).run()
        self.assertNotIn("Cómo elegir jardín", " ".join(m.value for m in t.markdown))
        t.radio(key="_demo_section").set_value("Seguimiento").run()
        self.assertFalse(t.exception)
        next(b for b in t.button if b.label == "Ver detalle").click().run()
        self.assertFalse(t.exception)
        self.assertTrue(any("lenguaje" in m.value for m in t.markdown))
        self.assertFalse(any(b.label in {"Autorizar", "Pedir cambios", "Pedir contenido", "Compartir actualización", "Editar"} for b in t.button))
        self.assertFalse(t.get("file_uploader"))
        t.radio(key="_demo_section").set_value("Inteligencia").run()
        self.assertFalse(t.exception)
        t.radio(key="_demo_section").set_value("Reportes").run()
        next(b for b in t.button if b.label == "Generar PDF de ejemplo").click().run()
        self.assertFalse(t.exception)
        self.assertTrue(t.get("iframe"))
        with patch.dict(os.environ, {"AM_READONLY_DEMO_EXPIRES": "2020-01-01T00:00:00Z"}):
            t.run()
            self.assertFalse(t.radio)
            self.assertNotIn(SESSION, t.session_state)


if __name__ == "__main__":
    unittest.main()
