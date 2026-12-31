"""Presentation-only helpers for an existing authorized editorial piece.

Use the same tenant repository and versioned approval state machine. Never
fetch a Canva URL, upload, publish, or make material public from this view.
"""
import base64
from datetime import datetime
from html import escape
from urllib.parse import urlparse

from am_hub_editorial import MEDIA_TYPES, VIDEO_MEDIA_TYPES, valid_url

STATUS_COLORS = {
    "Borrador": ("#fff1c5", "#76500a"),
    "Enviado": ("#dbeafe", "#174778"),
    "Cambios solicitados": ("#ffe8e4", "#8a2c22"),
    "En revisión interna": ("#eee7f9", "#523773"),
    "Cambios internos solicitados": ("#ffe8e4", "#8a2c22"),
    "Lista para compartir": ("#e0f1e8", "#20583d"),
    "Aprobado": ("#e0f1e8", "#20583d"),
    "Aprobada con cambios": ("#e0f1e8", "#20583d"),
    "Programado": ("#e5effc", "#24517d"),
    "Publicado": ("#e0f1e8", "#20583d"),
    "Cancelado": ("#ffe8e4", "#8a2c22"),
    "Revisión cerrada": ("#eef1f5", "#3c5268"),
}
CLIENT_STATUS = {"Enviado": "Listo para autorizar", "Aprobado": "Autorizado",
                 "Aprobada con cambios": "Autorizado con cambios",
                 "Programado": "Programación interna", "Publicado": "Publicado registrado"}


def card_header(piece, *, staff):
    state = piece["state"]
    active = piece.get("internal_review", {}).get("status") if staff and state == "Borrador" else None
    status = active or state
    fg_bg = STATUS_COLORS.get(status, ("#eef1f5", "#3c5268"))
    label = status if staff else CLIENT_STATUS.get(status, status)
    if staff and state == "Programado":
        label = "Programado (interno)"
    stamp = datetime.fromisoformat(piece["scheduled"]).strftime("%d/%m/%Y · %H:%M")
    fmt = {"Story": "Historia", "Feed": "Post"}.get(piece["format"], piece["format"])
    return (
        '<section class="am-detail-heading" style="border-bottom:1px solid #dee7ef;padding:0 0 .75rem;margin-bottom:.3rem">'
        '<div style="display:flex;gap:.4rem;align-items:center;flex-wrap:wrap;font-size:.82rem">'
        '<span style="color:#344e67;font-weight:650">Pieza de contenido</span>'
        f'<span class="am-piece-state" style="background:{fg_bg[0]};color:{fg_bg[1]};font-weight:700;'
        f'padding:.25rem .62rem;border-radius:.5rem">{escape(label)}</span></div>'
        '<h3 class="am-piece-title" style="font-size:1.35rem;line-height:1.3;margin:.5rem 0 .35rem;'
        f'overflow-wrap:anywhere">{escape(piece["title"])}</h3>'
        '<div class="am-piece-meta" style="color:#43576b;font-size:.87rem;display:flex;gap:.45rem;flex-wrap:wrap">'
        f'<span>{escape(piece["channel"])} · {escape(fmt)}</span><span aria-hidden="true">•</span>'
        f'<span>{stamp} ART</span><span aria-hidden="true">•</span><span>v{int(piece["number"])}</span>'
        '</div></section>'
    )


def escaped_copy(text):
    """Render literal text and explicit breaks, without markdown or HTML injection."""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return escape(normalized, quote=True).replace("\n", "<br>")


def copy_box(text, fmt=None):
    body = ("No corresponde" if fmt == "Story" else
            escaped_copy(text) if text else "Todavía no hay copy cargado.")
    return ('<section class="am-piece-copy" style="background:#f5f8fb;border:1px solid #dce5ed;border-radius:.65rem;'
            'padding:.9rem 1rem;color:#23394c;font-size:1rem;line-height:1.55">'
            '<div style="font-size:.78rem;font-weight:750;color:#506b83;margin-bottom:.4rem">COPY DE LA PUBLICACIÓN</div>'
            f'<div style="white-space:pre-wrap;overflow-wrap:anywhere">{body}</div></section>')


def exact_visible_version(repo, piece):
    """Refuse cross-tenant, stale or unshared data in the new detail panel."""
    if repo.access.role not in ("cliente", "staff"):
        return None
    with repo.engine.connect() as conn:
        revision, doc = repo._read(conn, "piece", piece["id"])
        if not doc or not piece.get("revision") or revision != piece["revision"] or not doc.get("versions"):
            return None
        current = doc["versions"][-1]
        if current["number"] != piece["number"]:
            return None
        if repo.access.role == "cliente" and not current.get("shared"):
            return None
        return current


def exact_link(repo, piece):
    return _link_for_verified_version(exact_visible_version(repo, piece), piece)


def _link_for_verified_version(current, piece):
    if not current:
        return None
    url = current.get("url", "")
    if not url or url != piece.get("url"):
        return None
    try:
        if not valid_url(url):
            return None
        host = (urlparse(url).hostname or "").lower()
    except (TypeError, ValueError):
        return None
    canva = host in ("canva.com", "www.canva.com", "canva.link")
    return url, canva


def image_markup(asset, title):
    if asset.mime not in ("image/jpeg", "image/png"):
        return None
    encoded = base64.b64encode(asset.payload).decode("ascii")
    return ('<div class="am-piece-art" style="background:#f1f4f7;border:1px solid #dce5ed;'
            'padding:.35rem;border-radius:.65rem;text-align:center">'
            f'<img alt="{escape(title, quote=True)}" src="data:{asset.mime};base64,{encoded}" '
            'style="width:100%;max-width:520px;max-height:680px;object-fit:contain;display:block;margin:auto">'
            '</div>')


def render_content(st, components, repo, piece, key):
    """Use active shared version only; all available review pages stay private in session."""
    current = exact_visible_version(repo, piece)
    if not current:
        st.info("Esta versión ya cambió o no está disponible. Volvé a la agenda para abrir la vigente.")
        return False
    link = _link_for_verified_version(current, piece)
    st.markdown("#### Contenido de esta versión")
    left, right = st.columns([1, 1], gap="medium")
    with left:
        st.caption("Vista previa de la creatividad · v"+str(current["number"]))
        asset = repo.asset(piece["id"], current["number"]) if current.get("asset") else None
        documents = []
        if current["format"] == "Carrusel":
            from am_hub_editorial_review_documents import review_pdf, render_review_page
            # Only exact-version visible PDF IDs are considered; repo checks sharing again.
            for item in piece.get("review_documents", ()):
                if item.get("pages", 0) > 0 and (repo.access.role != "cliente" or item.get("shared")):
                    documents.append(item)
        if asset and asset.mime in MEDIA_TYPES:
            if asset.mime in VIDEO_MEDIA_TYPES:
                from am_hub_editorial_media_preview import inline_creative
                from am_hub_editorial import MOV_GUIDANCE, QUICKTIME_MIME
                tag, download = inline_creative(asset.name, asset.mime, asset.payload, alt="Creatividad")
                components.html('<style>body{margin:0}video{max-width:100%;height:260px;object-fit:contain}</style>'
                                + tag + download, height=310)
                if asset.mime == QUICKTIME_MIME:
                    st.caption(MOV_GUIDANCE)
            elif not documents:
                st.markdown(image_markup(asset, current["title"]), unsafe_allow_html=True)
        elif not documents:
            st.info("Vista previa aún no adjuntada" + (". Diseño disponible en Canva." if link and link[1] else "."))
        if current["format"] == "Carrusel":
            if documents:
                st.markdown("**Páginas disponibles del carrusel**")
                st.caption("PDF de revisión · no reemplaza el arte de publicación. "
                           "El cliente solo ve documentos compartidos para su revisión.")
                rid = st.selectbox("Documento de revisión", [d["id"] for d in documents],
                                   format_func=lambda i: next(d["name"] for d in documents if d["id"] == i),
                                   key=key+"_detail_doc") if len(documents)>1 else documents[0]["id"]
                item=next(d for d in documents if d["id"]==rid)
                source=review_pdf(repo,piece["id"],current["number"],rid)
                if source:
                    count = item["pages"]
                    page_key = key+"_detail_page_"+rid
                    if count > 1:
                        if st.session_state.get(page_key) not in range(1, count+1):
                            st.session_state[page_key] = 1
                        def shift_page(delta):
                            current_page = st.session_state.get(page_key, 1)
                            st.session_state[page_key] = max(1, min(count, current_page+delta))
                        previous, indicator, following = st.columns([1, 2, 1])
                        with previous:
                            st.button("← Anterior", key=page_key+"_previous",
                                      disabled=st.session_state[page_key]==1,
                                      on_click=shift_page, args=(-1,), use_container_width=True)
                        with indicator:
                            page = st.selectbox("Página del carrusel", range(1,count+1), key=page_key,
                                                format_func=lambda index: f"{index} de {count}")
                        with following:
                            st.button("Siguiente →", key=page_key+"_next",
                                      disabled=st.session_state[page_key]==count,
                                      on_click=shift_page, args=(1,), use_container_width=True)
                    else:
                        page = 1
                    st.caption(f"Placa {page} de {count}")
                    image=render_review_page(source.payload,page)
                    if image:
                        b64=base64.b64encode(image).decode("ascii")
                        st.markdown(f'<img alt="Página {page} de {item["pages"]}" style="max-width:100%;max-height:680px;width:100%;'
                                    f'object-fit:contain" src="data:image/png;base64,{b64}">',unsafe_allow_html=True)
                    else:
                        st.caption("No se pudo generar la vista de esta página; abrí el PDF de revisión en su apartado.")
                if asset and asset.mime in ("image/jpeg","image/png"):
                    with st.expander("Portada adjunta para publicación"):
                        st.markdown(image_markup(asset, current["title"]), unsafe_allow_html=True)
                else:
                    st.caption("Falta adjuntar el archivo de publicación; la vista del PDF es solo para revisión.")
                if not source:
                    st.caption("Las páginas no están disponibles para esta cuenta.")
            else:
                st.caption("No hay un documento con todas las páginas disponible para esta versión. "
                           "Si hay una imagen adjunta, solo es la portada.")
    with right:
        st.markdown(copy_box(current.get("copy"), current.get("format")),unsafe_allow_html=True)
        if link:
            url,canva=link
            label="Abrir copia editable en Canva" if canva else "Abrir enlace compartido"
            st.link_button(label,url,use_container_width=True)
            st.caption("Solo conserva los permisos del enlace compartido; no cambia el acceso ni abre el original."
                       if canva else "El enlace conserva sus permisos originales.")
        else:
            st.caption("No hay un enlace autorizado para esta versión.")
    return True
