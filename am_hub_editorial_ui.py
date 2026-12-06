"""Streamlit views for the editorial workflow."""

import base64
import html
from hashlib import sha256
import io
import logging
import os
from datetime import date, datetime, time, timedelta
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import SQLAlchemyError

from am_hub_editorial import (
    CHANNELS, FORMATS, MAX_MEDIA, META, STATES, TZ, Access, Editorial, contract_progress,
    lead_days, month_bounds, now, planned_piece, quota_rows, report_snapshot, week_start,
)

LOG = logging.getLogger(__name__)
LOGO = Path(__file__).parent / "assets" / "isologo_login_limpio.png"


class EditorialUnavailable(Exception):
    pass


def editorial_enabled():
    return os.environ.get("AM_HUB_EDITORIAL_V2", "").strip() == "1"


@st.cache_resource
def check_schema(_engine):
    schema = inspect(_engine)
    if not all(schema.has_table(table.name) for table in META.sorted_tables):
        raise EditorialUnavailable
    return True


@st.cache_resource
def local_engine():
    return create_engine("sqlite:///" + os.environ.get(
        "AM_HUB_EDITORIAL_LOCAL_DB", str(Path(__file__).parent / ".editorial-local.sqlite3")))


@st.cache_resource
def initialize_local(_engine):
    META.create_all(_engine)


def open_editorial(client, user, role, allowed, engine=None):
    if not client or client not in allowed or role not in ("cliente", "equipo", "admin", "admin_general"):
        st.error("No tenés permisos editoriales para este cliente.")
        return None
    access = Access(user, "cliente" if role == "cliente" else "staff", tuple(allowed))
    if engine is None:
        engine = local_engine()
        initialize_local(engine)
    else:
        try:
            check_schema(engine)
        except SQLAlchemyError as exc:
            raise EditorialUnavailable from exc
    return Editorial(engine, access, client)


def attempt(callback, *, rerun=True):
    try:
        callback()
    except (ValueError, PermissionError) as exc:
        st.error(str(exc))
    except SQLAlchemyError as exc:
        LOG.warning("Editorial storage failure: %s", type(exc).__name__)
        st.error("No se pudo guardar. Verificá que el módulo esté instalado e intentá de nuevo.")
    else:
        if rerun:
            st.rerun()


def preview(repo, p, key):
    ratio = "9 / 16" if p["format"] in ("Reel", "Story") else "4 / 5" if p["channel"] == "Instagram" else "16 / 9"
    load = p.get("asset") and st.checkbox("Mostrar imagen o video privado", key=key + "_preview")
    if load:
        asset = repo.asset(p["id"], p["number"])
        if asset:
            encoded = base64.b64encode(asset.payload).decode("ascii")
            # Inline in the authenticated Streamlit session, not /media or a public bucket.
            url = "data:" + asset.mime + ";base64," + encoded
            tag = (f'<video controls playsinline preload="metadata" src="{url}"></video>'
                   if asset.mime == "video/mp4" else f'<img alt="Creatividad" src="{url}">')
            components.html(
                '<style>body{margin:0} video,img{width:100%;height:100%;object-fit:contain}'
                '.p{margin:auto;max-width:100%;background:#12243c}</style>'
                f'<div class="p" style="width:{236 if ratio == "9 / 16" else 325}px;aspect-ratio:{ratio}">{tag}</div>',
                height=420 if ratio == "9 / 16" else 290,
            )
    elif not p.get("asset"):
        st.markdown(
            f'<div style="aspect-ratio:{ratio};max-width:215px;display:grid;place-items:center;'
            'background:#e8f0fa;color:#1f4e79;border-radius:12px;text-align:center;padding:12px">'
            f'{html.escape(p["channel"])}<br>{html.escape(p["format"])}</div>', unsafe_allow_html=True)
    if p.get("url"):
        st.link_button("Abrir Canva / pieza externa", p["url"])
        st.caption("El enlace puede pedir acceso. Si no abre, solicitá permisos o una copia privada en AM HUB.")
    if p["copy"]:
        st.markdown(
            '<div style="white-space:pre-wrap;overflow-wrap:anywhere">' + html.escape(p["copy"]) + "</div>",
            unsafe_allow_html=True,
        )


def piece_editor(repo, p=None, day=None):
    initial = datetime.fromisoformat(p["scheduled"]) if p else datetime.combine(day or now().date(), time(10))
    key = "editorial_edit_" + (p["id"] + str(p["revision"]) if p else repo.client + str(day))
    with st.form(key, clear_on_submit=False):
        title = st.text_input("Título", value=p["title"] if p else "", max_chars=160)
        channel = st.selectbox("Red o canal", CHANNELS, index=CHANNELS.index(p["channel"]) if p else 0)
        fmt = st.selectbox("Formato", FORMATS, index=FORMATS.index(p["format"]) if p else 0)
        date_value = st.date_input("Fecha prevista", value=initial.date())
        hour = st.time_input("Hora prevista (Argentina)", value=initial.time())
        copy = st.text_area("Copy", value=p["copy"] if p else "", max_chars=8000)
        url = st.text_input("Enlace HTTPS (Canva, Reel u otro)", value=p["url"] if p else "", max_chars=2048)
        adaptation = st.checkbox("Adaptación de una pieza de otro canal", value=p.get("adaptation", False) if p else False)
        upload = st.file_uploader("Creatividad privada · JPG, PNG, MP4 · máx. 25 MB", type=["jpg", "jpeg", "png", "mp4"])
        keep = st.checkbox("Conservar archivo actual si no se reemplaza", value=True) if p and p.get("asset") else True
        if st.form_submit_button("Guardar nueva versión" if p else "Crear borrador", type="primary"):
            def save():
                fields = planned_piece(title, datetime.combine(date_value, hour, TZ), channel, fmt, copy, url, adaptation)
                if upload and upload.size > MAX_MEDIA:
                    raise ValueError("El archivo supera los 25 MB.")
                repo.save_piece(fields, p["id"] if p else None, p["revision"] if p else 0,
                                (upload.name, upload.type, upload.getvalue()) if upload else None, keep)
            attempt(save)


def stats(repo, pieces, lo, hi, settings, month=False):
    data = quota_rows(pieces, lo, hi, settings)
    if data:
        st.dataframe(data, hide_index=True, use_container_width=True)
    else:
        st.caption("Sin piezas registradas en este período.")
    if settings.get("contract"):
        rows = contract_progress(pieces, lo, hi, settings)
        if not month:
            rows = [r for r in rows if "/semana" in r[3]]
        if rows:
            st.dataframe([dict(alcance=r[0], planificado=r[1], publicado=r[2], referencia=r[3])
                          for r in rows], hide_index=True, use_container_width=True)
        st.caption("Facebook no suma una cuota de producción. Las semanas cortadas no se prorratean.")


def calendar_view(repo, *, review_only=False, legacy=None):
    staff = repo.access.role == "staff"
    scope = f"{repo.client}_{staff}_{review_only}"
    pieces = repo.pieces()
    setting_rev, settings = repo.settings() if staff else (0, {})
    today = now().date()
    this_week = week_start(today)
    next_week = this_week + timedelta(days=7)
    st.title("Aprobaciones" if review_only else "Calendario de contenidos")
    st.caption(repo.client + " · horarios de Argentina")
    if staff:
        st.caption("Compartir en AM HUB habilita la revisión. Programar y registrar publicaciones no envía avisos ni publica en redes.")
        with st.expander("Configuración de la cuenta"):
            with st.form("settings_" + scope):
                days = st.number_input("Anticipación operativa (días)", 0, 60, value=settings["days"])
                contract = st.checkbox("Usar alcance verificado de Estudio Méndez", value=settings["contract"])
                start = st.date_input("Fecha de inicio acordada (si aplica)", value=date.fromisoformat(settings["start"]) if settings["start"] else None)
                st.caption("Solo activar en la cuenta que tiene ese Anexo. Después del primer mes se respeta un mínimo de 7 días, sujeto a insumos y novedades.")
                if st.form_submit_button("Guardar configuración"):
                    attempt(lambda: repo.save_settings(setting_rev, days, contract, start))
    mode = st.radio("Período", ("Semana próxima", "Esta semana", "Elegir otra semana", "Todas"),
                    index=3 if review_only else 0, horizontal=True, key="range_" + scope)
    chosen = st.date_input("Fecha dentro de la semana", next_week, key="pick_" + scope) if mode == "Elegir otra semana" else next_week
    lo = this_week if mode == "Esta semana" else week_start(chosen)
    hi = lo + timedelta(days=6)
    if mode != "Todas":
        st.caption(f"{lo:%d/%m/%Y} al {hi:%d/%m/%Y}")
    channels = list(dict.fromkeys([*CHANNELS, *(p["channel"] for p in pieces)]))
    nets = st.multiselect("Redes", channels, key="channels_" + scope)
    forms = st.multiselect("Formatos", FORMATS, key="formats_" + scope)
    states = st.multiselect("Estados", STATES, key="states_" + scope) if staff else []
    display = [p for p in pieces if (mode == "Todas" or lo.isoformat() <= p["scheduled"][:10] <= hi.isoformat())
               and (not nets or p["channel"] in nets) and (not forms or p["format"] in forms)
               and (not states or p["state"] in states) and (not review_only or p["review_open"])]
    if staff:
        alerts = [p for p in pieces if p["state"] in ("Borrador", "Cambios solicitados") and
                  date.fromisoformat(p["scheduled"][:10]) - timedelta(
                      days=lead_days(settings, date.fromisoformat(p["scheduled"][:10]))) <= today]
        if alerts:
            st.warning(f"{len(alerts)} pieza(s) requieren revisión de AM por anticipación o vencimiento.")
            with st.expander("Piezas que requieren revisión"):
                for p in alerts:
                    day = date.fromisoformat(p["scheduled"][:10])
                    cutoff = day - timedelta(days=lead_days(settings, day))
                    st.text(f'{p["title"]} · {p["state"]} · Compartir antes de o el {cutoff:%d/%m}')
        with st.expander("Nueva pieza"):
            piece_editor(repo, day=lo)
        if legacy:
            with st.expander("Calendario anterior · referencia interna"):
                if st.checkbox("Consultar registros anteriores", key="legacy_"+scope):
                    df = legacy()
                    if df.empty:
                        st.caption("No hay piezas en el calendario anterior.")
                    else:
                        available = {str(r["id"]): r for r in df.to_dict("records") if r.get("id")}
                        used = {p.get("legacy_id") for p in pieces}
                        choices = [i for i in available if i not in used]
                        df = df[["tema", "fecha", "canal", "formato", "estado"]]
                        st.dataframe(df, hide_index=True, use_container_width=True)
                        if choices:
                            old_id = st.selectbox("Pieza anterior para copiar como borrador", choices,
                                                  format_func=lambda i: available[i]["tema"] or i)
                            old = available[old_id]
                            if st.button("Copiar como borrador", key="copy_legacy_" + scope):
                                def copy():
                                    try:
                                        stamp = datetime.fromisoformat(str(old["fecha"]))
                                        if len(str(old["fecha"])) == 10:
                                            stamp = stamp.replace(hour=10)
                                    except ValueError:
                                        raise ValueError("La pieza anterior no tiene fecha válida. Creala manualmente.") from None
                                    old_channel = str(old["canal"]).strip().casefold()
                                    old_format = str(old["formato"]).strip().casefold()
                                    channel = "Mailing" if old_channel == "email" else next(
                                        (c for c in CHANNELS if c.casefold() == old_channel), "Otro")
                                    fmt = {"post": "Feed", "reels": "Reel", "historia": "Story", "historias": "Story"}.get(
                                        old_format, next((f for f in FORMATS if f.casefold() == old_format), "Otro"))
                                    fields = planned_piece(old["tema"], stamp, channel, fmt, old["copy"], str(old["link_canva"]))
                                    repo.import_legacy(fields, old_id)
                                attempt(copy)
        with st.expander("Contadores de semana y mes"):
            st.markdown("**Semana seleccionada**")
            stats(repo, pieces, lo, hi, settings)
            month = st.date_input("Mes de los contadores", lo, key="count_" + scope)
            start, end = month_bounds(month.strftime("%Y-%m"))
            st.markdown("**Mes seleccionado**")
            stats(repo, pieces, start, end, settings, month=True)
    candidates = {p["id"]: p for p in display if (p["state"] == "Borrador" if staff else p["review_open"])}
    if candidates:
        token = sha256(repr([(i, p["revision"]) for i, p in candidates.items()]).encode()).hexdigest()[:16]
        with st.expander("Compartir por lote" if staff else "Revisar por lote"):
            with st.form("batch_" + scope + token):
                ids = st.multiselect("Seleccionar piezas", list(candidates), format_func=lambda i:
                                     f'{candidates[i]["title"]} · v{candidates[i]["number"]}')
                note = st.text_area("Motivo (obligatorio para pedir cambios)", max_chars=2000) if not staff else ""
                if st.form_submit_button("Compartir seleccionadas" if staff else "Aprobar seleccionadas") and ids:
                    attempt(lambda: repo.transition([(i, candidates[i]["revision"]) for i in ids],
                                                    "Enviado" if staff else "Aprobado"))
                if not staff and st.form_submit_button("Pedir cambios en seleccionadas") and ids:
                    attempt(lambda: repo.transition([(i, candidates[i]["revision"]) for i in ids],
                                                    "Cambios solicitados", note))
    if not display:
        st.info("No hay piezas para esta vista.")
    limit = 20
    page = st.number_input("Página", min_value=1, max_value=(len(display)-1)//limit+1, step=1,
                           key="page_" + scope + str(len(display))) if len(display) > limit else 1
    last_day = None
    for p in display[(page-1)*limit:page*limit]:
        day = date.fromisoformat(p["scheduled"][:10])
        if day != last_day:
            label = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")[day.weekday()]
            st.markdown(f"### {label} {day:%d/%m}")
            last_day = day
        piece_card(repo, p, staff)


def piece_card(repo, p, staff):
    stamp = datetime.fromisoformat(p["scheduled"])
    state = p["state"]
    key = f'piece_{p["id"]}_{p["number"]}_{p["revision"]}_{staff}'
    label = "Programado (interno)" if state == "Programado" else state
    with st.container(border=True):
        st.subheader(p["title"])
        st.caption(f'{stamp:%d/%m/%Y %H:%M} · {p["channel"]} · {p["format"]} · v{p["number"]} · {label}')
        if p.get("published_at"):
            st.caption("Publicación real registrada: " + datetime.fromisoformat(p["published_at"]).strftime("%d/%m/%Y %H:%M"))
        preview(repo, p, key)
        action = [(p["id"], p["revision"])]
        if staff:
            if state == "Borrador" and st.button("Compartir para revisión", key=key+"_share"):
                attempt(lambda: repo.transition(action, "Enviado"))
            if state == "Aprobado" and st.button("Marcar programación interna", key=key+"_schedule"):
                attempt(lambda: repo.transition(action, "Programado"))
            if state in ("Aprobado", "Programado"):
                with st.expander("Registrar publicación ya realizada"):
                    with st.form(key+"_published"):
                        day = st.date_input("Fecha real", now().date())
                        hour = st.time_input("Hora real", now().time().replace(second=0, microsecond=0))
                        if st.form_submit_button("Confirmar registro interno"):
                            attempt(lambda: repo.transition(action, "Publicado", published_at=datetime.combine(day, hour, TZ)))
            if state != "Publicado":
                with st.expander("Editar y crear versión"):
                    st.caption("Una nueva versión cierra la revisión anterior y deja sin efecto su aprobación y programación.")
                    piece_editor(repo, p)
        elif p["review_open"]:
            with st.form(key+"_review"):
                note = st.text_area("Motivo del cambio", max_chars=2000)
                if st.form_submit_button("Aprobar versión", type="primary"):
                    attempt(lambda: repo.transition(action, "Aprobado"))
                if st.form_submit_button("Pedir cambios"):
                    attempt(lambda: repo.transition(action, "Cambios solicitados", note))
        with st.expander("Historial y versiones"):
            for e in reversed(p["history"]):
                safe_line(f'{e["at"][:16].replace("T", " ")} · v{e["version"]} · {e["action"]} · {e["actor"]}')
                if e["note"]:
                    safe_line(e["note"])
            older = {v["number"]: v for v in p["versions"] if v["number"] != p["number"]}
            version = st.selectbox("Ver otra versión", [None, *reversed(older)], key=key+"_history",
                                   format_func=lambda v: f"v{v}" if v else "Seleccionar")
            if version:
                v = older[version]
                st.caption(f'{v["title"]} · {v["scheduled"][:16].replace("T", " ")} · {v["channel"]} · {v["format"]}')
                preview(repo, dict(v, id=p["id"]), key + f"_old{version}")


def safe_line(line):
    st.markdown('<div style="white-space:pre-wrap;overflow-wrap:anywhere">'
                + html.escape(line) + "</div>", unsafe_allow_html=True)


def report_sections(data):
    auto = data["auto"]
    sections = [
        ("Planificado y publicado", [" · ".join([r["canal"], r["formato"], f'{r["planificado"]} previstas',
          f'{r["publicado"]} publicadas', f'{r["pendiente"]} pendientes']) for r in auto["calendar"]]),
        ("Alcance de referencia", [f"{label}: {plan} previstas, {done} publicadas. {target}."
                                  for label, plan, done, target in auto["contract"]]),
        ("Calendario y publicaciones (automático)", [
            f'{p["title"]} · {p["channel"]} · {p["format"]} · v{p["version"]} · {p["state"]} · '
            f'Prevista: {p["planned"][:16].replace("T", " ")} · Real: {(p["real"] or "")[:16].replace("T", " ") or "sin dato"}'
            for p in auto["pieces"]]),
    ]
    for field, label in (("legacy", "Calendario anterior (referencia, no computado)"),
                         ("campaigns", "Campañas con período (automático)"),
                         ("milestones", "Hitos del plan de trabajo (automático)"),
                         ("recordings", "Jornadas con fecha registrada (automático)")):
        sections.append((label, [f'{r["label"]} · {r["state"]} · {r["at"]}' for r in auto[field]]))
    sections.extend([
        ("Métricas de referencia (reporte previo del mismo período, sin desglose por canal)",
         [f"{label}: {value}" for label, value in auto.get("metrics", [])]),
        ("Registros manuales", [f'{r["type"]} · {r["state"]} · {r["channel"]} · {r["label"]} · Fuente: {r["source"]}'
                               for r in data["manual"]]),
        ("Lectura del mes y próximos pasos", data["notes"].splitlines()),
        ("Datos faltantes y criterios", auto["missing"] +
         ([f'{auto["undated_campaigns"]} campaña(s) sin período verificable.'] if auto["undated_campaigns"] else [])),
        ("Períodos anteriores disponibles", auto["previous"]),
    ])
    return [(label, lines) for label, lines in sections if lines]


def render_pdf(client, period, data):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.utils import ImageReader
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    out = io.BytesIO()
    styles = getSampleStyleSheet()
    blue = colors.HexColor("#1F4E79")
    styles.add(ParagraphStyle("MainAM", fontName="Helvetica-Bold", fontSize=23, leading=27, textColor=blue))
    styles.add(ParagraphStyle("SectionAM", fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=blue,
                              spaceBefore=12, spaceAfter=5, keepWithNext=True))
    styles.add(ParagraphStyle("TextAM", fontName="Helvetica", fontSize=9.6, leading=13, spaceAfter=4))
    styles.add(ParagraphStyle("RightAM", parent=styles["TextAM"], alignment=TA_RIGHT, textColor=blue))
    esc = lambda s: html.escape(str(s)).replace("\n", "<br/>")
    def page(canvas, doc):
        canvas.setFillColor(blue)
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(A4[0]-44, 26, f"AM Consultora / {period} / {doc.page}")
        if doc.page == 1 and LOGO.is_file():
            canvas.drawImage(ImageReader(str(LOGO)), 44, A4[1]-98, width=68, height=57,
                             preserveAspectRatio=True, anchor="c", mask="auto")
    status = f'Versión {data["version"]}' if "version" in data else "Borrador interno"
    story = [Paragraph("AM CONSULTORA<br/>INFORME EJECUTIVO MENSUAL", styles["RightAM"]), Spacer(1, 35),
             Paragraph("INFORME MENSUAL", styles["MainAM"]), Spacer(1, 8),
             Paragraph(esc(client), styles["SectionAM"])]
    meta = Table([[Paragraph("<b>PERÍODO</b>", styles["TextAM"]), Paragraph(esc(period), styles["TextAM"])],
                  [Paragraph("<b>VERSIÓN</b>", styles["TextAM"]), Paragraph(esc(status), styles["TextAM"])]],
                 colWidths=[125, A4[0]-225])
    meta.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#DCE6F1")),
                              ("GRID", (0, 0), (-1, -1), .4, colors.HexColor("#B5C4D1")),
                              ("TOPPADDING", (0, 0), (-1, -1), 5)]))
    story.append(meta)
    for heading, lines in report_sections(data):
        story.append(Paragraph(esc(heading), styles["SectionAM"]))
        story.extend(Paragraph(esc(line), styles["TextAM"]) for line in lines if line.strip())
    SimpleDocTemplate(out, pagesize=A4, leftMargin=44, rightMargin=44, topMargin=44, bottomMargin=44,
                      title="Informe mensual", author="AM Consultora").build(story, onFirstPage=page, onLaterPages=page)
    return out.getvalue()


def show_report(repo, period, data, key):
    for title, lines in report_sections(data):
        st.markdown(f"**{title}**")
        for line in lines:
            safe_line(line)
    if st.checkbox("Preparar PDF", key="prepare_" + key):
        pdf = render_pdf(repo.client, period, data)
        # The only recipient is the currently authorized session; don't register a public media URL.
        encoded = base64.b64encode(pdf).decode("ascii")
        components.html(f'<a download="informe-{period}.pdf" href="data:application/pdf;base64,{encoded}">'
                        'Descargar PDF</a>', height=34)


def report_view(repo, sources=None):
    staff = repo.access.role == "staff"
    st.title("Informes mensuales")
    st.caption(repo.client)
    reports = {p: (rev, r) for p, rev, r in repo.reports()}
    # Editorial snapshots are a separate workflow; historical uploads remain untouched.
    if staff:
        chosen = st.date_input("Mes del informe", now().date().replace(day=1), key="month_report_" + repo.client)
        period = chosen.strftime("%Y-%m")
    elif reports:
        period = st.selectbox("Período", list(reports), key="client_report_" + repo.client)
    else:
        st.info("Todavía no hay informes mensuales compartidos.")
        return
    rev, record = reports.get(period, (0, {"draft": None, "closed": []}))
    key = f"{repo.client}_{period}_{rev}_{staff}"
    if staff:
        def generate():
            cols = sources(period)
            saved_periods = [{"mes": p} for p, (_, r) in reports.items() if r["closed"]]
            cols["previous"].extend(saved_periods)
            snapshot = report_snapshot(period, repo.pieces(), repo.settings()[1], **cols)
            repo.save_report(period, rev, "regenerate", auto=snapshot)
        if st.button("Regenerar datos automáticos" if record["draft"] else "Generar borrador", key="generate_"+key):
            attempt(generate)
        draft = record["draft"]
        if draft:
            manual = draft["manual"]
            with st.form("draft_"+key):
                notes = st.text_area("Lectura del mes y próximos pasos", draft["notes"], max_chars=10000)
                if st.form_submit_button("Guardar edición"):
                    attempt(lambda: repo.save_report(period, rev, "edit", notes=notes, manual=manual))
                if st.form_submit_button("Guardar y cerrar versión"):
                    attempt(lambda: repo.save_report(period, rev, "close", notes=notes, manual=manual))
            with st.expander("Hitos, campañas, jornadas y métricas manuales"):
                idx = st.selectbox("Registro manual", [None, *range(len(manual))], key="entry_"+key,
                                   format_func=lambda i: manual[i]["label"] if i is not None else "Agregar registro")
                current = manual[idx] if idx is not None else {}
                types = ("Hito", "Campaña", "Grabación", "Métrica")
                statuses = ("Planificado", "Hecho", "Sin dato")
                channels = CHANNELS + ("General",)
                with st.form(f"manual_{key}_{idx}"):
                    kind = st.selectbox("Tipo", types, index=types.index(current.get("type", types[0])))
                    state = st.selectbox("Estado", statuses, index=statuses.index(current.get("state", statuses[0])))
                    ch = st.selectbox("Canal", channels, index=channels.index(current.get("channel", "General")))
                    label = st.text_input("Detalle o métrica con valor", current.get("label", ""), max_chars=300)
                    source = st.text_input("Fuente del dato", current.get("source", ""), max_chars=300)
                    if st.form_submit_button("Guardar registro"):
                        def save_row():
                            if not label.strip() or not source.strip():
                                raise ValueError("Completá el detalle y su fuente.")
                            item = dict(type=kind, state=state, channel=ch, label=label.strip(), source=source.strip())
                            rows = [r for i, r in enumerate(manual) if i != idx]
                            if item not in rows:
                                rows.insert(len(rows) if idx is None else idx, item)
                            repo.save_report(period, rev, "edit", notes=draft["notes"], manual=rows)
                        attempt(save_row)
                    if idx is not None and st.form_submit_button("Quitar registro de este borrador"):
                        attempt(lambda: repo.save_report(period, rev, "edit", notes=draft["notes"],
                                                         manual=[r for i, r in enumerate(manual) if i != idx]))
            with st.expander("Previsualizar borrador guardado", expanded=True):
                show_report(repo, period, draft, key)
    for v in reversed(record["closed"]):
        label = "Compartido" if v["shared"] else "Cerrado · interno"
        with st.expander(f'Versión {v["version"]} · {label}', expanded=not staff):
            show_report(repo, period, v, key + str(v["version"]))
            if staff and not v["shared"]:
                consent = st.checkbox("Revisé que este informe no incluye información interna o borradores que no deban compartirse.",
                                      key="consent_"+key+str(v["version"]))
                if st.button("Compartir con el cliente", disabled=not consent, key="publish_"+key+str(v["version"])):
                    attempt(lambda: repo.save_report(period, rev, "share", version=v["version"]))
