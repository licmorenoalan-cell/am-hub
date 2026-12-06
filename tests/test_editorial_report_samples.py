from datetime import date, datetime
from io import BytesIO

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader
from sqlalchemy import create_engine

from am_hub_editorial import Access, Editorial, META, TZ, month_bounds, planned_piece, quota_rows, report_snapshot
from am_hub_editorial_workspace_reports import render_pdf
from am_hub_report_samples import calendar_rows, calendar_samples, load_samples, manual_sample


def sample_report(tmp_path, monkeypatch):
    import am_hub_editorial
    engine = create_engine(f"sqlite:///{tmp_path / 'samples.db'}")
    META.create_all(engine)
    staff = Editorial(engine, Access("Equipo demo", "staff", ("Demo A", "Demo B")), "Demo A")
    client = Editorial(engine, Access("Perfil A", "cliente", ("Demo A",)), "Demo A")
    other = Editorial(engine, Access("Perfil B", "cliente", ("Demo B",)), "Demo B")
    buf = BytesIO()
    plate = Image.new("RGB", (600, 400), "#20466c")
    draw = ImageDraw.Draw(plate)
    draw.rectangle((28, 28, 572, 372), outline="white", width=5)
    draw.text((52, 55), "AM / PLACA FICTICIA", fill="white")
    plate.save(buf, "PNG")
    today = datetime(2026, 12, 8, 12, tzinfo=TZ)
    monkeypatch.setattr(am_hub_editorial, "now", lambda: today)
    scheduled = datetime(2026, 12, 8, 9, tzinfo=TZ)
    public = staff.save_piece(planned_piece("Placa de ejemplo", scheduled, "Instagram", "Placa", "Texto"),
                              media=("demo.png", "image/png", buf.getvalue()))
    approved = staff.save_piece(planned_piece("Reel de ejemplo", scheduled, "Instagram", "Reel", "Texto",
                                             "https://example.org/reel?x=1&y=2"))
    staff.save_piece(planned_piece("BORRADOR NO PUBLICAR", scheduled, "Web", "Novedad", "Texto"))
    staff.transition([(public, 1), (approved, 1)], "Enviado")
    client.transition([(public, 2), (approved, 2)], "Aprobado")
    staff.transition([(public, 3)], "Publicado", published_at=today)
    pieces = staff.pieces()
    auto = report_snapshot("2026-12", pieces, {}, [], [], [], [], [])
    auto["samples"] = calendar_samples(pieces, "2026-12")
    auto["calendar_shared"] = quota_rows([p for p in pieces if p.get("shared")], *month_bounds("2026-12"), {})
    staff.save_report("2026-12", 0, "regenerate", auto=auto)
    manual = manual_sample("2026-12", "Sitio de ejemplo", "Web", "Novedad", date(2026, 12, 9),
                           "https://example.org/novedad")
    staff.save_report("2026-12", 1, "edit", notes="Datos ficticios. Informe de prueba.", manual=[manual])
    staff.save_report("2026-12", 2, "close")
    assert not client.reports()
    staff.save_report("2026-12", 3, "share", version=1)
    return staff, client, other, client.reports()[0][2]["closed"][0], approved


def test_report_publication_samples_by_version_and_client(tmp_path, monkeypatch):
    staff, client, other, data, approved = sample_report(tmp_path, monkeypatch)
    samples = load_samples(client, "2026-12", data, thumbnails=True)
    assert [r["title"] for r in samples] == ["Placa de ejemplo", "Reel de ejemplo", "Sitio de ejemplo"]
    assert samples[0]["thumbnail"][0].startswith(b"\xff\xd8")
    assert samples[1]["state"] == "Aprobada, sin publicar" and not samples[1]["real"]
    assert not other.reports()
    assert [r["title"] for r in load_samples(other, "2026-12", {**data, "manual": []})] == []
    pdf = render_pdf(client.client, "2026-12", data, samples, client_view=True)
    doc = PdfReader(BytesIO(pdf))
    text = " ".join(" ".join(page.extract_text().split()) for page in doc.pages)
    for phrase in ("Red Formato Previstas Publicadas Pendientes", "Muestras del mes",
                   "Publicación real", "Aprobada, sin publicar", "publicación no verificada"):
        assert phrase in text
    assert "BORRADOR NO PUBLICAR" not in text
    assert "Calendario y publicaciones" not in text
    assert text.count("Placa de ejemplo") == 1
    assert text.count("Reel de ejemplo") == 1
    assert "Resumen del mes" in text and "Otros hitos del mes" not in text
    assert len(calendar_rows(data, client=True)) == 2
    assert abs(float(doc.pages[0].mediabox.width) - 595.28) < 1
    links = [annotation.get_object()["/A"]["/URI"] for p in doc.pages
             for annotation in p.get("/Annots", []) if annotation.get_object().get("/A")]
    assert links == ["https://example.org/reel?x=1&y=2", "https://example.org/novedad"]
    staff.save_piece(planned_piece("Nueva versión privada", datetime(2026, 12, 8, 9, tzinfo=TZ),
                                   "Instagram", "Reel", "Texto"), ident=approved, expected=3)
    assert [p["title"] for p in load_samples(client, "2026-12", data)] == ["Placa de ejemplo", "Sitio de ejemplo"]


def test_manual_sample_rejects_insecure_or_wrong_month():
    with pytest.raises(ValueError):
        manual_sample("2026-12", "Demo", "Web", "Novedad", date(2026, 12, 9), "http://example.org")
    with pytest.raises(ValueError):
        manual_sample("2026-12", "Demo", "Web", "Novedad", date(2027, 1, 1), "https://example.org")
