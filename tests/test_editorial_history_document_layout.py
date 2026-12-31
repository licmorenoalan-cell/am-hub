"""Historical review documents remain scoped and render without nested expanders."""
import pytest
from streamlit.testing.v1 import AppTest
from test_editorial_weekly_ui import APP, shown

@pytest.mark.parametrize("staff_view",[True,False])
def test_historic_review_pdf_can_open_inside_history(monkeypatch,staff_view):
    monkeypatch.setenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS","Cuenta Piloto QA")
    script=APP.replace("    return client", """    from io import BytesIO
    from pypdf import PdfWriter
    from am_hub_editorial_review_documents import add_review_pdf, share_review_pdf
    fields=planned_piece('Historial QA',day,'Instagram','Carrusel','Versión anterior QA','https://canva.link/old')
    ident=staff.save_piece(fields)
    staff.transition([(ident,1)],'Enviado')
    buf=BytesIO()
    w=PdfWriter();w.add_blank_page(300,400);w.write(buf)
    rid=add_review_pdf(staff,ident,2,('historico-compartido.pdf','application/pdf',buf.getvalue()))
    share_review_pdf(staff,ident,3,rid)
    add_review_pdf(staff,ident,4,('historico-privado.pdf','application/pdf',buf.getvalue()))
    staff.save_piece(dict(fields,copy='Versión nueva QA'),ident,5)
    staff.transition([(ident,6)],'Enviado')
    return STAFF""".replace("STAFF","staff" if staff_view else "client")).replace("calendar_view(fixture(), client_section='Calendario')",
        f"calendar_view(fixture(), marketing={staff_view}, staff_weekly={staff_view}, client_section='Calendario')")
    app=AppTest.from_string(script).run(timeout=20)
    if staff_view:
        app.selectbox(key="editorial_week_pick_Cuenta Piloto QA_True_False_marketing_2026-12-01").set_value("2026-12-21").run(timeout=20)
    next(b for b in shown(app,"Ver detalle") if b.proto.help=="Historial QA").click().run(timeout=20)
    assert not app.exception
    picker=next(s for s in app.selectbox if s.label=="Ver otra versión")
    picker.set_value(1).run(timeout=20)
    assert not app.exception
    assert any("historico-compartido.pdf" in m.value for m in app.markdown)
    assert any("historico-privado.pdf" in m.value for m in app.markdown)==staff_view
    assert len(shown(app,"Abrir PDF"))==(2 if staff_view else 1)
    shown(app,"Abrir PDF")[0].click().run(timeout=20)
    assert not app.exception
    assert any("Descargar PDF" in x.proto.srcdoc for x in app.get("iframe"))
