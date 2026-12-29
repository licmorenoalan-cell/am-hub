"""Version-scoped review PDFs; never a source for publication."""
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess
from uuid import uuid4

from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject
from sqlalchemy import insert, select

from am_hub_editorial import ASSETS, Conflict, _scope
from am_hub_editorial_internal_review import CHANGES, can_edit_piece, can_handoff, policy_for
from am_hub_editorial_tracking_resources import MAX_INSUMO

MAX_PAGES = 30
MAX_DOCUMENTS = 3
PDF = "application/pdf"
_ACTIVE = {"/A", "/AA", "/OpenAction", "/JavaScript", "/JS", "/Launch", "/EmbeddedFiles",
           "/EF", "/AcroForm", "/XFA", "/RichMedia", "/AF"}


def checked_review_pdf(name, mime, data):
    if (not isinstance(name, str) or not re.fullmatch(r"[^/\\\x00-\x1f\x7f]{1,150}\.pdf", name, re.I)
            or mime != PDF or not isinstance(data, bytes) or not 0 < len(data) <= MAX_INSUMO
            or not re.match(rb"%PDF-[12]\.[0-9](?:\r\n|\r|\n)", data) or not data.rstrip().endswith(b"%%EOF")):
        raise ValueError("Subí un PDF válido de hasta 12 MB.")
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ValueError
        pending, seen, limit = [reader.root_object], set(), 20_000
        while pending:
            obj = pending.pop()
            limit -= 1
            if limit < 0:
                raise ValueError
            if isinstance(obj, IndirectObject):
                key = obj.idnum, obj.generation
                if key in seen:
                    continue
                seen.add(key)
                obj = obj.get_object()
            if isinstance(obj, DictionaryObject):
                if _ACTIVE.intersection(obj.keys()):
                    raise ValueError
                pending.extend(obj.values())
            elif isinstance(obj, ArrayObject):
                pending.extend(obj)
        pages = len(reader.pages)
        if not 1 <= pages <= MAX_PAGES:
            raise ValueError
    except Exception:
        raise ValueError("El PDF debe tener entre 1 y 30 páginas, sin contraseña, formularios ni acciones interactivas.") from None
    return name, data, pages


def add_review_pdf(repo, ident, expected, upload):
    if not can_edit_piece(repo):
        raise PermissionError("No tenés permiso para adjuntar documentos a esta pieza.")
    name, data, pages = checked_review_pdf(*upload)
    with repo.engine.begin() as conn:
        rev, doc = repo._read(conn, "piece", ident)
        if not doc or not expected or rev != expected:
            raise Conflict("La pieza cambió. Volvé a abrirla.")
        ver = doc["versions"][-1]
        if ver["state"] in ("Publicado", "Cancelado"):
            raise ValueError("La revisión de esta pieza ya cerró.")
        if (policy_for(repo) and (ver.get("channel"), ver.get("format")) == ("Web", "Novedad")
                and (ver["state"] != "Borrador" or ver.get("shared")
                     or ver.get("internal_review", {}).get("status") not in (None, CHANGES))):
            raise ValueError("No se puede agregar un PDF a una versión en revisión interna o ya revisada.")
        attachments = ver.setdefault("review_documents", [])
        if len(attachments) >= MAX_DOCUMENTS:
            raise ValueError("Podés adjuntar hasta tres PDF por versión.")
        rid = uuid4().hex
        conn.execute(insert(ASSETS).values(client=repo.client, piece=rid, version=1, name=name, mime=PDF, payload=data))
        attachments.append(dict(id=rid, name=name, pages=pages, shared=False))
        doc["history"].append(repo._event(ver["number"], "PDF de revisión adjuntado", name))
        repo._save(conn, "piece", ident, rev, doc)
    return rid


def share_review_pdf(repo, ident, expected, rid):
    if not can_handoff(repo):
        raise PermissionError("No tenés permiso para compartir documentos de esta pieza.")
    with repo.engine.begin() as conn:
        rev, doc = repo._read(conn, "piece", ident)
        if not doc or not expected or rev != expected:
            raise Conflict("La pieza cambió. Volvé a abrirla.")
        ver = doc["versions"][-1]
        if not ver.get("shared") or ver["state"] not in ("Enviado", "Cambios solicitados"):
            raise ValueError("Solo se puede compartir un PDF de una versión actualmente en revisión.")
        item = next((r for r in ver.get("review_documents", ()) if r["id"] == rid), None)
        if item is None:
            raise ValueError("El PDF no pertenece a esta versión.")
        if item.get("shared"):
            return
        item["shared"] = True
        doc["history"].append(repo._event(ver["number"], "PDF de revisión compartido", item["name"]))
        repo._save(conn, "piece", ident, rev, doc)


def review_pdf(repo, ident, version, rid):
    if repo.access.role == "staff" and not can_edit_piece(repo):
        return None
    with repo.engine.connect() as conn:
        _, doc = repo._read(conn, "piece", ident)
        ver = next((v for v in (doc or {}).get("versions", ()) if v["number"] == version), {})
        item = next((r for r in ver.get("review_documents", ()) if r["id"] == rid), None)
        if not item or (repo.access.role == "cliente" and not (ver.get("shared") and item.get("shared"))):
            return None
        return conn.execute(select(ASSETS.c.name, ASSETS.c.mime, ASSETS.c.payload).where(
            _scope(ASSETS, repo.client, piece=rid, version=1), ASSETS.c.mime == PDF)).first()


def render_review_page(data, page):
    """Rasterize one bounded page; the browser gets PNG bytes, not a PDF frame."""
    binary = shutil.which("pdftoppm")
    if not binary or type(page) is not int or not 1 <= page <= MAX_PAGES or len(data) > MAX_INSUMO:
        return None
    try:
        result = subprocess.run(
            [str(Path(binary)), "-f", str(page), "-l", str(page), "-singlefile", "-scale-to", "1200", "-png", "-"],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    png = result.stdout
    return png if png.startswith(b"\x89PNG\r\n\x1a\n") and len(png) <= 6 * 1024 * 1024 else None
