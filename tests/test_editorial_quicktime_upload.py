"""Synthetic, silent MOV fixture: private upload, validation and exact-version review."""
from datetime import datetime
from pathlib import Path
import base64
import os
import socket
import subprocess
import sys
from time import monotonic, sleep
from urllib.request import urlopen
from urllib.parse import urlsplit

import pytest
from sqlalchemy import create_engine

from am_hub_editorial import (Access, Editorial, Conflict, META, MAX_MEDIA, QUICKTIME_MIME, TZ,
                              checked_media, planned_piece)
from am_hub_editorial_internal_review import Policy, decide, request, set_brief
from am_hub_editorial_media_preview import inline_creative
from am_hub_editorial_publication_source import source
from am_hub_editorial_quicktime import valid_quicktime

FIX = Path(__file__).parent / "fixtures" / "editorial_media"
BLUE = (FIX/"silent-blue.mov").read_bytes()
AAC = (FIX/"silent-aac.mov").read_bytes()
DATE = datetime(2027,1,8,11,tzinfo=TZ)


def media(raw=BLUE,name="navidad-fixture (1).mov",mime=QUICKTIME_MIME):
    return name,mime,raw


def fields(title="Pieza MOV fixture"):
    return planned_piece(title,DATE,"Instagram","Story","Copy fixture")


def replace(raw, needle, offset, value):
    result=bytearray(raw)
    i=raw.index(needle)+offset
    result[i:i+len(value)] = value
    return bytes(result)


@pytest.mark.parametrize("raw",[BLUE,AAC])
@pytest.mark.parametrize("mime",[QUICKTIME_MIME,"video/mp4","application/octet-stream",""])
def test_real_synthetic_mov_retains_original_bytes_and_mime(raw,mime):
    assert valid_quicktime(raw)
    assert checked_media("Fixture.MOV",mime,raw)==("Fixture.MOV",QUICKTIME_MIME,raw)


@pytest.mark.parametrize("raw",[
    b"not video",
    b"\0\0\0\x14ftypqt  \0\0\0\0qt  ",
    BLUE[:100], BLUE[:-1], BLUE+b"x",
    replace(BLUE,b"qt  ",0,b"mp42").replace(b"qt  ",b"mp42"),
    replace(BLUE,b"moov",-4,b"\0\0\0\x07"),
    replace(BLUE,b"mdat",-4,b"\xff\xff\xff\xff"),
    replace(BLUE,b"vide",0,b"soun"),
    replace(BLUE,b"avc1",0,b"encv"),
    replace(BLUE,b"stco",12,b"\0\0\0\x08"), # chunk points to header
    replace(BLUE,b"stsc",16,b"\xff\xff\xff\xff"), # invalid count/mapping
    replace(BLUE,b"stsz",12,b"\xff\xff\xff\xff"), # impossible sample count
    replace(BLUE,b"\0\0\0\x0curl ",8,b"\0\0\0\0"), # nonlocal dref
    replace(BLUE,b"\0\0\0\x0curl ",4,b"urn "),
    replace(BLUE,b"stsd",8,b"\0\0\0\0"), # no sample descriptions
    replace(BLUE,b"stts",12,b"\0\0\0\x01"), # timing count contradicts actual samples
    BLUE + b"\0\0\0\x08moof",
],ids=["random","header-only","truncated-metadata","truncated-samples","trailing",
       "not-qt-brand","short-box","oversize-box","audio-only","encrypted-description",
       "offset-in-header","bad-mapping","bad-sample-count","external-reference",
       "external-urn","missing-descriptions","timing-mismatch","fragmented"])
def test_invalid_mov_rejected(raw):
    assert not valid_quicktime(raw)
    with pytest.raises(ValueError,match="MOV|25 MB"):
        checked_media(*media(raw))


def test_type_mismatch_over_limit_and_existing_formats():
    for name,mime,raw in [
        ("fake.mov",QUICKTIME_MIME,b"\xff\xd8\xffpreview"),
        ("fake.mov","image/jpeg",BLUE),("fake.mp4","video/mp4",BLUE),
        ("fake.png","image/png",BLUE),("fake.mp4",QUICKTIME_MIME,BLUE),
        ("fake.mov",QUICKTIME_MIME,b"x"*(MAX_MEDIA+1)),
        ("fake.pdf","application/pdf",b"%PDF-1.4\n%%EOF"),
    ]:
        with pytest.raises(ValueError):checked_media(name,mime,raw)
    for name,mime,raw in [
        ("a.jpg","image/jpeg",b"\xff\xd8\xffpreview"),
        ("a.png","image/png",b"\x89PNG\r\n\x1a\npreview"),
        ("a.mp4","video/mp4",b"\x00\x00\x00\x18ftypmp42"),
    ]:
        assert checked_media(name,mime,raw)==(name,mime,raw)


def test_exact_size_limit_real_container():
    amount=MAX_MEDIA-len(BLUE)
    exact=BLUE+amount.to_bytes(4,"big")+b"free"+b"\0"*(amount-8)
    assert len(exact)==MAX_MEDIA and valid_quicktime(exact)
    assert checked_media(*media(exact))[2]==exact
    assert not valid_quicktime(exact+b"\0")
    with pytest.raises(ValueError,match="25 MB"):
        checked_media(*media(exact+b"\0"))


@pytest.fixture
def accounts():
    engine=create_engine("sqlite://");META.create_all(engine)
    repos=[Editorial(engine,Access(n,r,(c,)),c) for n,r,c in
           [("reviewer","staff","A"),("editor","staff","A"),("client","cliente","A"),
            ("other","cliente","B")]]
    for repo in repos[:3]:
        repo.internal_review_policy=Policy("reviewer","editor",lambda _:True)
    return repos


def test_internal_review_exact_version_permissions_and_original_download(accounts):
    reviewer,editor,client,other=accounts
    ident=editor.save_piece(fields(),media=media(AAC))
    assert client.asset(ident,1) is None and other.asset(ident,1) is None
    assert client.pieces()==[] and other.pieces()==[]
    assert source(reviewer,ident,1,1)["kind"]=="pending"
    set_brief(reviewer,ident,1,"Brief fixture")
    request(editor,ident,2)
    decide(reviewer,ident,3,approve=True)
    assert client.asset(ident,1) is None
    reviewer.transition([(ident,4)],"Enviado")
    asset=client.asset(ident,1)
    assert asset.mime==QUICKTIME_MIME and asset.payload==AAC
    assert other.asset(ident,1) is None
    tag,download=inline_creative(asset.name,asset.mime,asset.payload,alt="Creatividad")
    encoded=base64.b64encode(AAC).decode("ascii")
    assert "<video " in tag and "data:video/quicktime;base64,"+encoded in tag
    assert 'download="navidad-fixture (1).mov"' in download and encoded in download
    assert "https:" not in tag+download and "/media/" not in tag+download
    client.transition([(ident,5)],"Aprobado")
    t=source(reviewer,ident,6,1)
    assert t["kind"]=="asset" and t["mime"]==QUICKTIME_MIME and t["payload"]==AAC
    editor.save_piece(fields("Cambio fixture"),ident,6,media=media(BLUE))
    assert client.asset(ident,2) is None and client.asset(ident,1).payload==AAC
    assert source(reviewer,ident,7,2)["kind"]=="pending"
    with pytest.raises(Conflict):source(reviewer,ident,6,1)


def test_batch_support_and_atomic_invalid_upload(accounts):
    reviewer,editor,client,_=accounts
    rows=[dict(fields("Video lote"),file="test.mov"),dict(fields("Otra pieza"),file="")]
    assert editor.create_drafts(rows,{"test.mov":media(name="test.mov")})==2
    p=next(p for p in editor.pieces() if p["title"]=="Video lote")
    assert editor.asset(p["id"],1).payload==BLUE and client.pieces()==[]
    before=editor.pieces()
    rows=[dict(fields("Nuevo 1"),file="ok.mov"),dict(fields("Nuevo 2"),file="bad.mov")]
    with pytest.raises(ValueError):
        editor.create_drafts(rows,{"ok.mov":media(name="ok.mov"),"bad.mov":media(BLUE[:-1],"bad.mov")})
    assert editor.pieces()==before
    # Enforce the stated combined limit at the storage boundary, not just UI.
    over=b"\xff\xd8\xff"+b"x"*(MAX_MEDIA//2)
    with pytest.raises(ValueError,match="lote supera"):
        editor.create_drafts([dict(fields("A"),file="a.jpg"),dict(fields("B"),file="b.jpg")],
             {"a.jpg":("a.jpg","image/jpeg",over),"b.jpg":("b.jpg","image/jpeg",over)})
    assert editor.pieces()==before


def test_download_attribute_escaped_and_legacy_preview():
    tag,download=inline_creative('"<test>.mov',QUICKTIME_MIME,BLUE,alt="Demo")
    assert 'download="&quot;&lt;test&gt;.mov"' in download and "<test>" not in download
    tag,download=inline_creative("a.mp4","video/mp4",b"0000ftyp0000",alt="Demo")
    assert "<video " in tag and download==""
    tag,download=inline_creative("a.png","image/png",b"\x89PNG\r\n\x1a\n",alt="Demo")
    assert "<img " in tag and download==""


def test_actual_streamlit_mov_upload_and_private_shared_download(tmp_path):
    pwapi=pytest.importorskip("playwright.sync_api")
    candidate=os.getenv("CHROME_EXECUTABLE","/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    with pwapi.sync_playwright() as pw:
        chrome=candidate if Path(candidate).is_file() else pw.chromium.executable_path
        if not Path(chrome).is_file():pytest.skip("Chromium de prueba no instalado.")
        app=tmp_path/"app.py"
        app.write_text(r'''
import streamlit as st
from datetime import date
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from am_hub_editorial import Access,Editorial,META
from am_hub_editorial_workspace_requests import piece_editor,preview
@st.cache_resource
def fixture():
    db=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    META.create_all(db)
    return (Editorial(db,Access("Equipo QA","staff",("A",)),"A"),
            Editorial(db,Access("Cliente QA","cliente",("A",)),"A"),
            Editorial(db,Access("Otro QA","cliente",("B",)),"B"))
staff, client, other=fixture()
role=st.radio("Rol fixture",["Equipo","Cliente","Otro"])
repo={"Equipo":staff,"Cliente":client,"Otro":other}[role]
if role=="Equipo":
    piece_editor(repo,day=date(2027,1,8),plans=[])
for p in repo.pieces():
    st.write("Pieza guardada: "+p["title"])
    if role=="Equipo" and p["state"]=="Borrador":
        if st.button("Compartir fixture"):
            repo.transition([(p["id"],p["revision"])],"Enviado")
            st.rerun()
    preview(repo,p,"asset_"+p["id"],show_documents=False)
''')
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        url=f"http://127.0.0.1:{port}/"
        env={k:os.environ[k] for k in ("PATH","TMPDIR") if k in os.environ}
        env.update(HOME=str(tmp_path),PYTHONPATH=str(Path(__file__).resolve().parents[1]),
                   STREAMLIT_BROWSER_GATHER_USAGE_STATS="false")
        with (tmp_path/"server.log").open("w") as log,subprocess.Popen(
            [sys.executable,"-m","streamlit","run",str(app),"--server.address=127.0.0.1",
             f"--server.port={port}","--server.headless=true"],cwd=tmp_path,env=env,
             stdout=log,stderr=log) as server:
            try:
                until=monotonic()+20
                while monotonic()<until:
                    if server.poll() is not None:pytest.fail("Servidor fixture falló")
                    try:
                        with urlopen(url+"_stcore/health",timeout=1):break
                    except OSError:sleep(.1)
                else:pytest.fail("Servidor fixture no respondió")
                with pw.chromium.launch(executable_path=chrome,headless=True) as browser:
                    ctx=browser.new_context(accept_downloads=True)
                    ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url) else route.abort())
                    page=ctx.new_page();requests=[]
                    page.on("request",lambda request:requests.append(request.url))
                    page.goto(url)
                    pwapi.expect(page.get_by_text("Creatividad privada · JPG, PNG, MP4, MOV · máx. 25 MB")).to_be_visible(timeout=15000)
                    page.get_by_label("Título",exact=True).fill("Vídeo sintético fixture")
                    page.locator('input[type=file]').set_input_files(
                        dict(name="fixture.mov",mimeType=QUICKTIME_MIME,buffer=BLUE))
                    page.get_by_text("fixture.mov",exact=True).wait_for(timeout=15000)
                    page.get_by_role("button",name="Crear borrador").click()
                    pwapi.expect(page.get_by_text("Pieza guardada: Vídeo sintético fixture")).to_be_visible(timeout=15000)
                    page.get_by_text("Cliente",exact=True).click()
                    pwapi.expect(page.get_by_text("Pieza guardada: Vídeo sintético fixture")).to_have_count(0,timeout=10000)
                    page.get_by_text("Equipo",exact=True).click()
                    page.get_by_role("button",name="Compartir fixture").click()
                    page.get_by_text("Otro",exact=True).click()
                    pwapi.expect(page.get_by_text("Pieza guardada: Vídeo sintético fixture")).to_have_count(0,timeout=10000)
                    page.get_by_text("Cliente",exact=True).click()
                    pwapi.expect(page.get_by_text("Pieza guardada: Vídeo sintético fixture")).to_be_visible(timeout=10000)
                    requests.clear()
                    page.get_by_role("button",name="Ver imagen o video").click()
                    frame=page.frame_locator('iframe[srcdoc*="Descargar MOV original"]')
                    link=frame.get_by_role("link",name="Descargar MOV original")
                    pwapi.expect(link).to_be_visible(timeout=10000)
                    player=frame.locator("video")
                    pwapi.expect(player).to_be_visible()
                    playback=player.evaluate("""async v => {
                        if (!v.readyState && !v.error) {
                          await Promise.race([new Promise(resolve => {
                            v.addEventListener('loadedmetadata', resolve, {once:true})
                            v.addEventListener('error', resolve, {once:true})
                          }), new Promise(resolve => setTimeout(resolve, 3000))])
                        }
                        return {metadata:v.readyState>0, width:v.videoWidth,
                                height:v.videoHeight, duration:Number.isFinite(v.duration)?v.duration:null,
                                error:v.error?.code ?? null}
                    }""")
                    if playback["metadata"]:
                        assert playback["width"]==48 and playback["height"]==32 and playback["duration"]>0
                    print("Synthetic QuickTime browser metadata:",playback)
                    with page.expect_download(timeout=10000) as pending:link.click()
                    download=pending.value
                    assert download.suggested_filename=="fixture.mov"
                    assert Path(download.path()).read_bytes()==BLUE
                    media_requests=[urlsplit(request).path for request in requests
                                    if urlsplit(request).path.startswith("/media/")]
                    assert not media_requests, media_requests
                    ctx.close()
            finally:
                server.terminate()
                try:server.wait(timeout=10)
                except subprocess.TimeoutExpired:server.kill()
