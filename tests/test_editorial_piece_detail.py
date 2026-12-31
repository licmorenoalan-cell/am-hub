"""Presentation and exact scoped version checks without modifying editorial writers."""
from datetime import timedelta
from io import BytesIO
import pytest
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import create_engine
from am_hub_editorial import Access, Editorial, META, now, planned_piece
from am_hub_editorial_piece_detail import card_header, copy_box, exact_visible_version, exact_link, image_markup
from am_hub_editorial_review_documents import add_review_pdf, share_review_pdf


def fixture():
    db=create_engine("sqlite://")
    META.create_all(db)
    staff=Editorial(db,Access("staff","staff",("A",)),"A")
    client=Editorial(db,Access("client","cliente",("A",)),"A")
    other=Editorial(db,Access("other","cliente",("B",)),"B")
    target=BytesIO(); Image.new("RGB",(40,50),"red").save(target,"PNG")
    ident=staff.save_piece(planned_piece("<Title>",now()+timedelta(days=2),"Instagram","Carrusel",
                                         "Copy <script>\nPárrafo 2", "https://canva.link/fixture"),
                           media=("fixture.png","image/png",target.getvalue()))
    return staff,client,other,ident


def test_header_copy_and_exact_link_visibility():
    staff,client,other,ident=fixture()
    draft=staff.pieces()[0]
    assert "Borrador" in card_header(draft,staff=True)
    assert "background:#fff1c5;color:#76500a" in card_header(draft,staff=True)
    assert "&lt;Title&gt;" in card_header(draft,staff=True)
    assert "<Title>" not in card_header(draft,staff=True)
    assert "Copy &lt;script&gt;<br>Párrafo 2" in copy_box(draft["copy"])
    assert exact_link(staff,draft)==("https://canva.link/fixture",True)
    assert exact_visible_version(client,draft) is None
    assert exact_link(client,draft) is None and exact_link(other,draft) is None
    staff.transition([(ident,1)],"Enviado")
    shared=client.pieces()[0]
    assert "Listo para autorizar" in card_header(shared,staff=False)
    for staff_view in (True, False):
        assert "background:#dbeafe;color:#174778" in card_header(shared,staff=staff_view)
    assert exact_link(client,shared)==("https://canva.link/fixture",True)
    assert exact_link(client,dict(shared,url="https://canva.link/forged")) is None
    assert exact_link(other,shared) is None
    assert "data:image/png;base64," in image_markup(client.asset(ident,1),shared["title"])
    staff.save_piece(planned_piece("Nueva privada",now()+timedelta(days=2),"Instagram","Carrusel","Nuevo","https://canva.link/private"),
                     ident,2)
    assert exact_link(client,shared) is None
    assert exact_visible_version(client,shared) is None
    assert exact_link(client,staff.pieces()[0]) is None


def test_no_link_and_missing_asset():
    staff,client,other,ident=fixture()
    p=staff.pieces()[0]
    ident2=staff.save_piece(planned_piece("Sin archivo",now()+timedelta(days=1),"Instagram","Feed","Texto"))
    p=next(p for p in staff.pieces() if p["id"]==ident2)
    assert exact_link(staff,p) is None and staff.asset(ident2,1) is None
    assert "Todavía no hay copy" in copy_box("")


@pytest.mark.parametrize("staff_view", [True, False])
def test_detail_actual_controls_and_all_shared_pages(staff_view):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    st.cache_resource.clear()
    script="""
import streamlit as st
import streamlit.components.v1 as components
from io import BytesIO
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access, Editorial, META, now, planned_piece
from am_hub_editorial_review_documents import add_review_pdf, share_review_pdf
from am_hub_editorial_workspace_requests import piece_card
from datetime import timedelta
@st.cache_resource
def setup():
    db=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
    META.create_all(db)
    staff=Editorial(db,Access('staff','staff',('QA',)),'QA')
    client=Editorial(db,Access('client','cliente',('QA',)),'QA')
    buf=BytesIO();Image.new('RGB',(40,50),'red').save(buf,'PNG')
    ident=staff.save_piece(planned_piece('Carrusel de ejemplo',now()+timedelta(days=2),'Instagram','Carrusel',
                                         'Texto ficticio','https://canva.link/demo'),media=('fixture.png','image/png',buf.getvalue()))
    staff.transition([(ident,1)],'Enviado')
    pdf=BytesIO()
    pages=[Image.new('RGB',(300,400),color) for color in ('red','green','blue')]
    pages[0].save(pdf,format='PDF',save_all=True,append_images=pages[1:])
    rid=add_review_pdf(staff,ident,2,('ejemplo.pdf','application/pdf',pdf.getvalue()))
    share_review_pdf(staff,ident,3,rid)
    private=BytesIO();w=PdfWriter();w.add_blank_page(300,400);w.write(private)
    add_review_pdf(staff,ident,4,('privado.pdf','application/pdf',private.getvalue()))
    return staff,client
staff,client=setup()
repo=staff if STAFF else client
piece_card(repo,repo.pieces()[0],STAFF,{},opened=True,panel_key='fixture')
""".replace("STAFF","True" if staff_view else "False")
    app=AppTest.from_string(script).run(timeout=20)
    assert not app.exception
    markup="\n".join(m.value for m in app.markdown)
    assert "am-piece-art" in markup and "am-piece-copy" in markup and "Texto ficticio" in markup
    assert app.get("link_button")[0].label=="Abrir copia editable en Canva"
    picker=next(x for x in app.selectbox if x.label=="Página del carrusel")
    assert len(picker.options)==3
    assert any(c.value=="Placa 1 de 3" for c in app.caption)
    def rendered_page(n):
        import shutil
        if not shutil.which("pdftoppm"):
            return None
        return next(m.value for m in app.markdown if f'alt="Página {n} de 3"' in m.value)
    page1 = rendered_page(1)
    assert next(b for b in app.button if b.label=="← Anterior").disabled
    next(b for b in app.button if b.label=="Siguiente →").click().run(timeout=20)
    assert not app.exception
    assert any(c.value=="Placa 2 de 3" for c in app.caption)
    page2 = rendered_page(2)
    next(b for b in app.button if b.label=="Siguiente →").click().run(timeout=20)
    assert any(c.value=="Placa 3 de 3" for c in app.caption)
    page3 = rendered_page(3)
    if page1 is not None:
        import re
        assert len({re.search(r'base64,([^"]+)', page).group(1) for page in (page1,page2,page3)}) == 3
    assert next(b for b in app.button if b.label=="Siguiente →").disabled
    next(b for b in app.button if b.label=="← Anterior").click().run(timeout=20)
    assert any(c.value=="Placa 2 de 3" for c in app.caption)
    picker=next(x for x in app.selectbox if x.label=="Página del carrusel")
    picker.set_value(3).run(timeout=20)
    assert any(c.value=="Placa 3 de 3" for c in app.caption)
    assert not app.exception
    if staff_view:
        assert not any(b.label=="Autorizar" for b in app.button)
    else:
        assert len([b for b in app.button if b.label=="Autorizar"])==1
        assert "privado.pdf" not in "\n".join(m.value for m in app.markdown)
    st.cache_resource.clear()

def test_revoked_live_actor_cannot_approve_from_existing_detail():
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    st.cache_resource.clear()
    app=AppTest.from_string("""
import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access,Editorial,META,planned_piece,now
from am_hub_editorial_workspace_requests import piece_card
from datetime import timedelta
@st.cache_resource
def setup():
    db=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
    META.create_all(db)
    staff=Editorial(db,Access('staff','staff',('A',)),'A')
    client=Editorial(db,Access('client','cliente',('A',)),'A')
    ident=staff.save_piece(planned_piece('Test',now()+timedelta(days=1),'Instagram','Feed','Texto'))
    staff.transition([(ident,1)],'Enviado')
    return client
repo=setup()
repo.tracking_actor_check=lambda: not st.session_state.get('revoked',False)
piece_card(repo,repo.pieces()[0],False,{},opened=True,panel_key='fixture')
""").run()
    app.session_state["revoked"]=True
    next(b for b in app.button if b.label=="Autorizar").click().run()
    assert any("Tu acceso cambió" in e.value for e in app.error)
    assert "Listo para autorizar" in "\n".join(m.value for m in app.markdown)
    st.cache_resource.clear()

@pytest.mark.parametrize("canva", [True, False])
def test_missing_preview_is_clear_without_redundant_gray_warning(canva):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    st.cache_resource.clear()
    script="""
import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access,Editorial,META,planned_piece,now
from am_hub_editorial_internal_review import Policy
from am_hub_editorial_workspace_requests import piece_card
from datetime import timedelta
@st.cache_resource
def setup():
    db=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
    META.create_all(db)
    repo=Editorial(db,Access('staff','staff',('A',)),'A')
    ident=repo.save_piece(planned_piece('Web de prueba',now()+timedelta(days=1),'Web','Novedad','Texto',LINK))
    repo.internal_review_policy=Policy('staff','editor',lambda stage:True)
    return repo
repo=setup()
piece_card(repo,repo.pieces()[0],True,{},opened=True,panel_key='fixture')
""".replace("LINK",repr("https://canva.link/demo" if canva else ""))
    app=AppTest.from_string(script).run()
    assert not app.exception
    info="\n".join(x.value for x in app.info)
    captions="\n".join(x.value for x in app.caption)
    assert "Vista previa aún no adjuntada" in info
    assert ("Diseño disponible en Canva" in info)==canva
    assert "Pendiente de revisión interna." in captions
    assert "Próximo paso:" not in captions and "No usar una aprobación anterior." not in captions
    assert (any(x.label=="Abrir copia editable en Canva" for x in app.get("link_button")))==canva
    st.cache_resource.clear()

def test_exact_host_routes_assigned_operator_and_separates_client():
    """Execute only the real host scope functions, with synthetic users/DB."""
    import ast
    from pathlib import Path
    from types import SimpleNamespace
    import pandas as pd
    from am_hub_core import clientes_asignados_activos
    from am_hub_editorial_workspace_requests import open_editorial
    from am_hub_editorial_piece_detail import exact_visible_version, exact_link
    nodes=[n for n in ast.parse((Path(__file__).parents[1]/"app.py").read_text()).body
           if isinstance(n,ast.FunctionDef) and n.name in ("clientes_visibles_para_usuario","editorial_repo")]
    assert len(nodes)==2
    db=create_engine("sqlite://")
    META.create_all(db)
    staff=Editorial(db,Access("admin","staff",("A","B")),"A")
    ident=staff.save_piece(planned_piece("Borrador privado",now()+timedelta(days=1),"Instagram","Feed","Texto privado",
                                        "https://canva.link/private"))
    stale=staff.pieces()[0]
    users={"operador":{"role":"equipo"},"operador2":{"role":"equipo"},"cliente":{"role":"cliente","cliente":"B"}}
    rows=pd.DataFrame([dict(username="operador",cliente="A",activo="Sí"),
                       dict(username="operador2",cliente="B",activo="Sí")])
    clients=pd.DataFrame([dict(cliente="A"),dict(cliente="B")])
    state={"username":"operador","role":"equipo"}
    errors=[]
    env=dict(st=SimpleNamespace(session_state=state,error=errors.append),load_users=lambda:users,
             read_csv=lambda *_:clients,CLIENTES_PATH="",cargar_asignaciones_equipo=lambda:rows,
             clientes_asignados_activos=clientes_asignados_activos,editorial_para_cliente=lambda _:True,
             open_editorial=open_editorial,usar_postgres=lambda:True,get_postgres_engine=lambda:db,pd=pd)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),"host-functions","exec"),env)
    repo=env["editorial_repo"]("A")
    assert repo.access.role=="staff" and repo.access.name=="operador"
    assert repo.pieces()[0]["title"]=="Borrador privado"
    assert exact_visible_version(repo,stale) and exact_link(repo,stale)==("https://canva.link/private",True)
    assert env["editorial_repo"]("B") is None
    state.update(username="operador2",role="equipo")
    assert env["editorial_repo"]("A") is None
    op2=env["editorial_repo"]("B")
    assert not op2.pieces() and exact_link(op2,stale) is None
    state.update(username="cliente",role="cliente",cliente="B")
    assert env["editorial_repo"]("A") is None
    customer=env["editorial_repo"]("B")
    assert customer.access.role=="cliente" and not customer.pieces()
    assert exact_visible_version(customer,stale) is None
    assert errors

def test_web_novedad_exact_header_art_and_full_copy():
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    st.cache_resource.clear()
    app=AppTest.from_string('''
import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access,Editorial,META,planned_piece,now
from am_hub_editorial_workspace_requests import piece_card
from datetime import timedelta
from PIL import Image
from io import BytesIO
@st.cache_resource
def setup():
    db=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
    META.create_all(db)
    staff=Editorial(db,Access('staff','staff',('QA',)),'QA')
    client=Editorial(db,Access('client','cliente',('QA',)),'QA')
    buf=BytesIO();Image.new('RGB',(600,250),'blue').save(buf,'PNG')
    ident=staff.save_piece(planned_piece('Novedad web',now()+timedelta(days=1),'Web','Novedad','Párrafo completo 1\\n\\nPárrafo completo 2','https://canva.link/web'),media=('header.png','image/png',buf.getvalue()))
    staff.transition([(ident,1)],'Enviado')
    return client
repo=setup()
piece_card(repo,repo.pieces()[0],False,{},opened=True,panel_key='web_fixture')
''').run()
    assert not app.exception
    markup="\n".join(m.value for m in app.markdown)
    assert "Novedad web" in markup and "Web · Novedad" in markup
    assert "data:image/png;base64," in markup
    assert "Párrafo completo 1<br><br>Párrafo completo 2" in markup
    assert app.get("link_button")[0].label=="Abrir copia editable en Canva"
    assert not any("Página del carrusel" in s.label for s in app.selectbox)
    st.cache_resource.clear()


@pytest.mark.parametrize("channel,fmt", [("Instagram","Story"),("Web","Novedad"),("LinkedIn","Placa")])
@pytest.mark.parametrize("staff_view", [True, False])
def test_format_copy_rendering_does_not_change_stored_text(channel,fmt,staff_view):
    from streamlit.testing.v1 import AppTest
    script = """
import streamlit as st
from datetime import timedelta
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access, Editorial, META, now, planned_piece
from am_hub_editorial_workspace_requests import piece_card
@st.cache_resource
def setup():
    db=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
    META.create_all(db)
    staff=Editorial(db,Access('staff','staff',('QA',)),'QA')
    client=Editorial(db,Access('client','cliente',('QA',)),'QA')
    ident=staff.save_piece(planned_piece('Formato de prueba',now()+timedelta(days=2),CHANNEL,FMT,
                                         'Primero <script>\\n\\nSegundo & tercero','https://canva.link/fixture'))
    staff.transition([(ident,1)],'Enviado')
    return staff,client
staff,client=setup()
repo=staff if STAFF else client
piece=repo.pieces()[0]
piece_card(repo,piece,STAFF,{},opened=True,panel_key='fixture')
st.caption('Texto guardado correctamente' if piece["copy"] == 'Primero <script>\\n\\nSegundo & tercero' else 'ERROR')
""".replace("CHANNEL",repr(channel)).replace("FMT",repr(fmt)).replace("STAFF",repr(staff_view))
    app=AppTest.from_string(script).run(timeout=15)
    assert not app.exception
    markup=next(m.value for m in app.markdown if "am-piece-copy" in m.value)
    assert "<script>" not in markup
    if fmt == "Story":
        assert "No corresponde" in markup and "Primero" not in markup
    else:
        assert "Primero &lt;script&gt;<br><br>Segundo &amp; tercero" in markup
        assert "No corresponde" not in markup
    assert any(c.value=="Texto guardado correctamente" for c in app.caption)
