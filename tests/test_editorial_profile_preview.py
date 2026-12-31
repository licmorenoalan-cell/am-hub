"""Current shared version previews stay strictly inside client scope."""
from datetime import timedelta
from io import BytesIO
from html import escape
import pytest
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import create_engine
from am_hub_editorial import Access, Editorial, META, now, planned_piece
from am_hub_editorial_profile_preview import profile_groups, exact_media, profile_token, preview_cover, card_html
from am_hub_editorial_review_documents import add_review_pdf, share_review_pdf


def png(color):
    target = BytesIO()
    Image.new("RGB", (12,16), color).save(target,"PNG")
    return target.getvalue()


def pdf():
    target=BytesIO()
    writer=PdfWriter()
    for _ in range(3):
        writer.add_blank_page(300,400)
    writer.write(target)
    return target.getvalue()


@pytest.fixture
def repos(tmp_path):
    db=create_engine("sqlite:///"+str(tmp_path/"fixture.db"))
    META.create_all(db)
    return (Editorial(db,Access("staff","staff",("A","B")),"A"),
            Editorial(db,Access("client","cliente",("A",)),"A"),
            Editorial(db,Access("foreign","cliente",("B",)),"B"))


def latest(repo, ident):
    return next(p for p in repo.pieces() if p["id"]==ident)


def create(staff,title,delta,channel="Instagram",fmt="Feed",share=True,media=None):
    ident=staff.save_piece(planned_piece(title,now()+timedelta(days=delta),channel,fmt,"Copy <privado>"),media=media)
    if share: staff.transition([(ident,1)],"Enviado")
    return ident


def test_profile_scope_state_channel_and_order(repos):
    staff,client,foreign=repos
    old=create(staff,"Anterior",1)
    new=create(staff,"Próximo",5,fmt="Carrusel")
    story=create(staff,"Historia",3,fmt="Story")
    linkedin=create(staff,"LinkedIn",2,"LinkedIn","Placa")
    create(staff,"Borrador privado",6,share=False)
    cancelled=create(staff,"Cancelada",8); staff.transition([(cancelled,2)],"Cancelado")
    stale=create(staff,"Versión vieja",9)
    staff.save_piece(planned_piece("Nueva privada",now()+timedelta(days=9),"Instagram","Feed","Nuevo secreto"),stale,2)
    wrong=create(staff,"Web",7,"Web","Novedad")
    client.transition([(old,2)],"Aprobado")
    groups=profile_groups(client)
    assert [p["id"] for p in groups["Instagram"]]==[new,old]
    assert [p["id"] for p in groups["Historias"]]==[story]
    assert [p["id"] for p in groups["LinkedIn"]]==[linkedin]
    assert not any(profile_groups(foreign).values())
    assert not any(profile_groups(staff).values())
    assert all(secret not in str(groups) for secret in ("Borrador privado","Cancelada","Versión vieja","Nueva privada","Nuevo secreto"))


def test_exact_asset_and_stale_open_never_read_historic_or_foreign(repos):
    staff,client,foreign=repos
    ident=create(staff,"Imagen",2,media=("cover.png","image/png",png("red")))
    current=latest(client,ident)
    asset,pages=exact_media(client,current)
    assert asset.payload==png("red") and pages is None
    assert exact_media(foreign,current)==(None,None)
    assert exact_media(staff,current)==(None,None)
    thumbnail,note,_=preview_cover(client,current)
    assert thumbnail.startswith(b"\xff\xd8") and "versión" in note
    markup=card_html(current,thumbnail,note,network="Instagram")
    assert "data:image/jpeg;base64," in markup and "Por autorizar" in markup
    staff.save_piece(planned_piece("Nueva",now()+timedelta(days=2),"Instagram","Feed","nuevo"),ident,2,
                     media=("new.png","image/png",png("blue")))
    assert exact_media(client,current)==(None,None)
    assert not profile_groups(client)["Instagram"]
    staff.transition([(ident,3)],"Enviado")
    newer=latest(client,ident)
    assert profile_token(newer)!=profile_token(current)
    assert exact_media(client,newer)[0].payload==png("blue")


def test_private_and_shared_multislide_pdf_distinguished(repos):
    staff,client,foreign=repos
    ident=create(staff,"Carrusel",2,fmt="Carrusel")
    rid=add_review_pdf(staff,ident,2,("slides.pdf","application/pdf",pdf()))
    piece=latest(client,ident)
    assert preview_cover(client,piece)[1]=="Sin creatividad disponible"
    share_review_pdf(staff,ident,3,rid)
    piece=latest(client,ident)
    asset,pages=exact_media(client,piece)
    assert pages==3 and asset.mime=="application/pdf"
    assert exact_media(foreign,piece)==(None,None)
    cover,note,count=preview_cover(client,piece)
    assert count==3 and "no arte de publicación" in note
    assert cover is None or cover.startswith(b"\xff\xd8")
    assert "PDF de revisión" in card_html(piece,cover,note,network="Instagram")


def test_linkedin_escaped_copy_and_missing_asset(repos):
    staff,client,_=repos
    ident=create(staff,"<script>alert(1)</script>",2,"LinkedIn","Placa")
    piece=latest(client,ident)
    cover,note,_=preview_cover(client,piece)
    markup=card_html(piece,cover,note,network="LinkedIn")
    assert cover is None and "Sin imagen de portada" in markup
    assert "<script>" not in markup and "&lt;script&gt;" in markup
    assert "Copy &lt;privado&gt;" in markup
    assert "am-profile-state sent" in markup
    markup=card_html(dict(piece,copy="Primero <script>\n\nSegundo & tercero"),cover,note,network="LinkedIn")
    assert "Primero &lt;script&gt;<br><br>Segundo &amp; tercero" in markup

def test_calendar_profile_entry_exact_approval_and_history_hidden(monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st
    st.cache_resource.clear()
    monkeypatch.setenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS","Cuenta QA")
    app=AppTest.from_string("""
import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access, Editorial, META, now, planned_piece
from am_hub_editorial_workspace_requests import calendar_view
from datetime import timedelta
@st.cache_resource
def fixture():
    db=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
    META.create_all(db)
    staff=Editorial(db,Access('staff','staff',('Cuenta QA',)),'Cuenta QA')
    client=Editorial(db,Access('client','cliente',('Cuenta QA',)),'Cuenta QA')
    ident=staff.save_piece(planned_piece('Compartida',now()+timedelta(days=2),'Instagram','Feed','Copy visible'))
    staff.transition([(ident,1)],'Enviado')
    staff.save_piece(planned_piece('Borrador secreto',now()+timedelta(days=2),'Instagram','Feed','Secreto'))
    ident=staff.save_piece(planned_piece('Post LinkedIn',now()+timedelta(days=3),'LinkedIn','Placa','Texto Linkedin'))
    staff.transition([(ident,1)],'Enviado')
    return client
calendar_view(fixture(),client_section='Calendario')
""").run(timeout=15)
    assert not app.exception
    def click(label):
        return next(el for el in app.button if el.label==label).click().run(timeout=15)
    def markdown():
        return "\n".join(el.value for el in app.markdown)
    click("Vista previa del perfil")
    assert "Vista previa del perfil" in markdown()
    assert "Compartida" in markdown() and "Borrador secreto" not in markdown()
    assert "Post LinkedIn" not in markdown()
    next(el for el in app.checkbox if el.label=="Solo autorizadas, programadas y publicadas").check().run()
    assert "Compartida" not in markdown()
    next(el for el in app.checkbox if el.label=="Solo autorizadas, programadas y publicadas").uncheck().run()
    app.radio[0].set_value("LinkedIn").run()
    assert "Post LinkedIn" in markdown() and "Texto Linkedin" in markdown()
    app.radio[0].set_value("Instagram").run()
    click("Ver detalle")
    assert not app.exception
    assert "Copy visible" in markdown()
    assert not any(e.label=="Historial y versiones" for e in app.expander)
    assert len([e for e in app.button if e.label=="Autorizar"])==1
    click("Autorizar")
    assert not app.exception
    assert "Vista previa del perfil" in markdown() and "Autorizado" in markdown()
    assert app.success
    assert "Borrador secreto" not in markdown()
    st.cache_resource.clear()

def test_published_date_order_and_state_labels(repos):
    staff,client,_=repos
    actual=create(staff,"Publicada",-5)
    scheduled=create(staff,"Programada",4)
    approved=create(staff,"Aprobada",2)
    client.transition([(actual,2),(scheduled,2),(approved,2)],"Aprobado")
    staff.transition([(actual,3)],"Publicado",published_at=now())
    staff.transition([(scheduled,3)],"Programado")
    rows=profile_groups(client)["Instagram"]
    assert [p["id"] for p in rows]==[scheduled,approved,actual]
    for p,label in zip(rows,["Programación interna","Autorizado","Publicado registrado"]):
        assert label in card_html(p,None,"Sin creatividad disponible",network="Instagram")
