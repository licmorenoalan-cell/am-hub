"""A client-originated editorial request is a tracking card, not a planned piece."""
from datetime import date
from uuid import uuid4

from sqlalchemy import insert

from am_hub_editorial import ASSETS, now, valid_url
from am_hub_editorial_tracking_resources import checked_input


def request_content(repo, title, detail="", ideal=None, url="", media=None):
    if repo.access.role != "cliente":
        raise PermissionError("Este formulario es para el cliente.")
    title, detail = title.strip(), detail.strip()
    if not title or len(title) > 160 or len(detail) > 2000:
        raise ValueError("Ingresá un tema de hasta 160 caracteres y un detalle de hasta 2.000.")
    ideal = date.fromisoformat(ideal).isoformat() if ideal else ""
    url = valid_url(url)
    if media and url:
        raise ValueError("Agregá un enlace o un archivo, no ambos.")
    attachment = checked_input(*media) if media else None
    ident = "trk-" + uuid4().hex
    snapshot = dict(title=title, state="Pendiente", progress=None, step="", responsible="", owner="Ninguna",
                    due="", request_text="", updated=now().isoformat(),
                    content_request=dict(detail=detail, ideal=ideal))
    resources = []
    with repo.engine.begin() as conn:
        if url or attachment:
            rid = "rsc-" + uuid4().hex
            resources.append(dict(id=rid, label="Archivo del pedido" if attachment else "Enlace del pedido",
                                  url=url, client_visible=True))
            if attachment:
                name, mime, payload = attachment
                conn.execute(insert(ASSETS).values(client=repo.client, piece=rid, version=1,
                                                  name=name, mime=mime, payload=payload))
        repo._save(conn, "tracking", ident, 0, dict(draft=snapshot, shared=snapshot,
                   draft_resources=resources, shared_resources=resources))
    return ident
