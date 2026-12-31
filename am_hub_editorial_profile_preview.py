"""Read-only, account- and version-scoped social profile simulation."""
from base64 import b64encode
from datetime import datetime
from html import escape
from io import BytesIO

from PIL import Image, ImageOps
from sqlalchemy import select

from am_hub_editorial import ASSETS, VIDEO_MEDIA_TYPES, _scope

_VISIBLE = {"Enviado", "Cambios solicitados", "Aprobado", "Aprobada con cambios", "Programado", "Publicado"}
_APPROVED = {"Aprobado", "Aprobada con cambios", "Programado", "Publicado"}
_INSTAGRAM = {"Feed", "Placa", "Carrusel", "Reel", "Video"}
_LINKEDIN = {"Feed", "Placa", "Carrusel", "Video", "Reel"}
_LABELS = {"Enviado": "Por autorizar", "Cambios solicitados": "Cambios solicitados",
           "Aprobado": "Autorizado", "Aprobada con cambios": "Autorizado con cambios",
           "Programado": "Programación interna", "Publicado": "Publicado registrado"}
PER_PAGE = 9


def eligible(piece):
    return bool(piece.get("shared") and piece.get("revision") and piece.get("number")
                and piece["state"] in _VISIBLE
                and (piece["state"] not in _APPROVED or piece.get("approved"))
                and (piece["state"] != "Enviado" or piece.get("review_open")))


def profile_groups(repo):
    """Never call a staff repo or include closed/stale shared revisions."""
    if repo.access.role != "cliente":
        return {"Instagram": [], "Historias": [], "LinkedIn": []}
    groups = {"Instagram": [], "Historias": [], "LinkedIn": []}
    for p in repo.pieces():
        if not eligible(p):
            continue
        if p["channel"] == "Instagram":
            target = "Historias" if p["format"] == "Story" else "Instagram" if p["format"] in _INSTAGRAM else None
        elif p["channel"] == "LinkedIn":
            target = "LinkedIn" if p["format"] in _LINKEDIN else None
        else:
            target = None
        if target:
            groups[target].append(p)
    # Use real publication time when recorded, otherwise the proposed calendar date.
    for rows in groups.values():
        rows.sort(key=lambda p: (p.get("published_at") or p["scheduled"], p["id"]), reverse=True)
    return groups


def profile_token(piece):
    return piece["id"], piece["number"], piece["revision"]


def _active_version(repo, conn, token):
    if repo.access.role != "cliente":
        return None
    ident, number, expected = token
    revision, doc = repo._read(conn, "piece", ident)
    if not expected or revision != expected or not doc or not doc.get("versions"):
        return None
    v = doc["versions"][-1]
    if v["number"] != number or not eligible(dict(v, revision=revision, review_open=v["state"] == "Enviado")):
        return None
    return v


def exact_media(repo, piece):
    """Read only the current visible approved/shared version's declared creative.
    An intentionally retained asset pointer is already part of this exact version;
    never search historical versions or external URLs for alternatives.
    """
    if repo.access.role != "cliente":
        return None, None
    with repo.engine.connect() as conn:
        v = _active_version(repo, conn, profile_token(piece))
        if v is None:
            return None, None
        if v.get("asset"):
            asset = conn.execute(select(ASSETS.c.name, ASSETS.c.mime, ASSETS.c.payload).where(
                _scope(ASSETS, repo.client, piece=piece["id"], version=v["asset"]))).first()
            if asset:
                return asset, None
        # A shared PDF is explicitly a review document, not a publishing asset.
        if v["format"] == "Carrusel":
            item = next((r for r in v.get("review_documents", ()) if r.get("shared")), None)
            if item:
                asset = conn.execute(select(ASSETS.c.name, ASSETS.c.mime, ASSETS.c.payload).where(
                    _scope(ASSETS, repo.client, piece=item["id"], version=1),
                    ASSETS.c.mime == "application/pdf")).first()
                if asset:
                    return asset, item["pages"]
    return None, None


def thumbnail(data):
    """Bounded JPEG thumbnail for inline rendering, no public files."""
    try:
        with Image.open(BytesIO(data)) as im:
            if im.width * im.height > 30_000_000:
                return None
            im = ImageOps.exif_transpose(im)
            im.thumbnail((480, 480))
            if im.mode in ("RGBA", "LA") or "transparency" in im.info:
                rgba = im.convert("RGBA")
                canvas = Image.new("RGB", rgba.size, "white")
                canvas.paste(rgba, mask=rgba.getchannel("A"))
                im = canvas
            else:
                im = im.convert("RGB")
            buf = BytesIO()
            im.save(buf, format="JPEG", quality=83, optimize=True)
            return buf.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def preview_cover(repo, piece):
    asset, pages = exact_media(repo, piece)
    if asset is None:
        return None, "Sin creatividad disponible", 0
    if asset.mime in VIDEO_MEDIA_TYPES:
        return None, "Video disponible en el detalle", 0
    if pages:
        from am_hub_editorial_review_documents import render_review_page
        first = render_review_page(asset.payload, 1)
        return (thumbnail(first) if first else None), f"PDF de revisión · {pages} pág. (no arte de publicación)", pages
    data = thumbnail(asset.payload)
    label = "Portada del carrusel" if piece["format"] == "Carrusel" else "Creatividad de esta versión"
    return data, label if data else "Vista previa no disponible; abrí el detalle", 0


def card_html(piece, cover, caption, *, network):
    title = escape(piece["title"], quote=True)
    date = datetime.fromisoformat(piece.get("published_at") or piece["scheduled"]).strftime("%d/%m/%Y · %H:%M")
    label = _LABELS[piece["state"]]
    status = ("sent" if piece["state"] == "Enviado" else
              "pending" if piece["state"] == "Cambios solicitados" else
              "published" if piece["state"] == "Publicado" else "approved")
    cls = "am-profile-linkedin" if network == "LinkedIn" else "am-profile-story" if network == "Historias" else "am-profile-ig"
    media = (f'<img alt="{title}" src="data:image/jpeg;base64,{b64encode(cover).decode("ascii")}">'
             if cover else '<span class="am-profile-fallback">Sin imagen de portada</span>')
    from am_hub_editorial_piece_detail import escaped_copy
    raw_copy = piece.get("copy", "")
    copy = escaped_copy(raw_copy[:300] + "…" if len(raw_copy) > 350 else raw_copy)
    copy_html = f'<p class="am-profile-copy">{copy}</p>' if network == "LinkedIn" and copy else ""
    return (f'<article class="am-profile-card {cls}"><div class="am-profile-top"><strong>{title}</strong>'
            f'<span>{escape(date)} · v{int(piece["number"])}</span>'
            f'<span class="am-profile-state {status}">{escape(label)}</span></div>'
            f'{copy_html}<div class="am-profile-media">{media}</div>'
            f'<p class="am-profile-caption">{escape(caption)}</p></article>')


STYLE = """<style>
.st-key-am_profile_preview .am-profile-card {border:1px solid #dbe3ea;border-radius:.65rem;background:white;color:#202936;overflow:hidden;line-height:1.38}
.st-key-am_profile_preview .am-profile-top {display:grid;gap:.27rem;padding:.5rem .5rem .4rem;overflow-wrap:anywhere;font-size:.79rem}
.st-key-am_profile_preview .am-profile-top strong {font-size:.9rem}
.st-key-am_profile_preview .am-profile-state {width:fit-content;border-radius:.4rem;padding:.08rem .35rem;font-weight:650;font-size:.72rem;background:#e7eef5;color:#344663}
.st-key-am_profile_preview .am-profile-state.sent {color:#174778;background:#dbeafe}
.st-key-am_profile_preview .am-profile-state.pending {color:#835800;background:#fff0c2}
.st-key-am_profile_preview .am-profile-state.approved {color:#1b6537;background:#e4f4e8}
.st-key-am_profile_preview .am-profile-state.published {color:#134c81;background:#dbeeff}
.st-key-am_profile_preview .am-profile-media {background:#f3f5f7;aspect-ratio:3/4;display:grid;place-items:center;overflow:hidden}
.st-key-am_profile_preview .am-profile-media img {display:block;width:100%;height:100%;object-fit:cover;object-position:center}
.st-key-am_profile_preview .am-profile-story .am-profile-media {aspect-ratio:9/16}
.st-key-am_profile_preview .am-profile-story .am-profile-media img,.st-key-am_profile_preview .am-profile-linkedin .am-profile-media img {object-fit:contain}
.st-key-am_profile_preview .am-profile-linkedin {max-width:650px}
.st-key-am_profile_preview .am-profile-linkedin .am-profile-media {aspect-ratio:4/3}
.st-key-am_profile_preview .am-profile-copy {white-space:pre-wrap;overflow-wrap:anywhere;font-size:.9rem;padding:.4rem .75rem;margin:0}
.st-key-am_profile_preview .am-profile-fallback {padding:.4rem;color:#627186;text-align:center;font-size:.72rem}
.st-key-am_profile_preview .am-profile-caption {font-size:.7rem;color:#465970;padding:.35rem .5rem;margin:0;overflow-wrap:anywhere}
.st-key-am_profile_preview .st-key-am_profile_grid [data-testid=stHorizontalBlock] {gap:.28rem;flex-wrap:nowrap!important;align-items:flex-start}
.st-key-am_profile_preview .st-key-am_profile_grid [data-testid=stColumn] {min-width:0!important;flex:1 1 0!important;width:33%!important}
.st-key-am_profile_preview .st-key-am_profile_grid button {padding:.22rem .3rem!important;min-height:2rem!important;font-size:.75rem!important;white-space:normal}
@media(max-width:600px) {
.st-key-am_profile_preview .am-profile-top {font-size:.7rem;padding:.36rem}
.st-key-am_profile_preview .am-profile-top strong {font-size:.77rem}
.st-key-am_profile_preview .am-profile-caption {font-size:.64rem;padding:.25rem}
}
</style>"""


def render_profile(st, repo, scope, on_open):
    """Only public-to-this-client editorial cards. No social API or writes."""
    if repo.access.role != "cliente":
        return
    groups = profile_groups(repo)
    with st.container(key="am_profile_preview"):
        st.markdown(STYLE, unsafe_allow_html=True)
        st.markdown("## Vista previa del perfil")
        st.caption("Simulación de las piezas compartidas en AM Hub, no una captura de las redes. "
                   "La cuadrícula muestra primero las más recientes según la fecha registrada o prevista.")
        network = st.radio("Red o formato", tuple(groups), horizontal=True, key=scope+"_profile_network")
        approved_only = st.checkbox("Solo autorizadas, programadas y publicadas", key=scope+"_profile_approved")
        rows = [p for p in groups[network] if not approved_only or p["state"] in _APPROVED]
        if not rows:
            st.info("No hay piezas visibles en este formato.")
            return
        count = (len(rows)+PER_PAGE-1)//PER_PAGE
        page = st.selectbox("Página", range(1, count+1), key=scope+"_profile_page_"+network) if count > 1 else 1
        visible = rows[(page-1)*PER_PAGE:page*PER_PAGE]
        if network == "Instagram":
            st.caption("Vista de cuadrícula 3 × n: la portada puede verse recortada; abrí la pieza para verla completa.")
        elif network == "Historias":
            st.caption("Historias separadas del feed; esta vista no indica cuáles están activas en Instagram.")
        else:
            st.caption("Vista de feed de LinkedIn: copy y arte. No simula métricas, reacciones ni publicación real.")
        def card(p):
            cover, note, _ = preview_cover(repo, p)
            st.markdown(card_html(p, cover, note, network=network), unsafe_allow_html=True)
            token = profile_token(p)
            st.button("Ver detalle", key=scope+"_profile_open_"+p["id"], help=p["title"],
                      use_container_width=True, on_click=on_open, args=(token,))
        if network == "LinkedIn":
            for p in visible:
                card(p)
        else:
            with st.container(key="am_profile_grid"):
                for first in range(0, len(visible), 3):
                    columns = st.columns(3)
                    for col, p in zip(columns, visible[first:first+3]):
                        with col:
                            card(p)
