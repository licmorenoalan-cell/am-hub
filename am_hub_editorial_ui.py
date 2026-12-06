"""Streamlit views for the editorial workflow."""

import base64
import html
from hashlib import sha256
import io
import logging
import os
import unicodedata
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import SQLAlchemyError

from am_hub_editorial import (
    CHANNELS, FORMATS, MAX_MEDIA, META, STATES, SHOOT_MODES, SHOOT_STATES, TZ, Access, Editorial, contract_progress,
    lead_days, month_bounds, now, planned_piece, quota_rows, report_snapshot, week_start,
)
from am_hub_editorial_tracking import (
    TYPES as TRACK_TYPES, STATES as TRACK_STATES, OWNERS as TRACK_OWNERS, MAX_INSUMO,
    list_tracking, save_tracking, share_tracking, respond_tracking, tracking_asset, tracking_groups,
)
from am_hub_editorial_service import (
    MODES, PERIODS, RESOURCE_TYPES, clean_card, mutate_service, progress_labels, service_card, service_progress,
)

LOG = logging.getLogger(__name__)
LOGO = Path(__file__).parent / "assets" / "isologo_login_limpio.png"


class EditorialUnavailable(Exception):
    pass


def editorial_enabled(client=None):
    if os.environ.get("AM_HUB_EDITORIAL_V2", "1").strip() != "1":
        return False
    configured = os.environ.get("AM_HUB_EDITORIAL_CLIENTS")
    if configured is None or client is None:
        return True
    normalize = lambda name: unicodedata.normalize("NFC", str(name).strip()).casefold()
    return bool(client) and normalize(client) in {normalize(s) for s in configured.split("|") if s.strip()}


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


def piece_editor(repo, p=None, day=None, plans=None):
    initial = datetime.fromisoformat(p["scheduled"]) if p else datetime.combine(day or now().date(), time(10))
    key = "editorial_edit_" + (p["id"] + str(p["revision"]) if p else repo.client + str(day))
    with st.form(key, clear_on_submit=False):
        title = st.text_input("Título", value=p["title"] if p else "", max_chars=160)
        network, format_col = st.columns(2)
        with network:
            channel = st.selectbox("Red o canal", CHANNELS, index=CHANNELS.index(p["channel"]) if p else 0)
        with format_col:
            fmt = st.selectbox("Formato", FORMATS, index=FORMATS.index(p["format"]) if p else 0)
        day_col, hour_col = st.columns(2)
        with day_col:
            date_value = st.date_input("Fecha prevista", value=initial.date())
        with hour_col:
            hour = st.time_input("Hora prevista (Argentina)", value=initial.time())
        copy = st.text_area("Copy", value=p["copy"] if p else "", max_chars=8000)
        plans = sorted(plans if plans is not None else repo.strategies(), reverse=True)
        previous = p.get("strategy", "") if p else ""
        upload = st.file_uploader("Creatividad privada · JPG, PNG, MP4 · máx. 25 MB", type=["jpg", "jpeg", "png", "mp4"])
        with st.expander("Enlace, adaptación y vínculo editorial"):
            url = st.text_input("Enlace HTTPS (Canva, Reel u otro)", value=p["url"] if p else "", max_chars=2048)
            adaptation = st.checkbox("Adaptación de una pieza de otro canal", value=p.get("adaptation", False) if p else False)
            strategy = st.selectbox("Estrategia del mes (opcional)", ["", *plans],
                                    index=plans.index(previous)+1 if previous in plans else 0,
                                    format_func=lambda month: month or "Sin vincular",
                                    help="Elegí el mismo mes que la fecha prevista. Si movés la pieza a otro mes, cambiá el vínculo.")
            keep = st.checkbox("Conservar archivo actual si no se reemplaza", value=True) if p and p.get("asset") else True
        if st.form_submit_button("Guardar nueva versión" if p else "Crear borrador", type="primary"):
            def save():
                fields = planned_piece(title, datetime.combine(date_value, hour, TZ), channel, fmt, copy, url, adaptation)
                fields["strategy"] = strategy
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


def calendar_view(repo, *, review_only=False, legacy=None, materials=None, sources=None):
    with st.container(key="am_editorial_surface"):
        st.markdown("""<style>
        .st-key-am_editorial_surface [data-testid="stVerticalBlock"] {gap:.58rem}
        .st-key-am_editorial_surface h2 {font-size:1.7rem;padding:.12rem 0}
        .st-key-am_editorial_surface .am-ed-meta {display:flex;align-items:center;flex-wrap:wrap;gap:.32rem .52rem;
          color:#33465d;font-size:.83rem}
        .st-key-am_editorial_surface .am-ed-chip {padding:.09rem .46rem;border-radius:999px;font-weight:650;line-height:1.45}
        .st-key-am_editorial_surface .am-ed-title {font-size:1.05rem!important;padding:0 0 .26rem!important;line-height:1.35!important}
        .st-key-am_editorial_surface .am-ed-day {font-size:.88rem!important;padding:.14rem 0 .34rem!important;color:#29496c!important}
        .st-key-am_editorial_surface .am-ed-meta {margin-bottom:.1rem}
        @media(max-width:600px) {.st-key-am_editorial_surface h2 {font-size:1.45rem}
          .st-key-am_editorial_surface [data-testid="stVerticalBlock"] {gap:.42rem}}
        </style>""", unsafe_allow_html=True)
        return _calendar_view(repo, review_only=review_only, legacy=legacy, materials=materials, sources=sources)


def _calendar_view(repo, *, review_only=False, legacy=None, materials=None, sources=None):
    staff = repo.access.role == "staff"
    scope = f"{repo.client}_{staff}_{review_only}"
    # Request-local only: lazily share one lookup between open forms.
    def get_materials():
        nonlocal materials
        if callable(materials):
            materials = materials()
        return materials or ()
    today = now().date()
    this_week = week_start(today)
    next_week = this_week + timedelta(days=7)
    section = "Calendario"
    if not review_only:
        section = st.radio("Vista editorial", ("Calendario", "Estrategia", "Seguimiento", "Reportes"),
                           horizontal=True, label_visibility="collapsed", key="workspace_" + scope)
    service_record = service_card(repo) if not review_only else (0, None)
    has_service = bool(staff and service_record[1] and service_record[1].get("shared"))
    if section == "Reportes":
        service_view(repo, scope, repo.pieces, this_week, service_record)
        report_view(repo, sources)
        return None
    pieces = repo.pieces() if section != "Seguimiento" else []
    st.markdown("## Aprobaciones" if review_only else
                "## Calendario editorial" if section == "Calendario" else f"## {section} editorial")
    st.caption(repo.client + " · hora Argentina")
    if not review_only:
        service_slot = st.container()
        if section != "Calendario":
            with service_slot:
                service_view(repo, scope, lambda: pieces if section == "Estrategia" else repo.pieces(),
                             this_week, service_record)
            if section == "Estrategia":
                strategy_view(repo, scope, pieces, this_week, repo.strategies())
            else:
                tracking_view(repo, scope, st.session_state.get("tracking_week_" + scope, (next_week, next_week + timedelta(days=6))))
            return None
    plans = repo.strategies()
    setting_rev, settings = repo.settings() if staff else (0, {})
    if not review_only:
        status_slot = st.container()
        strategy_slot = st.container()
        tracking_slot = st.container()
    settings_slot = st.container()
    if staff:
        with settings_slot:
            st.caption("Compartir habilita la revisión en AM Hub. Programar no publica en redes.")
        with st.expander("Configuración de la cuenta"):
            with st.form("settings_" + scope):
                days = st.number_input("Anticipación operativa (días)", 0, 60, value=settings["days"])
                contract = st.checkbox("Usar perfil anterior para la regla de anticipación" if has_service
                                       else "Usar perfil editorial con cuotas", value=settings["contract"])
                start = st.date_input("Fecha de inicio acordada (si aplica)", value=date.fromisoformat(settings["start"]) if settings["start"] else None)
                st.caption("Solo activar en la cuenta que tiene ese Anexo. Después del primer mes se respeta un mínimo de 7 días, sujeto a insumos y novedades.")
                if st.form_submit_button("Guardar configuración"):
                    attempt(lambda: repo.save_settings(setting_rev, days, contract, start))
    options = ("Semana próxima", "Esta semana", "Elegir otra semana", "Todas")
    ranges = {"Semana próxima": next_week, "Esta semana": this_week}
    def range_label(value):
        start = ranges.get(value)
        return f"{value} · {start:%d/%m}–{start+timedelta(days=6):%d/%m}" if start else value
    mode = st.selectbox("Semana de la agenda", options, index=3 if review_only else 0,
                        format_func=range_label, key="range_" + scope, label_visibility="collapsed")
    chosen = st.date_input("Fecha dentro de la semana", next_week, key="pick_" + scope) if mode == "Elegir otra semana" else next_week
    lo = this_week if mode == "Esta semana" else week_start(chosen)
    hi = lo + timedelta(days=6)
    if not review_only:
        tracking_window = None if mode == "Todas" else (lo, hi)
        st.session_state["tracking_week_" + scope] = tracking_window
        with service_slot:
            service_view(repo, scope, lambda: pieces, lo if mode != "Todas" else this_week, service_record)
        with strategy_slot:
            strategy_view(repo, scope, pieces, lo if mode != "Todas" else None, plans)
    if mode == "Elegir otra semana":
        st.caption(f"{lo:%d/%m/%Y} al {hi:%d/%m/%Y}")
    visits = [] if review_only else repo.shoots()
    upcoming = min((s for _, _, s in visits if s["state"] != "Realizada" and
                    datetime.fromisoformat(s["end"]) >= now()), key=lambda s: s["start"], default=None)
    if not review_only:
        pending = sum(p["review_open"] for p in pieces)
        with status_slot:
            card_meta("Agenda", "Información",
                      "1 pieza por aprobar" if pending == 1 else f"{pending} piezas por aprobar",
                      f'Próxima jornada: {datetime.fromisoformat(upcoming["start"]):%d/%m %H:%M}'
                      if upcoming else "")
    channels = list(dict.fromkeys([*CHANNELS, *(p["channel"] for p in pieces)]))
    with st.expander("Filtros"):
        nets = st.multiselect("Redes", channels, key="channels_" + scope)
        forms = st.multiselect("Formatos", FORMATS, key="formats_" + scope)
        states = st.multiselect("Estados", STATES, key="states_" + scope) if staff else []
    display = [p for p in pieces if (mode == "Todas" or lo.isoformat() <= p["scheduled"][:10] <= hi.isoformat())
               and (not nets or p["channel"] in nets) and (not forms or p["format"] in forms)
               and (not states or p["state"] in states) and (not review_only or p["review_open"])]
    agenda_slot = st.container()
    if staff:
        tools_panel = st.checkbox("Mostrar herramientas de edición", key="edit_tools_" + scope)
    else:
        tools_panel = False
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
        if tools_panel:
            if st.checkbox("Nueva pieza", key="new_piece_"+scope):
                piece_editor(repo, day=lo, plans=plans)
            if st.checkbox("Agendar jornada", key="new_shoot_"+scope):
                shoot_editor(repo, scope, get_materials(), day=lo)
        if tools_panel and legacy:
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
        if tools_panel:
            with st.expander("Contadores de semana y mes"):
                st.markdown("**Semana seleccionada**")
                stats(repo, pieces, lo, hi, settings if not has_service else {})
                month = st.date_input("Mes de los contadores", lo, key="count_" + scope)
                start, end = month_bounds(month.strftime("%Y-%m"))
                st.markdown("**Mes seleccionado**")
                stats(repo, pieces, start, end, settings if not has_service else {}, month=True)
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
    with agenda_slot:
        render_agenda(repo, scope, get_materials, display, visits, mode, lo, hi, staff, review_only, plans)
    if not review_only:
        with tracking_slot:
            tracking_view(repo, scope, tracking_window)
    return pieces


def render_agenda(repo, scope, materials, display, visits, mode, lo, hi, staff, review_only, visible_plans):
    agenda = [(p["scheduled"], "piece", p["id"], p["revision"], p) for p in display]
    agenda.extend((max(s["start"], lo.isoformat()+"T00:00") if mode != "Todas" else s["start"],
                   "shoot", ident, rev, s) for ident, rev, s in visits if mode == "Todas" or
                  (s["start"][:10] <= hi.isoformat() and s["end"][:10] >= lo.isoformat()))
    agenda.sort(key=lambda row: row[:3])
    if not agenda:
        st.info("No hay piezas para esta vista." if review_only else "No hay piezas ni jornadas para esta vista.")
    limit = 20
    page = st.number_input("Página", min_value=1, max_value=(len(agenda)-1)//limit+1, step=1,
                           key="page_" + scope + str(len(agenda))) if len(agenda) > limit else 1
    last_day = None
    for stamp, kind, ident, rev, item in agenda[(page-1)*limit:page*limit]:
        day = date.fromisoformat(stamp[:10])
        if day != last_day:
            label = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")[day.weekday()]
            st.markdown(f'<h3 class="am-ed-day">{label} {day:%d/%m}</h3>', unsafe_allow_html=True)
            last_day = day
        if kind == "piece":
            piece_card(repo, item, staff, visible_plans, opened=review_only and len(display) == 1)
        else:
            shoot_card(repo, scope, materials, ident, rev, item)


def piece_card(repo, p, staff, plans, opened=False):
    stamp = datetime.fromisoformat(p["scheduled"])
    state = p["state"]
    key = f'piece_{p["id"]}_{p["number"]}_{p["revision"]}_{staff}'
    label = "Programado (interno)" if state == "Programado" else state
    with st.container(border=True):
        card_meta("Pieza", label, f'{stamp:%H:%M} · {p["channel"]} · {p["format"]} · v{p["number"]}',
                  title=p["title"])
        if not st.checkbox("Abrir pieza", value=opened, key=key+"_open"):
            return
        if p.get("strategy") in plans:
            st.caption("Vinculada a estrategia " + p["strategy"])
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
            if state not in ("Publicado", "Cancelado"):
                if st.checkbox("Editar y crear versión", key=key+"_edit"):
                    st.caption("Una nueva versión cierra la revisión anterior y deja sin efecto su aprobación y programación.")
                    piece_editor(repo, p, plans=plans)
                if st.checkbox("Anular esta pieza", key=key+"_cancel_check"):
                    if st.button("Confirmar cancelación", key=key+"_cancel"):
                        attempt(lambda: repo.transition(action, "Cancelado"))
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


def service_view(repo, scope, get_pieces, week, service_record):
    staff = repo.access.role == "staff"
    rev, record = service_record
    if not staff and not record:
        return
    draft = record.get("draft") if staff else None
    shared = record.get("shared") if staff else record
    suffix = f"service_{scope}"
    label = "Servicio contratado"
    editor_key = "service_work_" + sha256(repr((repo.access.name, repo.client)).encode()).hexdigest() if staff else ""
    saved = staff and st.session_state.pop(editor_key + "_saved", False)
    if saved:
        st.session_state[suffix + "_open"] = True
        st.session_state[suffix + "_edit"] = False
    if not st.checkbox(label, key=suffix + "_open"):
        return
    if staff:
        work = st.session_state.get(editor_key)
        if saved:
            st.success("Borrador guardado. El cliente todavía no ve estos cambios.")
        pending = bool(work and (work["card"] != work["initial"] or work["row"] is not None))
        if not shared:
            st.caption("Ficha interna. El cliente no la ve hasta que la compartas.")
        elif any(draft.get(k) != v for k, v in shared.items()):
            st.caption("Hay cambios de borrador. El cliente sigue viendo la versión compartida.")
        if st.checkbox("Editar ficha de servicio", key=suffix + "_edit"):
            service_editor(repo, rev, draft or {}, editor_key)
            return
        if pending:
            st.info("Tenés cambios sin guardar. Volvé a abrir el editor para retomarlos.")
        elif draft and (not shared or any(draft.get(k) != v for k, v in shared.items())):
            st.caption("Compartir muestra el borrador guardado. Las notas privadas no se incluyen y no se envían avisos.")
            if st.button("Compartir con el cliente", key=suffix + "_share"):
                attempt(lambda: mutate_service(repo, rev, "share"))
        if shared:
            with st.expander("Visibilidad en el portal"):
                if st.button("Retirar ficha del portal", key=suffix + "_hide"):
                    attempt(lambda: mutate_service(repo, rev, "hide"))
    if staff and shared and draft and any(draft.get(k) != v for k, v in shared.items()):
        view = st.radio("Versión de la ficha", ("Compartida", "Borrador interno"), horizontal=True,
                        key=suffix + "_view")
        card = shared if view == "Compartida" else draft
    else:
        card = shared or draft
    if not card:
        return
    card_title("Alcance y recursos")
    safe_line(card["description"])
    for field, title in (("included", "Incluye"), ("excluded", "No incluye"), ("notes", "Observaciones")):
        if card.get(field):
            st.markdown(f"**{title}**")
            safe_line(card[field])
    if staff and draft.get("internal") and st.checkbox("Ver notas internas", key=suffix+"_notes"):
        safe_line(draft["internal"])
    if card["resources"]:
        st.markdown("**Recursos de la cuenta**")
        for item in card["resources"]:
            label = html.escape(item["kind"] + " · " + item["label"])
            url = html.escape(item["url"], quote=True)
            st.markdown(f'<a href="{url}" rel="noopener noreferrer" target="_blank">{label}</a>',
                        unsafe_allow_html=True)
        st.caption("Cada recurso conserva sus permisos originales. AM Hub no cambia el acceso al enlace.")
    if card["goals"]:
        card_title("Avance del calendario")
        pieces = get_pieces()
        chosen = st.radio("Período del avance", ("Semana de la agenda", "Mes"), horizontal=True,
                          key=suffix + "_period")
        if chosen == "Mes":
            month = st.date_input("Mes del avance", week + timedelta(days=3), key=suffix + "_month")
            begin, end = month_bounds(month.strftime("%Y-%m"))
            rows = service_progress(pieces, card["goals"], begin, end)
        else:
            rows = service_progress(pieces, card["goals"], week, week + timedelta(days=6), ("Semanal",))
            st.caption(f"Semana del {week:%d/%m/%Y}. Para las metas mensuales, elegí Mes.")
        if not rows:
            st.caption("No hay metas o referencias vigentes para este período.")
        for row in rows:
            safe_line(service_line(row))
        if rows:
            st.caption("Aprobación vigente según fecha de agenda; publicación según fecha real registrada. "
                       "Programar no publica. Las ventanas parciales no se prorratean.")


def service_line(row):
    lo, hi = (date.fromisoformat(row[k]).strftime("%d/%m") for k in ("start", "end"))
    approved, published, scheduled = progress_labels(row)
    mode = row["mode"]
    target = row["target"]
    period = "semana" if row["window"] == "Semanal" else "mes"
    reference = (f"Sin meta numérica · {period}" if target is None else
                 f"Hasta {target} por {period}" if mode == "Hasta" else f"{mode}: {target} por {period}")
    if row["partial"]:
        reference += " · período parcial"
    detail = f' · {row["note"]}' if row["note"] else ""
    return f'{row["label"]} · {row["channel"]} · {lo}–{hi} · {reference} · {approved} · {published} · {scheduled}{detail}'


def service_editor(repo, rev, draft, key):
    state = st.session_state
    previous = state.get(key)
    if previous is None or (previous["rev"] != rev and previous["row"] is None
                            and previous["card"] == previous["initial"]):
        initial = dict({"description": "", "included": "", "excluded": "", "notes": "",
                        "internal": "", "goals": [], "resources": []}, **draft)
        counter = state[key + "_counter"] = state.get(key + "_counter", 0) + 1
        state[key] = dict(rev=rev, initial=deepcopy(initial), card=deepcopy(initial), row=None, serial=0,
                          prefix=f"{key}_widgets_{counter}")
    work = state[key]
    card, row = work["card"], work["row"]
    if card != work["initial"] or row is not None:
        st.caption("Cambios de esta sesión sin publicar.")
    if work["rev"] != rev:
        st.warning("La ficha guardada cambió en otra sesión. Podés revisar o copiar lo que escribiste antes de recargar.")
        with st.expander("Recuperar la versión guardada"):
            if st.button("Descartar esta edición y recargar", key=key + "_reload"):
                state.pop(key)
                st.rerun()

    def bind(widget, model, field, label, default, *, prefix=work["prefix"], decode=lambda v: v,
             encode=lambda v: v, **options):
        # Keep an independent copy: Streamlit removes widget keys when a view is hidden.
        widget_key = f"{prefix}_{field}"
        if widget_key not in state:
            state[widget_key] = decode(model.get(field, default))
        def remember():
            model[field] = encode(state[widget_key])
        return widget(label, key=widget_key, on_change=remember, **options)

    card_title("1. Resumen")
    bind(st.text_area, card, "description", "¿Qué contrató el cliente?", "", max_chars=220,
         placeholder="Ejemplo: Planificación, producción y gestión de contenidos.")
    bind(st.text_area, card, "included", "Qué incluye", "", max_chars=1800,
         placeholder="Escribí los puntos principales del servicio.")
    with st.expander("Exclusiones y observaciones"):
        bind(st.text_area, card, "excluded", "Qué no incluye", "", max_chars=1800)
        bind(st.text_area, card, "notes", "Observaciones para el cliente", "", max_chars=1800)
        bind(st.text_area, card, "internal", "Notas privadas del equipo", "", max_chars=1800,
             help="Nunca se incluyen en la ficha compartida.")

    def edit(field, index):
        empty = (dict(label="", channel=CHANNELS[0], formats=["Feed"], window=PERIODS[0], mode=MODES[0],
                      target=1, start=now().date().isoformat(), end="", note="")
                 if field == "goals" else dict(label="", kind="Otro recurso", url=""))
        work["serial"] += 1
        work["row"] = dict(field=field, index=index, values=deepcopy(card[field][index]) if index is not None else empty)

    def candidate():
        updated = deepcopy(card)
        if row:
            field, index = row["field"], row["index"]
            value = deepcopy(row["values"])
            if field == "goals" and not value["label"].strip():
                value["label"] = " / ".join(value["formats"]) or "Referencia"
            if index is None:
                updated[field].append(value)
            else:
                updated[field][index] = value
        return updated

    def stage_row():
        updated = candidate()
        # Validate this entry independently; the summary may not have been filled yet.
        clean = clean_card(dict(updated, description="Validación de la fila"))
        card[row["field"]] = clean[row["field"]]
        work["row"] = None
        st.rerun()

    for field, section, noun in (("goals", "2. Metas", "meta"), ("resources", "3. Enlaces de marca", "enlace")):
        card_title(section)
        for i, item in enumerate(card[field]):
            with st.container(border=True):
                if field == "goals":
                    unit = "semana" if item["window"] == "Semanal" else "mes"
                    amount = (f'{item["target"]} por {unit}' if item.get("target") else "Sin meta numérica")
                    if item["mode"] == "Hasta":
                        amount = "Hasta " + amount
                    elif item["mode"] == "Condicional":
                        amount += " · Sujeta a condición"
                    line = f'{item["channel"]} · {item["label"]} · {amount}'
                else:
                    line = item["label"]
                safe_line(line)
                st.button(f"Editar {noun}: {item['label']}", key=f"{key}_{field}_edit_{i}",
                          disabled=row is not None, on_click=edit, args=(field, i))
        if not row or row["field"] != field:
            st.button("Agregar meta" if field == "goals" else "Agregar enlace", key=f"{key}_{field}_add",
                      disabled=row is not None, on_click=edit, args=(field, None))
            continue
        with st.container(border=True):
            v, i = row["values"], row["index"]
            rp = f'{work["prefix"]}_row_{work["serial"]}'
            st.markdown("**" + ("Nueva" if field == "goals" else "Nuevo") + f" {noun}**"
                        if i is None else f"**Editar {noun}**")
            def entry(widget, field, label, default, **options):
                return bind(widget, v, field, label, default, prefix=rp, **options)
            if field == "goals":
                entry(st.selectbox, "channel", "Canal", CHANNELS[0], options=CHANNELS)
                entry(st.multiselect, "formats", "Formato", [], options=FORMATS)
                entry(st.selectbox, "window", "Frecuencia", PERIODS[0], options=PERIODS)
                if v["mode"] != "Sin meta":
                    entry(st.number_input, "target", "Cantidad", 1, min_value=1, max_value=999,
                          decode=lambda n: n or 1)
                with st.expander("Vigencia y excepciones", expanded=v["mode"] != "Fija"):
                    entry(st.selectbox, "mode", "Tipo de meta", MODES[0], options=MODES)
                    if v["mode"] != "Fija" or v["note"] or v["channel"] == "Facebook":
                        entry(st.text_input, "note", "Condición o referencia", "", max_chars=240)
                    entry(st.text_input, "label", "Nombre personalizado (opcional)", "", max_chars=100)
                    for field_name, label in (("start", "Vigente desde"), ("end", "Vigente hasta (opcional)")):
                        entry(st.date_input, field_name, label, "", decode=lambda d: date.fromisoformat(d) if d else None,
                              encode=lambda d: d.isoformat() if d else "")
            else:
                entry(st.text_input, "label", "Nombre del enlace", "", max_chars=100, placeholder="Ejemplo: Guía de marca")
                entry(st.text_input, "url", "Enlace HTTPS", "", max_chars=2048, placeholder="https://…")
                with st.expander("Tipo de recurso (opcional)"):
                    entry(st.selectbox, "kind", "Tipo de recurso", "Otro recurso", options=RESOURCE_TYPES)
            if st.button("Listo", key=rp + "_apply"):
                attempt(stage_row, rerun=False)
            if st.button("Cancelar edición de esta fila", key=rp + "_cancel"):
                work["row"] = None
                st.rerun()
            if i is not None and st.button(f"Quitar {noun} del borrador", key=rp + "_remove"):
                card[field].pop(i)
                work["row"] = None
                st.rerun()

    def save():
        try:
            mutate_service(repo, work["rev"], "save", candidate())
        except (ValueError, PermissionError) as exc:
            state[key + "_error"] = str(exc)
        except SQLAlchemyError as exc:
            LOG.warning("Service draft storage failure: %s", type(exc).__name__)
            state[key + "_error"] = "No se pudo guardar el borrador. Probá de nuevo."
        else:
            state.pop(key)
            state[key + "_saved"] = True

    st.caption("Guardar no comparte la ficha. Si estás editando una meta o un enlace, también se guarda.")
    error = state.pop(key + "_error", None)
    if error:
        st.error(error)
    st.button("Guardar borrador", key=key + "_save", type="primary", disabled=work["rev"] != rev, on_click=save)


def card_title(value):
    st.markdown(f'<h3 class="am-ed-title">{html.escape(value)}</h3>', unsafe_allow_html=True)


def card_meta(kind, state, *details, title=None):
    colors = {
        "Pendiente": ("#fff0c9", "#624100"), "En curso": ("#e6effa", "#22476b"),
        "En revisión": ("#eee8fa", "#453462"), "Finalizada": ("#e1f2e9", "#17563e"),
        "Enviado": ("#fff0c9", "#624100"), "Cambios solicitados": ("#fce5e2", "#80271d"),
        "Cancelado": ("#fce5e2", "#80271d"),
        "Aprobado": ("#e1f2e9", "#17563e"), "Publicado": ("#e1f2e9", "#17563e"),
        "Confirmada": ("#e1f2e9", "#17563e"), "Realizada": ("#e1f2e9", "#17563e"),
        "Reprogramada": ("#fff0c9", "#624100"), "Propuesta": ("#e6effa", "#22476b"),
        "Programado (interno)": ("#e6effa", "#22476b"),
    }
    bg, fg = colors.get(state, ("#edf0f4", "#344456"))
    kind_bg = "#eee8fa" if kind == "Jornada" else "#e6effa"
    esc = html.escape
    chips = f'<span class="am-ed-chip" style="background:{kind_bg};color:#263e63">{esc(kind)}</span>'
    if state != "Información":
        label = "Enviado · por aprobar" if state == "Enviado" else state
        chips += f'<span class="am-ed-chip" style="background:{bg};color:{fg}">{esc(label)}</span>'
    info = "".join(f"<span>{esc(item)}</span>" for item in details if item)
    heading = f'<h3 class="am-ed-title">{esc(title)}</h3>' if title else ""
    st.markdown(f'<div>{heading}<div class="am-ed-meta">{chips}{info}</div></div>', unsafe_allow_html=True)


def tracking_view(repo, scope, window):
    staff = repo.access.role == "staff"
    rows = list_tracking(repo)
    if not staff and not rows:
        return
    pending = sum(r["owner"] == "Cliente" and r["request_text"] and not r["received"] for r in rows)
    active = sum(r["state"] != "Finalizada" for r in rows)
    label = f"En curso · {active} {'seguimiento' if active == 1 else 'seguimientos'}"
    if pending:
        label += f" · {pending} {'pedido pendiente' if pending == 1 else 'pedidos pendientes'}"
    saved = st.session_state.pop("track_saved_"+scope, None)
    if saved:
        st.session_state["track_open_"+scope] = True
        st.session_state["track_new_"+scope] = False
        st.session_state["track_detail_"+scope] = saved
    if not st.checkbox(label, key="track_open_"+scope):
        return
    if window:
        st.caption(f"Semana del {window[0]:%d/%m} al {window[1]:%d/%m}. Cambiá la semana desde Calendario.")
    else:
        st.caption("Todas las fechas.")
    if staff:
        st.caption("Este seguimiento es independiente de Tareas internas. Solo se ve en el portal después de compartirlo.")
        if st.checkbox("Nuevo seguimiento", key="track_new_"+scope):
            tracking_editor(repo, scope)
    if not rows:
        st.caption("Todavía no hay seguimientos.")
        return
    groups = tracking_groups(rows, window)
    shown = {r["id"] for _, group in groups for r in group}
    just_saved = [r for r in rows if r["id"] == saved and r["id"] not in shown]
    if just_saved:
        groups.insert(0, ("Actualizada fuera de la semana", just_saved))
    if not groups:
        st.caption("No hay seguimientos para esta semana. Elegí Todas en el calendario para ver los demás.")
    for title, group in groups:
        if title:
            st.markdown(f"**{title}**")
        for row in group:
            tracking_card(repo, scope, row, staff)


def tracking_card(repo, scope, row, staff):
    item = row["id"]
    key = f"track_{scope}_{item}_{row['revision']}"
    editing_key = "track_edit_"+scope
    details_key = "track_detail_"+scope
    editing = staff and st.session_state.get(editing_key) == item
    answering = not staff and row["owner"] == "Cliente" and row["request_text"] and not row["received"]
    with st.container(border=True):
        date_label, bg, fg = tracking_date(row, now().date())
        card_meta(row["type"], row["state"], title=row["title"])
        st.markdown(f'<span class="am-ed-chip" style="background:{bg};color:{fg}">{html.escape(date_label)}</span>',
                    unsafe_allow_html=True)
        if row["progress"] is not None:
            st.caption(f"Avance informado por AM: {row['progress']} %")
        if staff and not row["shared_current"]:
            st.caption("Cambios no compartidos")
        st.caption("Próxima acción: " + ("AM · insumo recibido" if row["received"] and row["owner"] == "Cliente"
                                         else row["owner"]))
        if staff and st.button("Cerrar edición" if editing else "Editar", key=key+"_edit"):
            st.session_state[editing_key] = None if editing else item
            st.rerun()
        if editing:
            tracking_editor(repo, scope, row)
            return
        if st.button("Cerrar detalle" if st.session_state.get(details_key) == item else
                     "Aportar insumo" if answering else "Ver detalle", key=key+"_details"):
            st.session_state[details_key] = None if st.session_state.get(details_key) == item else item
            st.rerun()
        if st.session_state.get(details_key) != item:
            return
        st.caption(f"Actualizado: {datetime.fromisoformat(row['updated']):%d/%m %H:%M}")
        if row["step"]:
            safe_line(row["step"])
        if row["type"] == "Extraordinaria":
            st.caption("Seguimiento operativo; no constituye aprobación comercial ni genera un cobro.")
        if row["request_text"]:
            safe_line("Insumo solicitado: " + row["request_text"])
        if staff:
            if not row["shared_current"] and st.button("Compartir actualización", key=key+"_share"):
                attempt(lambda: share_tracking(repo, item, row["revision"]))
            if row["shared_current"] and row["received"] and row["request_text"] and st.button(
                    "Volver a solicitar insumo", key=key+"_reopen"):
                attempt(lambda: share_tracking(repo, item, row["revision"], reopen=True))
        elif answering:
            with st.form(key+"_respond"):
                note = st.text_area("Observación para AM", max_chars=2000)
                url = st.text_input("Enlace HTTPS", max_chars=2048)
                attach = st.file_uploader("Adjuntar insumo privado (PDF, JPG o PNG · hasta 12 MB)",
                                          type=["pdf", "jpg", "jpeg", "png"])
                if st.form_submit_button("Enviar insumo a AM", type="primary"):
                    def submit():
                        if attach and attach.size > MAX_INSUMO:
                            raise ValueError("El adjunto supera los 12 MB.")
                        media = (attach.name, attach.getvalue()) if attach else None
                        respond_tracking(repo, item, row["revision"], note=note, url=url, media=media)
                        st.session_state["track_saved_"+scope] = item
                    attempt(submit)
        if row["answers"]:
            st.caption("Historial de insumos recibidos")
            for answer in reversed(row["answers"]):
                n = answer["request"]
                safe_line(f'{answer["at"][:16].replace("T", " ")} · {answer["actor"]} · {answer["asked"]}')
                if answer["note"]:
                    safe_line(answer["note"])
                if answer["url"]:
                    st.link_button("Abrir enlace recibido", answer["url"])
                if answer["document"] and st.checkbox("Preparar descarga privada", key=f"{key}_download_{n}"):
                    attachment = tracking_asset(repo, item, n)
                    if attachment:
                        encoded = base64.b64encode(attachment.payload).decode("ascii")
                        components.html(f'<a download="{attachment.name}" '
                                        f'href="data:{attachment.mime};base64,{encoded}">Descargar insumo</a>', height=36)


def tracking_editor(repo, scope, row=None):
    data = row or {}
    def pick(label, options, key):
        return st.selectbox(label, options, index=options.index(data.get(key, options[0])))
    with st.form(f"tracker_{scope}_{data.get('id')}_{data.get('revision')}"):
        title = st.text_input("Título del seguimiento", value=data.get("title", ""), max_chars=160)
        kind = pick("Tipo de seguimiento", TRACK_TYPES, "type")
        state = pick("Estado del seguimiento", TRACK_STATES, "state")
        due = st.date_input("Vencimiento", value=date.fromisoformat(data["due"]) if data.get("due") else None)
        step = st.text_area("Próximo paso", value=data.get("step", ""), max_chars=500)
        with st.expander("Avance e insumos", expanded=bool(data.get("request_text"))):
            progress = st.number_input("Avance informado (%)", min_value=0, max_value=100, value=data.get("progress"),
                                       step=1, help="Dejalo vacío si no hay un avance medido.")
            owner = pick("Quién tiene la próxima acción", TRACK_OWNERS, "owner")
            request = st.text_area("Insumo a pedir al cliente", value=data.get("request_text", ""), max_chars=1000)
        if st.form_submit_button("Guardar seguimiento"):
            def save():
                ident = save_tracking(repo, title, kind, state, progress, step, owner,
                                      due.isoformat() if due else None, request, data.get("id"),
                                      data.get("revision", 0))
                st.session_state["track_saved_"+scope] = ident
                st.session_state["track_edit_"+scope] = None
            attempt(save)


def tracking_date(row, today):
    if not row["due"]:
        return "Sin vencimiento", "#edf0f4", "#344456"
    day = date.fromisoformat(row["due"])
    label = f"{day:%d/%m/%Y}"
    gap = (day - today).days
    if row["state"] == "Finalizada":
        return label, "#edf0f4", "#344456"
    if gap < 0:
        return label + " · Vencida", "#fee2e2", "#991b1b"
    if gap <= 3:
        return label + (" · Vence hoy" if gap == 0 else " · Próxima a vencer"), "#fef3c7", "#92400e"
    return label, "#e1f2e9", "#17563e"


STRATEGY_LABELS = {
    "objective": "Objetivo del mes", "audience": "Audiencia", "pillars": "Pilares de contenido",
    "metrics": "Métricas a observar y fuente", "owners": "Responsables",
    "inputs": "Insumos y dependencias",
}


def strategy_view(repo, scope, pieces, selected_week, plans):
    staff = repo.access.role == "staff"
    current = now().date().replace(day=1)
    key = "strategy_month_"+scope
    month_options = sorted({current, *(date.fromisoformat(m+"-01") for m in plans)})
    if staff:
        with st.popover("Mes de la estrategia"):
            day = st.date_input("Mes de la estrategia", current, key=key)
    elif len(month_options) > 1:
        day = st.selectbox("Mes de la estrategia", month_options, index=month_options.index(current),
                           format_func=lambda d: d.strftime("%m/%Y"), key=key)
    else:
        day = current
    period = day.strftime("%Y-%m")
    rev, data = plans.get(period, (0, {}))
    draft = data.get("draft", {}) if staff else data
    with st.container():
        card_title("Estrategia del mes")
        if not staff and len(month_options) == 1:
            st.caption(day.strftime("%m/%Y"))
        if not draft:
            st.caption("Todavía no hay estrategia para este mes." if staff else "Todavía no hay estrategia compartida.")
        else:
            if draft.get("objective"):
                safe_line(f'{STRATEGY_LABELS["objective"]}: {draft["objective"].splitlines()[0][:140]}')
            channels = draft.get("focus", {}).get(selected_week.isoformat(), {}) if selected_week else {}
            if channels:
                focus_line = f'Foco de la semana del {selected_week:%d/%m}: ' + " · ".join(
                    f"{c}: {v[:90]}" for c, v in list(channels.items())[:2])
                st.markdown(f'<div style="padding-bottom:.45rem;overflow-wrap:anywhere">{html.escape(focus_line)}</div>',
                            unsafe_allow_html=True)
            with st.expander("Ver estrategia completa"):
                for field, caption in STRATEGY_LABELS.items():
                    if draft.get(field) and (staff or field not in ("owners", "inputs")):
                        st.markdown(f"**{caption}**")
                        safe_line(draft[field])
                for week, channels in sorted(draft.get("focus", {}).items()):
                    st.markdown(f"**Semana del {date.fromisoformat(week):%d/%m}**")
                    for channel, value in channels.items():
                        safe_line(f"{channel}: {value}")
                linked = [p for p in pieces if p.get("strategy") == period]
                if linked:
                    st.markdown("**Piezas vinculadas**")
                    for p in linked:
                        safe_line(f'{p["scheduled"][:10]} · {p["title"]} · {p["state"]}')
    if not staff:
        return
    if not st.checkbox("Gestionar estrategia", key="manage_strategy_"+scope):
        return
    suffix = f"{scope}_{period}_{rev}"
    with st.expander("Editar estrategia" if draft else "Crear estrategia"):
        with st.form("strategy_"+suffix):
            fields = {name: st.text_area(label, draft.get(name, ""), max_chars=2000)
                      for name, label in STRATEGY_LABELS.items()}
            if st.form_submit_button("Guardar estrategia"):
                attempt(lambda: repo.save_strategy(period, rev, fields, draft.get("focus", {})))
    if draft:
        with st.expander("Editar foco por semana y canal"):
            lo, hi = month_bounds(period)
            weeks = [d.isoformat() for i in range(6) for d in [week_start(lo)+timedelta(weeks=i)] if d <= hi]
            week = st.selectbox("Semana", weeks, key="focus_week_"+suffix)
            channel = st.selectbox("Canal del foco", CHANNELS, key="focus_channel_"+suffix)
            focus = {w: dict(channels) for w, channels in draft.get("focus", {}).items()}
            with st.form("focus_"+suffix+week+channel):
                value = st.text_input("Foco semanal", focus.get(week, {}).get(channel, ""), max_chars=300)
                if st.form_submit_button("Guardar foco"):
                    channels = focus.setdefault(week, {})
                    if value.strip():
                        channels[channel] = value.strip()
                    else:
                        channels.pop(channel, None)
                    if not channels:
                        focus.pop(week, None)
                    attempt(lambda: repo.save_strategy(period, rev, draft, focus))
        if data.get("shared_revision") != rev and st.button("Compartir estrategia con el cliente", key="share_"+suffix):
            attempt(lambda: repo.share_strategy(period, rev))


def shoot_card(repo, scope, materials, ident, rev, s):
    staff = repo.access.role == "staff"
    start, end = (datetime.fromisoformat(s[key]) for key in ("start", "end"))
    with st.container(border=True):
        card_meta("Jornada", s["state"], f'{start:%d/%m %H:%M} a {end:%d/%m %H:%M} · {s["mode"]}',
                  title=s["title"])
        if not st.checkbox("Abrir jornada", key=f"open_shoot_{scope}_{ident}_{rev}"):
            return
        if staff:
            safe_line("Responsable: " + s["owner"])
        if s.get("location"):
            safe_line(("Locación interna: " if staff and not s.get("location_shared") else "Locación: ") + s["location"])
        if s["agenda"]:
            safe_line(s["agenda"])
        if s["actual"]:
            st.caption("Fecha real: " + date.fromisoformat(s["actual"]).strftime("%d/%m/%Y"))
        if staff:
            if s.get("shared_current"):
                st.caption("Versión actual compartida.")
            elif st.button("Compartir jornada con el cliente", key="share_shoot_"+scope+ident+str(rev)):
                attempt(lambda: repo.share_shoot(ident, rev))
            if st.checkbox("Editar jornada", key="edit_shoot_"+scope+ident+str(rev)):
                shoot_editor(repo, scope, materials(), ident, rev, s)


def shoot_editor(repo, scope, materials, ident=None, rev=0, shoot=None, day=None):
    data = shoot or {}
    fallback = datetime.combine(day or now().date(), time(10), TZ)
    start = datetime.fromisoformat(data["start"]) if shoot else fallback
    end = datetime.fromisoformat(data["end"]) if shoot else fallback + timedelta(hours=3)
    options = dict(materials)
    linked = data.get("material_id", "")
    if linked and linked not in options:
        options[linked] = "Solicitud vinculada (ya no disponible)"
    suffix = f"{scope}_{ident}_{rev}"
    states = tuple(s for s in SHOOT_STATES if ident or s != "Reprogramada")
    with st.form("shoot_"+suffix):
        title = st.text_input("Nombre de la jornada", data.get("title", ""), max_chars=160)
        start_date = st.date_input("Día de inicio", start.date())
        start_time = st.time_input("Hora de inicio", start.time())
        end_date = st.date_input("Día de fin", end.date())
        end_time = st.time_input("Hora de fin", end.time())
        mode = st.selectbox("Modalidad", SHOOT_MODES, index=SHOOT_MODES.index(data.get("mode", SHOOT_MODES[0])))
        location = st.text_input("Locación (interna por defecto)", data.get("location", ""), max_chars=255)
        share_location = st.checkbox("Mostrar locación al compartir", value=data.get("location_shared", False))
        owner = st.text_input("Responsable de la jornada", data.get("owner", ""), max_chars=255)
        agenda = st.text_area("Agenda y lista de tomas (visible al compartir)", data.get("agenda", ""), max_chars=3000)
        state = st.selectbox("Estado de la jornada", states, index=states.index(data.get("state", states[0])))
        actual = st.date_input("Fecha real (solo si fue realizada)", date.fromisoformat(data["actual"]) if data.get("actual") else None)
        ids = ["", *options]
        material = st.selectbox("Solicitud de Materiales relacionada", ids, index=ids.index(linked),
                                format_func=lambda i: options.get(i, "Sin vincular"),
                                help="Si hay una solicitud por la misma jornada, vinculala para que el informe no la cuente dos veces.")
        if st.form_submit_button("Guardar jornada"):
            fields = dict(title=title, start=datetime.combine(start_date, start_time, TZ).isoformat(),
                          end=datetime.combine(end_date, end_time, TZ).isoformat(), mode=mode,
                          location=location, location_shared=share_location, owner=owner, agenda=agenda,
                          state=state, actual=actual.isoformat() if actual else "", material_id=material)
            attempt(lambda: repo.save_shoot(rev, fields, ident))


def report_sections(data):
    auto = data["auto"]
    sections = [
        ("Planificado y publicado", [" · ".join([r["canal"], r["formato"], f'{r["planificado"]} previstas',
          f'{r["publicado"]} publicadas', f'{r["pendiente"]} pendientes']) for r in auto["calendar"]]),
        ("Alcance de referencia", [f"{label}: {plan} previstas, {done} publicadas. {target}."
                                  for label, plan, done, target in auto["contract"]]),
        ("Avance del servicio contratado", [service_line(row) for row in auto.get("service_progress", [])]),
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
        ("Jornadas del calendario (automático)", [
            f'{s["label"]} · {s["state"]} · Prevista: {s["planned"] or "fuera del mes"}'
            f' · Real: {s["real"] or "sin realización registrada en el mes"}' for s in auto.get("shoots", [])]),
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
            pieces = repo.pieces()
            card = service_card(repo)[1]["shared"]
            snapshot = report_snapshot(period, pieces, {} if card else repo.settings()[1], shoots=repo.shoots(), **cols)
            if card:
                start, end = month_bounds(period)
                snapshot["service_progress"] = service_progress(
                    [p for p in pieces if p.get("shared")], card["goals"], start, end)
            repo.save_report(period, rev, "regenerate", auto=snapshot)
        if st.button("Regenerar datos automáticos" if record["draft"] else "Generar borrador", key="generate_"+key):
            attempt(generate)
        draft = record["draft"]
        if draft:
            manual = draft["manual"]
            notes_key = "notes_"+key
            feedback = st.session_state.pop("report_feedback_"+repo.client, None)
            saved_key = "report_saved_"+repo.client
            if feedback:
                st.error(feedback)
            if st.session_state.pop(saved_key, None) == period:
                st.success("Edición guardada.")

            def mutate_report(action):
                # Callback runs before Streamlit rebuilds the widgets, so the
                # action is bound to the revision the operator actually saw.
                try:
                    changes = dict(notes=st.session_state[notes_key], manual=manual) if action == "edit" else {}
                    repo.save_report(period, rev, action, **changes)
                    if action == "edit":
                        st.session_state[saved_key] = period
                except (ValueError, PermissionError) as exc:
                    st.session_state["report_feedback_"+repo.client] = str(exc)
                except SQLAlchemyError as exc:
                    LOG.warning("Report storage failure: %s", type(exc).__name__)
                    st.session_state["report_feedback_"+repo.client] = "No se pudo actualizar el informe."

            with st.form("draft_"+key):
                st.text_area("Lectura del mes y próximos pasos", draft["notes"], max_chars=10000, key=notes_key)
                st.form_submit_button("Guardar edición", on_click=mutate_report, args=("edit",))
            st.caption("Guardá los cambios antes de cerrar. Se cierra el último borrador guardado y el cliente no lo verá hasta que lo compartas.")
            confirm_close = st.checkbox("Confirmar cierre interno", key="confirm_close_"+key)
            st.button("Cerrar versión guardada", key="close_saved_"+key, disabled=not confirm_close,
                      on_click=mutate_report, args=("close",))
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
