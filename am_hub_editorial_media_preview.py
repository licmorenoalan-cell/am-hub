"""Private inline media markup. No public media/download endpoint or fetch."""
import base64
from html import escape

from am_hub_editorial import VIDEO_MEDIA_TYPES, MEDIA_TYPES, QUICKTIME_MIME


def inline_creative(name, mime, payload, *, alt):
    if mime not in MEDIA_TYPES:
        raise ValueError("Tipo de creatividad no admitido.")
    url = "data:" + mime + ";base64," + base64.b64encode(payload).decode("ascii")
    if mime in VIDEO_MEDIA_TYPES:
        tag = f'<video controls playsinline preload="metadata" src="{url}"></video>'
    else:
        tag = f'<img alt="{escape(alt, quote=True)}" src="{url}">'
    # Browser support for QuickTime codecs varies. This is the same exact
    # approved/current version, downloaded inside the authorized iframe
    # session, never a public URL or media-service upload.
    download = (f'<a download="{escape(name, quote=True)}" href="{url}" '
                'style="display:block;text-align:center;margin:.4rem">Descargar MOV original</a>'
                if mime == QUICKTIME_MIME else "")
    return tag, download
