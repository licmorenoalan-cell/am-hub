"""Report examples: references only, scoped to the same authorized calendar."""

from datetime import date, datetime
from io import BytesIO
import warnings

from am_hub_editorial import CHANNELS, FORMATS, month_bounds, valid_url

LIMIT = 6
COLUMNS = ("Red", "Formato", "Previstas", "Publicadas", "Pendientes")
FIELDS = ("canal", "formato", "planificado", "publicado", "pendiente")


def calendar_rows(data, client=False):
    auto = data["auto"]
    rows = auto.get("calendar_shared", auto["calendar"]) if client else auto["calendar"]
    return [tuple(row[field] for field in FIELDS) for row in rows]


def _in_month(stamp, period):
    return bool(stamp and stamp[:7] == period)


def calendar_samples(pieces, period):
    samples = []
    for p in pieces:
        if not (p.get("approved") and p.get("shared")):
            continue
        state = p["state"]
        if state == "Publicado" and _in_month(p.get("published_at"), period):
            priority, label = 0, "Publicada"
        elif state in ("Aprobado", "Aprobada con cambios", "Programado") and _in_month(p["scheduled"], period):
            priority, label = 1, ("Aprobada con cambios, sin publicar" if state == "Aprobada con cambios" else "Aprobada, sin publicar")
        else:
            continue
        samples.append((priority, p.get("published_at") or p["scheduled"], {
            "id": p["id"], "version": p["number"], "title": p["title"], "red": p["channel"],
            "format": p["format"], "state": label, "planned": p["scheduled"],
            "real": p.get("published_at") or "", "url": valid_url(p.get("url") or ""),
            "asset": bool(p.get("asset")),
        }))
    return [item for _, _, item in sorted(samples, key=lambda s: (s[0], s[1], s[2]["id"]))[:LIMIT]]


def manual_sample(period, title, red, fmt, day, url):
    month_bounds(period)
    if not title.strip() or len(title.strip()) > 160 or red not in CHANNELS or fmt not in FORMATS:
        raise ValueError("Completá el nombre, la red y el formato de la muestra.")
    if not isinstance(day, date) or day.strftime("%Y-%m") != period:
        raise ValueError("La fecha de referencia debe corresponder al mes del informe.")
    url = valid_url(url)
    if not url:
        raise ValueError("Ingresá un enlace HTTPS que ya sea público.")
    return dict(type="Muestra pública", label=title.strip(), red=red, format=fmt, day=day.isoformat(), url=url)


def load_samples(repo, period, data, thumbnails=False):
    refs = data["auto"].get("samples", [])
    result = []
    if refs:
        live = {p["id"]: p for p in repo.pieces()}
        for ref in refs[:LIMIT]:
            p = live.get(ref["id"])
            if (not p or p["number"] != ref["version"] or not p.get("shared") or not p.get("approved")
                    or (p["title"], p["channel"], p["format"], p["scheduled"], p.get("url") or "") !=
                       (ref["title"], ref["red"], ref["format"], ref["planned"], ref["url"])):
                continue
            # Do not replace a closed snapshot with a later publication or link.
            # A programmed/approved snapshot remains explicitly as of its close.
            if p["state"] not in ("Aprobado", "Aprobada con cambios", "Programado", "Publicado"):
                continue
            row = dict(ref)
            if thumbnails and ref.get("asset"):
                attachment = repo.asset(ref["id"], ref["version"])
                row["thumbnail"] = thumbnail(attachment)
            result.append(row)
    for item in data.get("manual", []):
        if len(result) >= LIMIT:
            break
        if item.get("type") != "Muestra pública":
            continue
        try:
            row = manual_sample(period, item["label"], item["red"], item["format"],
                                date.fromisoformat(item["day"]), item["url"])
        except (KeyError, ValueError, TypeError):
            continue
        if any(s.get("url") == row["url"] for s in result):
            continue
        result.append(dict(title=row["label"], red=row["red"], format=row["format"],
                           state="Referencia manual · publicación no verificada en AM Hub",
                           planned="", real="", date=row["day"], url=row["url"]))
    return result


def thumbnail(asset):
    if not asset or asset.mime not in ("image/png", "image/jpeg"):
        return None
    from PIL import Image, ImageOps
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(asset.payload), formats=["JPEG", "PNG"]) as im:
                if im.width * im.height > 24_000_000:
                    return None
                im = ImageOps.exif_transpose(im)
                im.thumbnail((220, 150))
                output = BytesIO()
                im.convert("RGB").save(output, "JPEG", quality=82)
                return output.getvalue(), im.size
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None


def sample_details(row):
    def stamp(value):
        return datetime.fromisoformat(value).strftime("%d/%m/%Y %H:%M").removesuffix(" 00:00")
    details = [row["red"], row["format"], row["state"]]
    if row.get("planned"):
        details.append("Prevista: " + stamp(row["planned"]))
    if row.get("real"):
        details.append("Publicación real: " + stamp(row["real"]))
    if row.get("date"):
        details.append("Fecha de referencia: " + stamp(row["date"]))
    return " · ".join(details[:3]), " · ".join(details[3:])
