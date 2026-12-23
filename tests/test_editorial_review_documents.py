from io import BytesIO

import pytest
from pypdf import PdfWriter
from sqlalchemy import create_engine

from am_hub_editorial import Access, Conflict, Editorial, META, checked_media, now, planned_piece
from am_hub_editorial_review_documents import (PDF, add_review_pdf, checked_review_pdf, render_review_page,
                                               review_pdf, share_review_pdf)


def document(*, pages=2, active=False, encrypted=False):
    target = BytesIO()
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(300, 400)
    if active:
        writer.add_js("app.alert('test');")
    if encrypted:
        writer.encrypt("fixture")
    writer.write(target)
    return target.getvalue()


def test_pdf_is_separate_and_scoped_to_exact_version():
    db = create_engine("sqlite://")
    META.create_all(db)
    staff = Editorial(db, Access("Staff","staff",("Demo A",)), "Demo A")
    client = Editorial(db, Access("Client","cliente",("Demo A",)), "Demo A")
    other = Editorial(db, Access("Other","cliente",("Demo B",)), "Demo B")
    fields = planned_piece("Banners", now(), "Instagram", "Feed", "copy actual", "https://example.com/demo")
    png = b"\x89PNG\r\n\x1a\nfixture"
    ident = staff.save_piece(fields, media=("creatividad.png","image/png",png))
    staff.transition([(ident,1)],"Enviado")
    client.transition([(ident,2)],"Cambios solicitados","Cambiar contraste")
    data = document()
    with pytest.raises(PermissionError):
        add_review_pdf(client,ident,3,("banners.pdf",PDF,data))
    rid = add_review_pdf(staff,ident,3,("banners.pdf",PDF,data))
    assert not client.pieces()[0]["review_documents"]
    assert review_pdf(client,ident,1,rid) is None
    assert review_pdf(other,ident,1,rid) is None
    with pytest.raises(Conflict):
        share_review_pdf(staff,ident,3,rid)
    share_review_pdf(staff,ident,4,rid)
    p = client.pieces()[0]
    assert (p["state"],p["number"],p["copy"],p["url"]) == ("Cambios solicitados",1,fields["copy"],fields["url"])
    assert p["review_documents"][0]["pages"] == 2
    assert review_pdf(client,ident,1,rid).payload == data
    assert staff.asset(ident,1).payload == png
    assert staff.asset(ident,1).mime == "image/png"
    staff.save_piece(dict(fields, copy="Nueva"), ident, 5)
    assert not staff.pieces()[0].get("review_documents")
    assert review_pdf(client,ident,2,rid) is None
    assert review_pdf(client,ident,1,rid).payload == data


def test_pdf_validates_type_extension_structure_and_active_content():
    pdf = document()
    assert checked_review_pdf("comparativa.PDF", PDF, pdf)[2] == 2
    for name, mime, data in [
        ("banners.png",PDF,pdf), ("banners.pdf","image/png",pdf), ("../banners.pdf",PDF,pdf),
        ("banners.pdf",PDF,b"%PDF-1.4\nmalformado\n%%EOF"),
        ("banners.pdf",PDF,document(active=True)), ("banners.pdf",PDF,document(encrypted=True)),
        ("banners.pdf",PDF,document(pages=31)), ("banners.pdf",PDF,b"x"*(12*1024*1024+1)),
    ]:
        with pytest.raises(ValueError):
            checked_review_pdf(name,mime,data)
    with pytest.raises(ValueError):
        checked_media("banners.pdf",PDF,pdf)
    for name, mime, payload in [
        ("a.jpg","image/jpeg",b"\xff\xd8\xffpreview"),
        ("a.png","image/png",b"\x89PNG\r\n\x1a\npreview"),
        ("a.mp4","video/mp4",b"\x00\x00\x00\x18ftypmp42"),
    ]:
        assert checked_media(name,mime,payload)[1:] == (mime,payload)
    assert render_review_page(pdf,0) is None
