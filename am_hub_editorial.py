"""Tenant-scoped editorial workflow. No network calls, notifications or publishing."""

import calendar
import ipaddress
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import Column, Integer, LargeBinary, MetaData, String, Table, Text, insert, select, update
from sqlalchemy.exc import IntegrityError

TZ = ZoneInfo("America/Argentina/Buenos_Aires")
CHANNELS = ("Instagram", "Facebook", "LinkedIn", "Web", "Mailing", "TikTok", "YouTube", "Otro")
FORMATS = ("Feed", "Placa", "Carrusel", "Reel", "Story", "Video", "Circular", "Novedad", "Otro")
STATES = ("Borrador", "Enviado", "Cambios solicitados", "Aprobado", "Programado", "Publicado")
MAX_MEDIA = 25 * 1024 * 1024
MEDIA_TYPES = {"image/jpeg", "image/png", "video/mp4"}
META = MetaData()
DOCS = Table(
    "amhub_editorial_documents", META,
    Column("client", String(255), primary_key=True),
    Column("kind", String(20), primary_key=True),
    Column("id", String(36), primary_key=True),
    Column("revision", Integer, nullable=False),
    Column("body", Text, nullable=False),
)
ASSETS = Table(
    "amhub_editorial_assets", META,
    Column("client", String(255), primary_key=True),
    Column("piece", String(36), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("name", String(255), nullable=False),
    Column("mime", String(20), nullable=False),
    Column("payload", LargeBinary, nullable=False),
)


def now():
    return datetime.now(TZ)


def week_start(day):
    return day - timedelta(days=day.weekday())


def month_bounds(period):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ValueError("Indicá un mes válido.")
    start = date.fromisoformat(period + "-01")
    return start, start.replace(day=calendar.monthrange(start.year, start.month)[1])


def valid_url(value):
    """Outbound only: never fetch a submitted URL from the server or embed it."""
    value = value.strip()
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        if (parsed.scheme != "https" or parsed.username is not None or parsed.port not in (None, 443)
                or "." not in host or host.endswith((".local", ".internal", ".localhost", ".test"))
                or any(ch.isspace() or ord(ch) < 32 for ch in value) or "\\" in value
                or not re.fullmatch(r"[a-z0-9.-]+", host) or len(value) > 2048):
            raise ValueError
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None or all(part.isdigit() for part in host.split(".")):
            raise ValueError
    except ValueError:
        raise ValueError("Usá un enlace HTTPS público válido, sin credenciales.") from None
    return value


def checked_media(name, mime, payload):
    # Validate format from bytes rather than trusting the uploader MIME.
    signature = {
        "image/jpeg": payload.startswith(b"\xff\xd8\xff"),
        "image/png": payload.startswith(b"\x89PNG\r\n\x1a\n"),
        "video/mp4": len(payload) >= 12 and payload[4:8] == b"ftyp",
    }
    if mime not in MEDIA_TYPES or not signature.get(mime) or len(payload) > MAX_MEDIA:
        raise ValueError("Adjuntá JPG, PNG o MP4 válido, de hasta 25 MB.")
    return (str(name).replace("\\", "/").rsplit("/", 1)[-1][:240], mime, payload)


def planned_piece(title, scheduled, channel, fmt, copy, url="", adaptation=False):
    if channel not in CHANNELS or fmt not in FORMATS or not title.strip():
        raise ValueError("Completá título, red y formato.")
    if len(title) > 160 or len(copy) > 8000:
        raise ValueError("Máximo: 160 caracteres de título y 8.000 de copy.")
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=TZ)
    return dict(title=title.strip(), scheduled=scheduled.astimezone(TZ).isoformat(timespec="minutes"),
                channel=channel, format=fmt, copy=copy, url=valid_url(url), adaptation=bool(adaptation))


def _scope(table, client, **keys):
    return (table.c.client == client) & _keys(table, keys)


def _keys(table, keys):
    from sqlalchemy import and_, true
    return and_(true(), *(table.c[name] == value for name, value in keys.items()))


class Conflict(ValueError):
    pass


@dataclass(frozen=True)
class Access:
    name: str
    role: str
    clients: tuple


class Editorial:
    def __init__(self, engine, access, client):
        if not client or len(client) > 255 or client not in access.clients or access.role not in ("cliente", "staff"):
            raise PermissionError("Cuenta fuera de alcance.")
        self.engine, self.access, self.client = engine, access, client

    def _staff(self):
        if self.access.role != "staff":
            raise PermissionError("Solo el equipo puede hacer este cambio.")

    def _where(self, kind, ident):
        return _scope(DOCS, self.client, kind=kind, id=ident)

    def _read(self, conn, kind, ident):
        row = conn.execute(select(DOCS.c.revision, DOCS.c.body).where(self._where(kind, ident))).first()
        return (row.revision, json.loads(row.body)) if row else (0, None)

    def _save(self, conn, kind, ident, revision, body):
        if not revision:
            conn.execute(insert(DOCS).values(client=self.client, kind=kind, id=ident,
                                             revision=1, body=json.dumps(body)))
        else:
            result = conn.execute(update(DOCS).where(
                self._where(kind, ident), DOCS.c.revision == revision
            ).values(body=json.dumps(body), revision=revision + 1))
            if result.rowcount != 1:
                raise Conflict("El registro cambió. Volvé a abrirlo antes de guardar.")

    def _list(self, kind):
        with self.engine.connect() as conn:
            rows = conn.execute(select(DOCS.c.id, DOCS.c.revision, DOCS.c.body).where(
                _scope(DOCS, self.client, kind=kind))).all()
        return [(r.id, r.revision, json.loads(r.body)) for r in rows]

    def _event(self, version, action, note=""):
        return dict(version=version, action=action, note=note, actor=self.access.name,
                    at=now().isoformat(timespec="minutes"))

    def pieces(self):
        result = []
        for ident, revision, doc in self._list("piece"):
            versions = doc["versions"]
            if self.access.role == "cliente":
                versions = [v for v in versions if v.get("shared")]
                if not versions:
                    continue
                visible = versions[-1]
                active = visible["number"] == doc["versions"][-1]["number"]
                if not active:
                    visible = dict(visible, state="Revisión cerrada")
                    versions = versions[:-1] + [visible]
                history = [e for e in doc["history"] if e["action"] in (
                    "Enviado", "Cambios solicitados", "Aprobado", "Programado", "Publicado",
                    "Aprobación invalidada por nueva versión")
                           and e["version"] in {v["number"] for v in versions}]
            else:
                visible, active, history = versions[-1], True, doc["history"]
            result.append(dict(visible, id=ident, revision=revision if active else None, versions=versions,
                               history=history, review_open=active and visible["state"] == "Enviado"))
        return sorted(result, key=lambda item: (item["scheduled"], item["id"]))

    def save_piece(self, fields, ident=None, expected=0, media=None, keep_media=True):
        self._staff()
        ident = ident or uuid4().hex
        # Enforce the payload contract at the storage boundary as well as in the UI.
        legacy_id = fields.get("legacy_id")
        fields = planned_piece(fields["title"], datetime.fromisoformat(fields["scheduled"]),
                               fields["channel"], fields["format"], fields["copy"],
                               fields.get("url", ""), fields.get("adaptation", False))
        if legacy_id:
            fields["legacy_id"] = legacy_id
        if media:
            media = checked_media(*media)
        with self.engine.begin() as conn:
            rev, doc = self._read(conn, "piece", ident)
            if rev != expected:
                raise Conflict("La pieza cambió. Volvé a abrirla.")
            doc = doc or dict(versions=[], history=[])
            old = doc["versions"][-1] if doc["versions"] else None
            if old and old.get("legacy_id"):
                fields = dict(fields, legacy_id=old["legacy_id"])
            if old and old["state"] == "Publicado":
                raise ValueError("Una publicación registrada no se reescribe. Creá otra pieza.")
            number = len(doc["versions"]) + 1
            asset = number if media else old.get("asset") if old and keep_media else None
            doc["versions"].append(dict(fields, number=number, state="Borrador", asset=asset, shared=False,
                                        approved=False))
            if old and old.get("approved"):
                doc["history"].append(self._event(old["number"], "Aprobación invalidada por nueva versión"))
            doc["history"].append(self._event(number, "Nueva versión"))
            self._save(conn, "piece", ident, rev, doc)
            if media:
                name, mime, payload = media
                conn.execute(insert(ASSETS).values(client=self.client, piece=ident, version=number,
                                                  name=name, mime=mime, payload=payload))
        return ident

    def import_legacy(self, fields, legacy_id):
        ident = sha256(legacy_id.encode()).hexdigest()[:32]
        try:
            return self.save_piece(dict(fields, legacy_id=legacy_id), ident=ident)
        except IntegrityError as exc:
            raise Conflict("Este registro anterior ya se copió.") from exc

    def transition(self, selected, action, note="", published_at=None):
        if action in ("Aprobado", "Cambios solicitados"):
            if self.access.role != "cliente":
                raise PermissionError("Solo el cliente puede aprobar o pedir cambios.")
        else:
            self._staff()
        note = note.strip()
        if len(note) > 2000 or (action == "Cambios solicitados" and not note):
            raise ValueError("Ingresá el motivo del cambio (hasta 2.000 caracteres).")
        if len({i for i, _ in selected}) != len(selected):
            raise ValueError("Hay piezas duplicadas en la selección.")
        allowed = {"Enviado": ("Borrador",), "Aprobado": ("Enviado",),
                   "Cambios solicitados": ("Enviado",), "Programado": ("Aprobado",),
                   "Publicado": ("Aprobado", "Programado")}
        with self.engine.begin() as conn:
            for ident, expected in sorted(selected):
                rev, doc = self._read(conn, "piece", ident)
                if not doc or not expected or rev != expected:
                    raise Conflict("Una pieza cambió o ya no está disponible. Revisá la selección.")
                v = doc["versions"][-1]
                if v["state"] not in allowed.get(action, ()):
                    raise ValueError("La pieza no está en un estado válido para esa acción.")
                if action == "Programado" and datetime.fromisoformat(v["scheduled"]) < now():
                    raise ValueError("La programación interna requiere fecha futura; creá una versión actualizada.")
                if action in ("Programado", "Publicado") and not v.get("approved"):
                    raise ValueError("Falta la aprobación de esta versión.")
                if action == "Publicado":
                    if not published_at or published_at > now() or published_at < datetime.fromisoformat(v["approved_at"]):
                        raise ValueError("Registrá una publicación real, posterior a la aprobación y no futura.")
                    v["published_at"] = published_at.astimezone(TZ).isoformat(timespec="minutes")
                if action == "Enviado":
                    v["shared"] = True
                if action == "Aprobado":
                    v["approved"] = True
                    v["approved_at"] = now().isoformat(timespec="minutes")
                v["state"] = action
                doc["history"].append(self._event(v["number"], action, note))
                self._save(conn, "piece", ident, rev, doc)

    def asset(self, ident, version):
        with self.engine.connect() as conn:
            _, doc = self._read(conn, "piece", ident)
            if not doc:
                return None
            match = next((v for v in doc["versions"] if v["number"] == version), {})
            if self.access.role == "cliente" and not match.get("shared"):
                return None
            if not match.get("asset"):
                return None
            return conn.execute(select(ASSETS.c.name, ASSETS.c.mime, ASSETS.c.payload).where(
                _scope(ASSETS, self.client, piece=ident, version=match["asset"]))).first()

    def settings(self):
        with self.engine.connect() as conn:
            rev, data = self._read(conn, "settings", "calendar")
        return rev, data or dict(days=7, contract=False, start="")

    def save_settings(self, expected, days, contract, start):
        self._staff()
        if not 0 <= days <= 60 or (contract and not start):
            raise ValueError("Indicá anticipación válida y la fecha de inicio si activás el alcance.")
        try:
            with self.engine.begin() as conn:
                self._save(conn, "settings", "calendar", expected, dict(days=days, contract=contract,
                                                                      start=start.isoformat() if start else ""))
        except IntegrityError as exc:
            raise Conflict("La configuración cambió en otra sesión. Volvé a abrirla.") from exc

    def reports(self):
        all_reports = sorted(self._list("report"), reverse=True)
        if self.access.role == "cliente":
            return [(period, None, {"closed": [client_report(v) for v in data["closed"] if v.get("shared")]})
                    for period, _, data in all_reports if any(v.get("shared") for v in data["closed"])]
        return all_reports

    def save_report(self, period, expected, action, auto=None, notes=None, manual=None, version=None):
        self._staff()
        month_bounds(period)
        with self.engine.begin() as conn:
            rev, record = self._read(conn, "report", period)
            if rev != expected:
                raise Conflict("El informe cambió. Volvé a abrirlo.")
            record = record or dict(draft=None, closed=[])
            if action == "regenerate":
                prior = record["draft"] or dict(notes="", manual=[])
                record["draft"] = dict(prior, auto=auto)
            elif action == "edit" and record["draft"] is not None:
                record["draft"].update(notes=notes, manual=manual)
            elif action == "close" and record["draft"] is not None:
                if notes is not None and manual is not None:
                    record["draft"].update(notes=notes, manual=manual)
                record["closed"].append(dict(record["draft"], version=len(record["closed"]) + 1,
                                             closed_at=now().isoformat(), shared=False))
                record["draft"] = None
            elif action == "share":
                match = next((v for v in record["closed"] if v["version"] == version), None)
                if match is None:
                    raise ValueError("Cerrá una versión antes de compartir.")
                if not match["shared"]:
                    match.update(shared=True, shared_at=now().isoformat())
            else:
                raise ValueError("Acción no disponible para este informe.")
            try:
                self._save(conn, "report", period, rev, record)
            except IntegrityError as exc:
                raise Conflict("Ya se generó este período en otra sesión.") from exc


def lead_days(settings, scheduled):
    start = date.fromisoformat(settings["start"]) if settings.get("contract") and settings.get("start") else None
    if start:
        month = start.replace(day=28) + timedelta(days=4)
        first_month_end = month.replace(day=min(start.day, calendar.monthrange(month.year, month.month)[1]))
        if scheduled >= first_month_end:
            return max(7, settings["days"])
    return settings["days"]


def quota_rows(pieces, start, end, settings):
    """Keep calendar dates and real publication dates independent; no fabricated monthly weekly target."""
    def inside(value):
        return bool(value) and start.isoformat() <= value[:10] <= end.isoformat()
    groups = {}
    for p in pieces:
        group = groups.setdefault((p["channel"], p["format"]), [0, 0, 0])
        if inside(p["scheduled"]):
            group[0] += 1
        if p["state"] == "Publicado" and inside(p.get("published_at")):
            group[1] += 1
        if inside(p["scheduled"]) and p["state"] != "Publicado":
            group[2] += 1
    return [dict(canal=c, formato=f, planificado=a, publicado=b, pendiente=d)
            for (c, f), (a, b, d) in sorted(groups.items()) if a or b or d]


def contract_progress(pieces, start, end, settings):
    if not settings.get("contract") or end.isoformat() < settings.get("start", ""):
        return []
    def counts(channel, formats, lo=start, hi=end):
        return tuple(sum(r[field] for r in quota_rows(pieces, lo, hi, settings)
                         if r["canal"] == channel and (not formats or r["formato"] in formats))
                     for field in ("planificado", "publicado"))
    rows = []
    cursor = week_start(start)
    while cursor <= end:
        hi = cursor + timedelta(days=6)
        lo = max(start, cursor, date.fromisoformat(settings["start"]))
        bound = min(end, hi)
        if lo <= bound:
            partial = lo != cursor or bound != hi
            for channel, formats, target in (("Instagram", ("Feed", "Placa", "Carrusel"), 3),
                                             ("LinkedIn", (), 2)):
                rows.append((f"{cursor:%d/%m} · {channel}", *counts(channel, formats, lo, bound),
                             f"{target}/semana" + (" · ventana parcial" if partial else "")))
        cursor += timedelta(days=7)
    monthly = start.day == 1 and end == month_bounds(start.strftime("%Y-%m"))[1]
    for channel, formats, target in (("Instagram", ("Reel", "Video"), "4/mes, sujeto a material"),
                                      ("Instagram", ("Story",), "aprox. día por medio"),
                                      ("Mailing", ("Circular",), "hasta 4/mes"),
                                      ("Web", ("Novedad",), "actualización mensual"),
                                      ("Facebook", (), "adaptaciones, sin cuota adicional")):
        if monthly:
            lo = max(start, date.fromisoformat(settings["start"]))
            rows.append((f"{channel} · {' / '.join(formats) if formats else 'Distribución'}",
                         *counts(channel, formats, lo, end),
                         target + (" · inicio parcial" if lo != start else "")))
    return rows


def report_snapshot(period, pieces, settings, legacy, campaigns, milestones, recordings, previous):
    start, end = month_bounds(period)
    def in_month(value):
        return bool(re.match(rf"^{period}(?:$|[-T ])", str(value)))
    def unique(rows):
        seen = set()
        for row in rows:
            key = str(row.get("id") or "")
            if key and key not in seen:
                seen.add(key)
                yield row
    def dated(rows, label, field):
        return [dict(label=str(r.get(label) or ""), state=str(r.get("estado") or "Sin dato"),
                     at=str(r.get(field) or ""))
                for r in unique(rows) if in_month(r.get(field, ""))]
    month_pieces = [p for p in pieces if in_month(p["scheduled"]) or in_month(p.get("published_at"))]
    adopted = {p.get("legacy_id") for p in pieces}
    same_month = [r for r in unique(previous) if r.get("mes") == period and
                  str(r.get("estado", "")).strip().casefold() in ("disponible", "compartido")]
    metrics = []
    if len(same_month) == 1:
        source = same_month[0]
        for key, label in (("alcance", "Alcance"), ("interacciones", "Interacciones"),
                           ("consultas", "Consultas"), ("inversion", "Inversión")):
            value = str(source.get(key, "")).strip()
            if re.fullmatch(r"\d+(?:[.,]\d+)?", value):
                metrics.append((label, value))
    return dict(
        calendar=quota_rows(month_pieces, start, end, settings),
        contract=contract_progress(month_pieces, start, end, settings),
        pieces=[dict(title=p["title"], channel=p["channel"], format=p["format"], version=p["number"],
                     state=p["state"], planned=p["scheduled"], real=p.get("published_at", ""),
                     shared=bool(p.get("shared")))
                for p in month_pieces],
        legacy=dated((r for r in legacy if str(r.get("id")) not in adopted), "tema", "fecha"),
        campaigns=dated(campaigns, "campania", "mes"),
        undated_campaigns=sum(not r.get("mes") for r in unique(campaigns)),
        milestones=dated(milestones, "objetivo", "mes"),
        recordings=dated(recordings, "solicitud", "fecha_entrega"),
        metrics=metrics,
        previous=sorted({r["mes"] for r in previous if re.fullmatch(r"\d{4}-\d{2}", str(r.get("mes", "")))
                         and r["mes"] < period}, reverse=True)[:3],
        missing=["Las métricas por canal requieren valor comprobado y fuente. Ausencia de dato no equivale a cero.",
                 "Las campañas sin mes y las grabaciones sin fecha comprobada no se computan."] +
                (["Hay varios informes anteriores para el mismo mes; las métricas no se consolidaron."]
                 if len(same_month) > 1 else []),
    )


def client_report(report):
    """A shared report can include aggregate plans, not titles of private pieces."""
    auto = report["auto"]
    return dict(report, auto=dict(auto, legacy=[], pieces=[p for p in auto["pieces"] if p.get("shared")]))
