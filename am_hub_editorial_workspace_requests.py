"""Streamlit views for the unified editorial workspace."""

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
    CHANNELS, FORMATS, MAX_MEDIA, MEDIA_EXTENSIONS, MOV_GUIDANCE, QUICKTIME_MIME, checked_media, META, STATES, SHOOT_MODES, SHOOT_STATES, TZ, Access, Editorial, contract_progress,
    lead_days, month_bounds, now, planned_piece, quota_rows, report_snapshot, valid_url, week_start,
)
from am_hub_editorial_weekly import (
    NETWORKS, DAYS, approved_link, batch_input, calendar_pilot, can_manage_calendar, configure_calendar, day_groups,
)
from am_hub_editorial_tracking_resources import (
    STATES as TRACK_STATES, MAX_INSUMO, available_people, list_tracking, save_tracking,
    share_tracking, respond_tracking, tracking_asset, tracking_groups, tracking_resource_asset,
)
from am_hub_editorial_service_plan import (
    MODES, PERIODS, PUBLIC_FIELDS, RESOURCE_TYPES, clean_card, mutate_service, progress_labels, service_card,
    service_progress,
)
from am_hub_editorial_period import (
    as_day, calendar_month_options, calendar_status_visible, is_cancelled, legacy_calendar_rows, month_label, month_options,
    tracking_filter, tracking_matches, weeks_in_month,
)
from am_hub_editorial_ideas import idea_reference
from am_hub_editorial_ideas_ui import weekly_ideas
from am_hub_service_summary import service_summary_html
from am_hub_content_request import request_content
from am_hub_report_samples import (
    COLUMNS as REPORT_COLUMNS, LIMIT as SAMPLE_LIMIT, calendar_rows, calendar_samples,
    load_samples, manual_sample, sample_details,
)

LOG = logging.getLogger(__name__)
print("AM_HUB_EDITORIAL_WORKSPACE report-month-v1", flush=True)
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


def piece_link(p):
    if p.get("url"):
        from urllib.parse import urlparse
        host = (urlparse(p["url"]).hostname or "").lower()
        canva = host in ("canva.com", "www.canva.com", "canva.link")
        st.link_button("Abrir copia editable en Canva" if canva else "Abrir enlace compartido", p["url"])
        if canva:
            st.caption("Editá la copia compartida, no el original. Si el enlace no permite editar una copia, pedila al equipo.")
        else:
            st.caption("El enlace conserva sus permisos originales.")


def preview(repo, p, key, show_documents=True):
    ratio = "9 / 16" if p["format"] in ("Reel", "Story") else "4 / 5" if p["channel"] == "Instagram" else "16 / 9"
    asset_key = key + "_preview"
    show_inline = repo.access.role == "cliente" and calendar_pilot(repo)[1]
    if p.get("asset") and not show_inline and not st.session_state.get(asset_key):
        open_panel(asset_key, "Ver imagen o video")
    load = p.get("asset") and (show_inline or st.session_state.get(asset_key))
    if load:
        asset = repo.asset(p["id"], p["number"])
        if asset:
            from am_hub_editorial_media_preview import inline_creative
            # Inline in the authenticated Streamlit session, not /media or a public bucket.
            tag, download = inline_creative(asset.name, asset.mime, asset.payload, alt="Creatividad")
            if asset.mime == QUICKTIME_MIME:
                st.caption(MOV_GUIDANCE)
            components.html(
                '<style>body{margin:0} video,img{width:100%;height:100%;object-fit:contain}'
                '.p{margin:auto;max-width:100%;background:#12243c}</style>'
                f'<div class="p" style="width:{236 if ratio == "9 / 16" else 325}px;aspect-ratio:{ratio}">{tag}</div>'
                + download,
                height=(420 if ratio == "9 / 16" else 290) + (46 if download else 0),
            )
    if p["copy"] or p["format"] == "Story":
        from am_hub_editorial_piece_detail import copy_box
        st.markdown(copy_box(p["copy"], p["format"]), unsafe_allow_html=True)
    if show_documents:
        piece_review_documents(repo, p, key)


def piece_review_documents(repo, p, key, manage=False, *, collapsible=True):
    from am_hub_editorial_internal_review import CHANGES, can_edit_piece, can_handoff, policy_for
    from am_hub_editorial_review_documents import add_review_pdf, render_review_page, review_pdf, share_review_pdf

    items = p.get("review_documents", ())
    editable = manage and can_edit_piece(repo) and p["state"] not in ("Publicado", "Cancelado")
    upload_allowed = editable and (not policy_for(repo) or (p["channel"], p["format"]) != ("Web", "Novedad")
                                   or (p["state"] == "Borrador" and not p.get("shared")
                                       and p.get("internal_review", {}).get("status") in (None, CHANGES)))
    if not items and not editable:
        return
    with (st.expander("Documentos de revisión (PDF)") if collapsible else st.container()):
        if not collapsible:
            st.markdown("**Documentos de revisión (PDF)**")
        if upload_allowed:
            with st.form(key + "_pdf_form"):
                upload = st.file_uploader("Adjuntar PDF privado · hasta 12 MB", type=["pdf"])
                st.caption("No reemplaza la creatividad ni se publica. El cliente no lo ve hasta compartirlo.")
                if st.form_submit_button("Guardar PDF privado") and upload:
                    def save_pdf():
                        if upload.size > MAX_INSUMO:
                            raise ValueError("El PDF supera los 12 MB.")
                        add_review_pdf(repo, p["id"], p["revision"], (upload.name, upload.type, upload.getvalue()))
                    attempt(save_pdf)
        for item in items:
            rid = item["id"]
            item_key = key + "_pdf_" + rid
            safe_line(f'{item["name"]} · {item["pages"]} pág.')
            if editable:
                st.caption("Compartido con el cliente" if item["shared"] else "Privado")
                if (not item["shared"] and p.get("shared") and p["state"] in ("Enviado", "Cambios solicitados")
                        and can_handoff(repo) and st.button("Compartir este PDF con el cliente", key=item_key+"_share")):
                    attempt(lambda: share_review_pdf(repo, p["id"], p["revision"], rid))
            if not st.session_state.get(item_key):
                open_panel(item_key, "Abrir PDF")
                continue
            asset = review_pdf(repo, p["id"], p["number"], rid)
            if asset is None:
                st.info("El PDF no está disponible.")
                continue
            back_panel(item_key, "Cerrar PDF")
            page = 1 if item["pages"] == 1 else st.selectbox(
                "Página", range(1, item["pages"]+1), key=item_key+"_page")
            image = render_review_page(asset.payload, page)
            if image:
                # Use data inside the authorized session, not Streamlit's media endpoint.
                encoded = base64.b64encode(image).decode("ascii")
                st.markdown(f'<img alt="Página {page} del PDF" style="width:100%;max-width:720px" '
                            f'src="data:image/png;base64,{encoded}">', unsafe_allow_html=True)
            else:
                st.caption("Vista previa no disponible. Podés descargar el PDF.")
            encoded = base64.b64encode(asset.payload).decode("ascii")
            name = html.escape(asset.name, quote=True)
            # Sandboxed component with no scripts. Keep the original available
            # for download only; do not instantiate a browser PDF viewer.
            components.html(f'<a download="{name}" href="data:application/pdf;base64,{encoded}">Descargar PDF</a>',
                            height=36)


def piece_editor(repo, p=None, day=None, plans=None, done=lambda: None):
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
        url = st.text_input("Enlace HTTPS (Canva, Reel u otro)", value=p["url"] if p else "", max_chars=2048)
        plans = sorted(plans if plans is not None else repo.strategies(), reverse=True)
        previous = p.get("strategy", "") if p else ""
        upload = st.file_uploader("Creatividad privada · JPG, PNG, MP4, MOV · máx. 25 MB",
                                   type=MEDIA_EXTENSIONS, help=MOV_GUIDANCE)
        with st.expander("Adaptación y vínculo editorial"):
            adaptation = st.checkbox("Adaptación de una pieza de otro canal", value=p.get("adaptation", False) if p else False)
            strategy = st.selectbox("Estrategia del mes (opcional)", ["", *plans],
                                    index=plans.index(previous)+1 if previous in plans else 0,
                                    format_func=lambda month: month or "Sin vincular",
                                    help="Si solo cambiás la fecha, se conserva el vínculo original aunque la pieza pase a otro mes.")
            keep = st.checkbox("Conservar exactamente el archivo adjunto (la creatividad no cambió)", value=True,
                               help="Solo para conservar los mismos bytes al corregir título o copy. Si cambia el enlace, "
                                    "la red o el formato, adjuntá el archivo final nuevo.") if p and p.get("asset") else True
        if p:
            st.caption("Cambiar solo la fecha u hora conserva el estado y la versión. Los cambios de contenido crean un borrador nuevo.")
        if st.form_submit_button("Guardar cambios" if p else "Crear borrador", type="primary"):
            def save():
                fields = planned_piece(title, datetime.combine(date_value, hour, TZ), channel, fmt, copy, url, adaptation)
                fields["strategy"] = strategy
                if upload and upload.size > MAX_MEDIA:
                    raise ValueError("El archivo supera los 25 MB.")
                repo.save_piece(fields, p["id"] if p else None, p["revision"] if p else 0,
                                (upload.name, upload.type, upload.getvalue()) if upload else None, keep)
                done()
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


def calendar_view(repo, *, review_only=False, legacy=None, materials=None, sources=None,
                  reports=False, tracking_target=None, historical=None, client_section=None,
                  marketing=False, activity="", staff_weekly=False, staff_version_labels=False):
    with st.container(key="am_editorial_surface"):
        st.markdown("""<style>
        .st-key-am_editorial_surface [data-testid="stVerticalBlock"] {gap:.58rem}
        .st-key-editorial_board_nav {max-width:22rem}
        .st-key-editorial_board_nav [data-testid="stColumn"] {min-width:0!important}
        .st-key-editorial_board_nav button[kind="primary"] {background:#173058;color:#fff;border-color:#173058}
        .st-key-am_editorial_surface h2 {font-size:1.7rem;padding:.12rem 0}
        .st-key-am_editorial_surface .am-ed-meta {display:flex;align-items:center;flex-wrap:wrap;gap:.32rem .52rem;
          color:#33465d;font-size:.83rem}
        .st-key-am_editorial_surface .am-ed-chip {padding:.09rem .46rem;border-radius:999px;font-weight:650;line-height:1.45}
        .st-key-am_editorial_surface .am-ed-title {font-size:1.05rem!important;padding:0 0 .26rem!important;line-height:1.35!important}
        .st-key-am_editorial_surface .am-ed-day {font-size:.88rem!important;padding:.14rem 0 .34rem!important;color:#29496c!important}
        .st-key-am_editorial_surface .am-ed-meta {margin-bottom:.65rem;min-height:1.45rem}
        .st-key-editorial_toolbar[data-testid="stVerticalBlock"],
        .st-key-editorial_filters[data-testid="stVerticalBlock"],
        .st-key-editorial_toolbar > [data-testid="stVerticalBlock"],
        .st-key-editorial_filters > [data-testid="stVerticalBlock"] {flex-direction:row;flex-wrap:wrap;align-items:center}
        .st-key-editorial_toolbar [data-testid="stElementContainer"],
        .st-key-editorial_filters > [data-testid="stElementContainer"] {width:auto!important}
        .st-key-am_editorial_surface button[kind="secondary"] {
          background:#fff!important;color:#223e61!important;border:1px solid #cbd5e1!important;
        }
        @media(max-width:600px) {.st-key-am_editorial_surface h2 {font-size:1.45rem}
          .st-key-am_editorial_surface [data-testid="stSegmentedControl"] button {padding-inline:.44rem!important}
          .st-key-am_editorial_surface [data-testid="stVerticalBlock"] {gap:.42rem}}
        </style>""", unsafe_allow_html=True)
        return_after_review = not review_only and client_section == "Calendario"
        client_board = (repo.access.role == "cliente" and (review_only or client_section == "Calendario")
                        and calendar_pilot(repo)[1])
        if client_board:
            st.caption("Marketing digital / Calendario de contenido")
            st.markdown("## Calendario semanal")
            review_only = False
            client_section = "Calendario"
            st.caption("Piezas compartidas · Abrí el detalle para autorizar o pedir cambios.")
        return _calendar_view(repo, review_only=review_only, legacy=legacy, materials=materials, sources=sources,
                              reports=reports, tracking_target=tracking_target, historical=historical,
                              client_section=client_section, marketing=marketing, activity=activity,
                              return_after_review=return_after_review, staff_weekly=staff_weekly,
                              staff_version_labels=staff_version_labels)


def open_panel(key, label, value=True, token="", **options):
    return st.button(label, key=f"action_{key}_{label}_{token or value}", on_click=st.session_state.__setitem__,
                     args=(key, value), **options)


def back_panel(key, label="Volver"):
    open_panel(key, label, None)


def _calendar_view(repo, *, review_only=False, legacy=None, materials=None, sources=None,
                   reports=False, tracking_target=None, historical=None, client_section=None,
                   marketing=False, activity="", return_after_review=False, staff_weekly=False,
                   staff_version_labels=False):
    staff = repo.access.role == "staff"
    scope = f"{repo.client}_{staff}_{review_only}" + ("_marketing" if marketing else "")
    state = st.session_state
    panel_key = "editorial_panel_" + scope
    pilot = calendar_pilot(repo)[1]
    client_board = pilot and not staff and (review_only or client_section == "Calendario")
    staff_board = staff and marketing and staff_weekly
    if client_section and not staff:
        if client_section != "Calendario":
            state[panel_key] = None
        if tracking_target and client_section == "Seguimiento":
            state["track_detail_" + scope] = tracking_target
    elif reports:
        destination = "Reportes"
        state[panel_key] = None
        state["editorial_section_" + scope] = destination
        if state.get("workspace_" + scope) != destination:
            state["workspace_" + scope] = destination
    panel = state.get(panel_key)
    calendar_return = not staff and return_after_review
    notice_key = f"calendar_decision_{scope}_{repo.access.name}"
    if calendar_return and not panel:
        notice = state.pop(notice_key, None)
        if notice:
            st.success(notice)
    def reviewed_from_calendar(target):
        # Called only after the domain transaction returned successfully.
        state.pop(panel_key, None)
        state[notice_key] = "Pieza autorizada." if target == "Aprobado" else "Pedido de cambios guardado."
    today = now().date()
    month_key = "editorial_month_value_" + scope
    week_key = "editorial_week_value_" + scope
    month = state.get(month_key, today.replace(day=1))
    selected = state.get(week_key)
    section = client_section or "Calendario"
    if client_section == "Estrategia":
        # Landing link always opens the current month's complete published strategy.
        month, selected = today.replace(day=1), None
    if not review_only and panel is None and staff and not client_section:
        section_key = "editorial_section_" + scope
        nav_key = "workspace_" + scope
        default = "Inicio" if marketing else "Calendario"
        if nav_key not in state:
            state[nav_key] = state.get(section_key, default)
        def remember_section():
            state[section_key] = state[nav_key] or state.get(section_key, default)
        section = st.segmented_control(
            "Marketing digital" if marketing else "Sección editorial",
            (("Inicio",) if marketing else ()) + ("Calendario", "Estrategia", "Seguimiento", "Reportes"),
            selection_mode="single", label_visibility="collapsed", on_change=remember_section,
            format_func=lambda value: "Seguimiento con cliente" if value == "Seguimiento" and not marketing else value,
            key=nav_key) or state.get(section_key, default)
    if panel is not None and not client_section:
        section = state.get("editorial_section_" + scope, "Calendario")
    def get_materials():
        nonlocal materials
        if callable(materials):
            materials = materials()
        return materials or ()
    pieces = None
    visits = None
    history = []
    def pieces_for():
        nonlocal pieces
        if pieces is None:
            pieces = repo.pieces(calendar_context=True) if section == "Calendario" else repo.pieces()
        return pieces

    if marketing and section == "Inicio":
        week = week_start(selected or (today if month == today.replace(day=1) else month))
        service_view(repo, scope, pieces_for, week, service_card(repo), expanded=True, month=month,
                     summary_activity=activity, allow_weekly_control=True)
        return None

    if not review_only and panel == "service":
        back_panel(panel_key)
        st.markdown("## Servicio contratado")
        week = week_start(selected or (today if month == today.replace(day=1) else month))
        service_view(repo, scope, pieces_for, week, service_card(repo), expanded=True, month=month)
        return None
    if not review_only and panel is None and client_section != "Estrategia":
        dates = [month]
        if section == "Calendario":
            visits = repo.shoots()
            history = legacy_calendar_rows(legacy().to_dict("records"), pieces_for(), staff=staff) if legacy else []
            dates.extend(as_day(p["scheduled"]) for p in pieces_for()
                         if staff or calendar_status_visible(p["state"], cancelled=p.get("calendar_cancelled")))
            dates.extend(as_day(s[k]) for _, _, s in visits for k in ("start", "end"))
            dates.extend(as_day(r["fecha"]) for r in history)
        with st.container(key="editorial_board_toolbar" if (client_board or (staff_board and section == "Calendario")) else "editorial_toolbar"):
            if section == "Calendario":
                available = calendar_month_options(today, dates)
                month_widget = "editorial_month_pick_" + scope
                # The canonical month key survives option-list reconstruction (month rollover).
                state[month_widget] = month.isoformat()
                def change_month():
                    chosen_month = date.fromisoformat(state.get(month_widget) or month.isoformat())
                    state[month_key] = chosen_month
                    state[week_key] = next(iter(dict(weeks_in_month(chosen_month)))) if (pilot and not staff) or staff_board else None
                    state.pop("agenda_page_" + scope, None)
                month = date.fromisoformat(st.selectbox("Mes", [m.isoformat() for m in available],
                    key=month_widget, format_func=lambda value: month_label(date.fromisoformat(value)),
                    on_change=change_month) or month.isoformat())
            elif section not in ("Reportes", "Seguimiento"):
                st.caption(month_label(month))
            windows = dict(weeks_in_month(month))
            if week_key not in state:
                selected = next((first for first, last in windows.items() if first <= today <= last), None)
                if pilot and not staff and section == "Calendario":
                    upcoming = next((as_day(p["scheduled"]) for p in pieces_for()
                                     if calendar_status_visible(p["state"], cancelled=p.get("calendar_cancelled"))
                                     and as_day(p["scheduled"]) >= today), None)
                    if upcoming:
                        selected = next((first for first, last in windows.items() if first <= upcoming <= last), selected)
                    elif windows:
                        selected = selected or next(iter(windows))
                if staff_board and staff_version_labels and section == "Calendario" and windows:
                    selected = selected or next(iter(windows))
                state[week_key] = selected
            else:
                selected = state[week_key]
            if selected not in windows:
                selected = None
            if section in ("Calendario", "Seguimiento") and client_section != "Seguimiento":
                widget = f"editorial_week_pick_{scope}_{month.isoformat()}"
                state.setdefault(widget, selected.isoformat() if selected else "all")
                def change_week(widget_key=widget):
                    chosen = state.get(widget_key, "all")
                    state[week_key] = None if chosen == "all" else date.fromisoformat(chosen)
                    state.pop("agenda_page_" + scope, None)
                def week_label(value):
                    if value == "all":
                        return "Todo el mes"
                    first = date.fromisoformat(value)
                    if (pilot and not staff) or (staff_board and section == "Calendario"):
                        monday = week_start(first)
                        return "Semana del " + week_heading(monday, monday + timedelta(days=6))
                    return f"{first:%d/%m} al {windows[first]:%d/%m}"
                week_choices = [first.isoformat() for first in windows]
                if client_board and not review_only and week_choices:
                    if state.get(widget) not in week_choices:
                        state[widget] = week_choices[0]
                else:
                    week_choices.insert(0, "all")
                picked = st.selectbox("Semana", week_choices,
                                      key=widget, on_change=change_week, format_func=week_label)
                selected = None if picked in (None, "all") else date.fromisoformat(picked)
                if section == "Seguimiento":
                    st.caption(month_label(month))
            if staff and not marketing:
                open_panel(panel_key, "Servicio contratado", "service")
    start, end = month_bounds(month.strftime("%Y-%m"))
    lo = selected or start
    hi = dict(weeks_in_month(month)).get(selected, end)
    selected_week = week_start(selected) if selected else None
    if ((pilot and not staff) or staff_board) and not review_only and section == "Calendario" and selected_week:
        lo, hi = selected_week, selected_week + timedelta(days=6)
    mode = "Todas" if review_only else "Semana" if selected else "Mes"
    if section == "Reportes":
        history_key = "editorial_report_history_" + scope
        if staff and marketing:
            report_view(repo, sources, default_month=month, embedded=True,
                        history_key=history_key, period_history=historical)
        elif historical and state.get(history_key):
            back_panel(history_key, "Volver a informes mensuales")
            historical()
        else:
            report_view(repo, sources, default_month=month, embedded=staff)
            if historical:
                open_panel(history_key, "Carga de PDF anterior" if staff else "Ver informes anteriores")
        return None
    if section == "Seguimiento":
        if client_section == "Seguimiento":
            st.markdown("## Seguimiento")
            tracking_view(repo, scope, None, False)
            return None
        tracking_view(repo, scope, (lo, hi), bool(selected_week))
        return None
    if section != "Estrategia" and isinstance(panel, tuple) and panel[0] == "piece":
        back_panel(panel_key, "Volver a Aprobaciones" if client_board and review_only else "Volver a la agenda")
        piece = next(iter(repo.pieces(calendar_context=True, piece_id=panel[1])), None)
        if piece and (staff or calendar_status_visible(piece["state"], cancelled=piece.get("calendar_cancelled"))):
            piece_card(repo, piece, staff, None, opened=True, panel_key=panel_key,
                       on_reviewed=reviewed_from_calendar if calendar_return else None)
        return None
    pieces = pieces_for()
    plans = repo.strategies()
    if section == "Estrategia":
        if not staff:
            client_service_summary(repo, activity)
        strategy_view(repo, scope, pieces, selected_week, plans, month)
        return None
    visits = [] if review_only else visits if visits is not None else repo.shoots()
    if not staff and panel == "profile_preview":
        notice = state.pop(notice_key, None)
        if notice:
            st.success(notice)
        back_panel(panel_key, "Volver a la agenda")
        from am_hub_editorial_profile_preview import render_profile
        render_profile(st, repo, scope, lambda token: state.__setitem__(panel_key, ("profile_piece", token)))
        return None
    if not staff and isinstance(panel, tuple) and panel[0] == "profile_piece":
        open_panel(panel_key, "Volver a la vista previa", "profile_preview")
        from am_hub_editorial_profile_preview import profile_groups, profile_token
        piece = next((p for group in profile_groups(repo).values() for p in group
                      if profile_token(p) == panel[1]), None)
        if piece:
            def reviewed_from_profile(target):
                state[panel_key] = "profile_preview"
                state[notice_key] = "Pieza autorizada." if target == "Aprobado" else "Pedido de cambios guardado."
            piece_card(repo, piece, False, plans, opened=True, panel_key=panel_key,
                       on_reviewed=reviewed_from_profile, show_history=False)
        else:
            st.info("Esta versión ya cambió o no está disponible. Volvé a la vista previa.")
        return None
    if panel:
        back_panel(panel_key, "Volver a Aprobaciones" if client_board and review_only else
                   "Cancelar" if panel in ("new_piece", "new_shoot", "batch_piece") else "Volver a la agenda")
        if panel == "new_piece":
            st.markdown("## Nueva pieza")
            piece_editor(repo, day=min(max(today, lo), hi), plans=plans, done=lambda: state.pop(panel_key, None))
        elif panel == "batch_piece" and staff and pilot:
            batch_editor(repo, scope, lambda: state.pop(panel_key, None))
        elif panel == "new_shoot":
            st.markdown("## Nueva jornada")
            shoot_editor(repo, scope, get_materials(), day=min(max(today, lo), hi), done=lambda: state.pop(panel_key, None))
        elif panel == "calendar_options" and staff:
            st.markdown("## Opciones del calendario")
            calendar_options(repo, scope, pieces, lo, hi, today, legacy)
        elif isinstance(panel, tuple):
            kind, ident = panel
            if kind != "piece":
                match = next((item for item in visits if item[0] == ident), None)
                if match:
                    shoot_card(repo, scope, get_materials, *match, opened=True, panel_key=panel_key)
        return None
    if not staff and section == "Calendario":
        open_panel(panel_key, "Vista previa del perfil", "profile_preview")
    if review_only and not client_board:
        st.markdown("## Aprobaciones")
    elif staff:
        weekly_ideas(repo, scope, selected_week, lo, hi, month.strftime("%Y-%m"), attempt, safe_line)
    selection = state.setdefault("editorial_filter_values_" + scope, {"net": [], "format": [], "state": []})
    with st.container(key="editorial_filters"):
        if staff and not review_only:
            open_panel(panel_key, "Nueva pieza", "new_piece", type="primary")
            if pilot:
                open_panel(panel_key, "Cargar varias piezas", "batch_piece")
        with st.popover("Filtros" if not any(selection.values()) else "Filtros · activos"):
            calendar_filters(scope, selection, staff, repo)
    selected_states = selection["state"] if staff else []
    display = [p for p in pieces if calendar_status_visible(p["state"], staff=staff,
                   selected=selected_states, cancelled=p.get("calendar_cancelled"))
               and (mode == "Todas" or lo.isoformat() <= p["scheduled"][:10] <= hi.isoformat())
               and (not selection["net"] or p["channel"] in selection["net"])
               and (not selection["format"] or p["format"] in selection["format"])
               and (not selection["state"] or p["state"] in selection["state"]
                    or (staff and p["state"] == "Borrador"
                        and p.get("internal_review", {}).get("status") in selection["state"]))
               and (not review_only or p["review_open"])]
    if ((pilot and not staff) or staff_board) and mode == "Semana" and not review_only:
        weekly_summary(display, lo, hi, panel_key, staff=staff,
                       show_version=staff_board and staff_version_labels, selected_states=selected_states)
        if not client_board and (visits or history):
            with st.expander("Jornadas e historial"):
                render_agenda(repo, scope, get_materials, (), visits, mode, lo, hi, staff, review_only, plans,
                              panel_key=panel_key, history=history, selection=selection)
    elif client_board and review_only:
        approval_board(display, panel_key)
    else:
        render_agenda(repo, scope, get_materials, display, visits, mode, lo, hi, staff, review_only, plans,
                      panel_key=panel_key, history=history, selection=selection)
    undated = [r for r in history if not as_day(r["fecha"]) and calendar_status_visible(
        r.get("estado"), staff=staff, selected=selected_states)] if not client_board else []
    if undated:
        with st.expander(f"Historial sin fecha válida · {len(undated)}"):
            for row in undated:
                legacy_card(row)
    if not client_board:
        calendar_actions(repo, scope, display, staff, review_only, panel_key)
    return pieces


def batch_editor(repo, scope, done):
    st.markdown("## Cargar varias piezas")
    st.caption("Pegá una fila por pieza. Quedan como borradores; después elegís cuáles compartir para revisión.")
    st.code("Fecha | Red | Formato | Título | Enlace | Hora | Copy | Archivo", language=None)
    st.caption("También sirve copiar columnas desde una planilla. Fecha DD/MM/AAAA o AAAA-MM-DD."
               " Solo los primeros cuatro datos son obligatorios. Sin hora se asigna 10:00 ART provisoria; revisala antes de enviar.")
    generation_key = "editorial_batch_generation_" + scope
    generation = st.session_state.get(generation_key, 0)
    name = f"editorial_batch_{scope}_{generation}"
    raw = st.text_area("Piezas", key=name, max_chars=60000, height=200)
    uploads = st.file_uploader("Piezas privadas (opcional)", type=MEDIA_EXTENSIONS,
                               accept_multiple_files=True, key=name + "_files",
                               help="El nombre debe coincidir con la última columna. Hasta 25 MB por archivo y por lote. " + MOV_GUIDANCE)
    uploaded = {f.name: f for f in uploads}
    preview_key = name + "_preview"
    upload_key = tuple((f.file_id, f.name, f.size) for f in uploads)
    if st.button("Validar y previsualizar", key=name + "_validate"):
        def validate():
            rows = batch_input(raw)
            if len(uploads) != len(uploaded) or set(uploaded) != {r["file"] for r in rows if r["file"]}:
                raise ValueError("Los nombres adjuntos deben coincidir con los indicados; no adjuntes archivos duplicados.")
            if sum(f.size for f in uploads) > MAX_MEDIA:
                raise ValueError("El lote supera 25 MB. Dividilo en dos.")
            for f in uploads:
                checked_media(f.name, f.type, f.getvalue())
            st.session_state[preview_key] = (raw, upload_key, rows)
        attempt(validate, rerun=False)
    prev = st.session_state.get(preview_key)
    if prev and prev[:2] == (raw, upload_key):
        rows = prev[2]
        st.dataframe([{"Fecha y hora": r["scheduled"][:16].replace("T", " "), "Red": r["channel"],
                       "Formato": "Historia" if r["format"] == "Story" else r["format"], "Título": r["title"],
                       "Enlace": "Sí" if r["url"] else "No", "Archivo": r["file"]} for r in rows], hide_index=True)
        label = "Crear 1 borrador" if len(rows) == 1 else f"Crear {len(rows)} borradores"
        if st.button(label, key=name + "_save", type="primary"):
            def commit():
                repo.create_drafts(rows, {f.name: (f.name, f.type, f.getvalue()) for f in uploads})
                st.session_state.pop(preview_key, None)
                st.session_state[generation_key] = generation + 1
                done()
            attempt(commit)


MONTHS_ES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
             "agosto", "septiembre", "octubre", "noviembre", "diciembre")
DAY_SHORT = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")


def week_heading(lo, hi):
    end = f"{hi.day} de {MONTHS_ES[hi.month - 1]}"
    start = str(lo.day) if lo.month == hi.month else f"{lo.day} de {MONTHS_ES[lo.month - 1]}"
    return f"{start} al {end}"


def editorial_board_approved(piece):
    return bool(piece.get("approved") and piece.get("state") in ("Aprobado", "Aprobada con cambios", "Programado", "Publicado"))


def board_piece_html(piece, *, review=False, staff=False, show_version=False):
    network = piece["channel"]
    palette = tuple(NETWORKS).index(network) if network in NETWORKS else tuple(NETWORKS).index("Otro")
    fmt = {"Story": "Historia", "Feed": "Post"}.get(piece["format"], piece["format"])
    info = f"{network} · {fmt}"
    status = (("Programado (interno)" if piece["state"] == "Programado" else piece["state"])
              if staff else client_piece_state(piece["state"]))
    if staff and piece["state"] == "Borrador":
        status = piece.get("internal_review", {}).get("status", status)
    status_class = (" am-board-authorized" if piece["state"] in ("Aprobado", "Aprobada con cambios")
                    else " am-board-sent" if piece["state"] == "Enviado"
                    else " am-board-draft" if status == "Borrador" else "")
    version = ""
    if staff and show_version and piece.get("number"):
        version_label = f'v{piece["number"]} · versión ' + (
            "autorizada" if editorial_board_approved(piece) else "vigente")
        version = f'<span class="am-board-chip">{html.escape(version_label)}</span>'
    return (f'<div class="am-board-card am-board-network-{palette}">'
            f'<span class="am-board-chip">{html.escape(info)}</span>'
            f'<strong>{html.escape(piece["title"])}</strong>'
            f'<span class="am-board-time">{html.escape(piece["scheduled"][11:16])}</span>'
            f'<span class="am-board-review-status{status_class}">{html.escape(status)}</span>{version}</div>'), False


def client_piece_state(state):
    return {"Enviado": "Listo para autorizar", "Aprobado": "Autorizado"}.get(state, state)


def board_style():
    palettes = "\n".join(
        f".am-board-network-{i}{{--board-ink:{ink};--board-tint:{tint};}}"
        for i, (ink, tint) in enumerate(NETWORKS.values())
    )
    st.markdown("<style>" + palettes + '''
    .st-key-editorial_board_toolbar[data-testid="stVerticalBlock"],
    .st-key-editorial_board_toolbar > [data-testid="stVerticalBlock"] {
      display:grid; grid-template-columns:minmax(9rem,12rem) minmax(15rem,23rem); gap:.75rem;
    }
    @media(max-width:650px) {
      .st-key-editorial_board_toolbar[data-testid="stVerticalBlock"],
    .st-key-editorial_board_toolbar > [data-testid="stVerticalBlock"] {grid-template-columns:minmax(0,1fr)}
    }

    .st-key-am_editorial_surface .am-board-card {
      display:grid; gap:.34rem; margin:.22rem 0; padding:.6rem .5rem; border-radius:.6rem;
      background:var(--board-tint); color:#122038; overflow-wrap:anywhere; font-size:.9rem; line-height:1.38;
    }
    .st-key-am_editorial_surface .am-board-chip {
      width:fit-content; max-width:100%; font-size:.73rem; font-weight:660; padding:.16rem .38rem;
      color:var(--board-ink); background:#ffffff9c; border-radius:.38rem;
    }
    .st-key-am_editorial_surface .am-board-time {font-size:.76rem;color:#445572}
    .st-key-am_editorial_surface .am-board-review-status {
      color:#69440c;background:#fef3c7;padding:.15rem .42rem;border-radius:.35rem;width:fit-content;font-size:.78rem
    }
    .st-key-am_editorial_surface .am-board-review-status.am-board-sent {
      color:#174778;background:#dbeafe;
    }
    .st-key-am_editorial_surface .am-board-review-status.am-board-draft {
      color:#76500a;background:#fff1c5;
    }
    .st-key-am_editorial_surface .am-board-review-status.am-board-authorized {
      color:#166534;background:#dcfce7;
    }
    .st-key-am_editorial_surface .am-board-card a {color:#112a4c;text-decoration:underline;font-size:.81rem}
    .st-key-am_editorial_surface .am-board-card a:focus-visible {outline:2px solid #183e7b;outline-offset:2px}
    .st-key-editorial_compact_week [data-testid="stHorizontalBlock"] {gap:0;align-items:stretch}
    .st-key-editorial_compact_week [data-testid="stColumn"] {
      min-width:0; border:1px solid #dce3ee; border-right:0; min-height:13rem; background:#fafbfd;
      border-radius:0; padding:0 .32rem .42rem;
    }
    .st-key-editorial_compact_week [data-testid="stColumn"]:last-child {border-right:1px solid #dce3ee}
    .st-key-editorial_compact_week .am-board-day {
      text-align:center; font-weight:700; font-size:.86rem; color:#13223d;
      padding:.55rem .15rem; margin:0 -.32rem .3rem; background:#eaf0f7;
    }
    @media(max-width:950px) {
      .st-key-editorial_compact_week [data-testid="stHorizontalBlock"] {flex-wrap:wrap!important;gap:.4rem}
      .st-key-editorial_compact_week [data-testid="stColumn"] {
        flex:1 1 30%!important;min-width:30%!important;min-height:8rem;border-right:1px solid #dce3ee;
      }
    }
    @media(max-width:560px) {
      .st-key-editorial_compact_week [data-testid="stColumn"] {flex-basis:100%!important;min-width:100%!important;min-height:0}
      .st-key-editorial_compact_week .am-board-day {text-align:left;padding-inline:.55rem}
    }
    </style>''', unsafe_allow_html=True)


def weekly_summary(pieces, lo, hi, panel_key, *, staff=False, show_version=False, selected_states=()):
    board_style()
    days = day_groups((p for p in pieces if calendar_status_visible(p["state"], staff=staff,
        selected=selected_states, cancelled=p.get("calendar_cancelled"))), lo, hi)
    if not days:
        return
    with st.container(key="editorial_compact_week"):
        for col, (day, day_pieces) in zip(st.columns(len(days)), days):
            with col:
                st.markdown(f'<div class="am-board-day" role="heading" aria-level="3" '
                            f'aria-label="{DAYS[day.weekday()]} {day:%d/%m}">'
                            f'{DAY_SHORT[day.weekday()]} {day.day}</div>', unsafe_allow_html=True)
                if not day_pieces:
                    st.caption("Sin piezas")
                for p in day_pieces:
                    card, _ = board_piece_html(p, staff=staff, show_version=show_version)
                    st.markdown(card, unsafe_allow_html=True)
                    open_panel(panel_key, "Ver detalle", ("piece", p["id"]), help=p["title"])


def approval_board(pieces, panel_key):
    board_style()
    if not pieces:
        st.info("No hay piezas pendientes de aprobación.")
    with st.container(key="editorial_pending_board"):
        for p in pieces:
            with st.container(border=True):
                st.caption(f'Prevista para el {p["scheduled"][8:10]}/{p["scheduled"][5:7]}')
                markup, _ = board_piece_html(p, review=True)
                st.markdown(markup, unsafe_allow_html=True)
                open_panel(panel_key, "Revisar pieza", ("piece", p["id"]), help=p["title"])


def calendar_filters(scope, selection, staff, repo):
    from am_hub_editorial_internal_review import CHANGES, READY, REQUESTED, policy_for
    state = st.session_state
    options = STATES + (REQUESTED, CHANGES, READY) if policy_for(repo) else STATES
    with st.form("editorial_filters_" + scope):
        nets = st.multiselect("Canal", CHANNELS, default=selection["net"])
        forms = st.multiselect("Formato", FORMATS, default=selection["format"])
        states = st.multiselect("Estado", options, default=[v for v in selection["state"] if v in options]) if staff else []
        if staff:
            st.caption("Las piezas canceladas se archivan. Elegí Cancelado para consultar su historial.")
        if st.form_submit_button("Aplicar filtros"):
            state["editorial_filter_values_" + scope] = dict(net=nets, format=forms, state=states)
            st.rerun()
    if any(selection.values()) and st.button("Limpiar filtros"):
        state.pop("editorial_filter_values_" + scope, None)
        st.rerun()


def calendar_actions(repo, scope, display, staff, review_only, panel_key):
    from am_hub_editorial_internal_review import ready_to_share
    candidates = {p["id"]: p for p in display if (ready_to_share(repo, p) if staff else p["review_open"])}
    if candidates:
        token = sha256(repr([(i, p["revision"]) for i, p in candidates.items()]).encode()).hexdigest()[:16]
        with st.popover("Compartir por lote" if staff else "Revisar por lote"):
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
    if staff and not review_only:
        open_panel(panel_key, "Agendar jornada", "new_shoot")
        open_panel(panel_key, "Opciones del calendario", "calendar_options")


def calendar_options(repo, scope, pieces, lo, hi, today, legacy):
    setting_rev, settings = repo.settings()
    with st.form("settings_" + scope):
        days = st.number_input("Anticipación operativa (días)", 0, 60, value=settings["days"])
        contract = st.checkbox("Usar perfil editorial con cuotas", value=settings["contract"])
        start = st.date_input("Fecha de inicio acordada", date.fromisoformat(settings["start"]) if settings["start"] else None)
        if st.form_submit_button("Guardar configuración"):
            attempt(lambda: repo.save_settings(setting_rev, days, contract, start))
    alerts = [p for p in pieces if p["state"] in ("Borrador", "Cambios solicitados") and
              date.fromisoformat(p["scheduled"][:10]) - timedelta(
                  days=lead_days(settings, date.fromisoformat(p["scheduled"][:10]))) <= today]
    if alerts:
        st.markdown("**Piezas que requieren revisión de AM**")
        for p in alerts:
            safe_line(f'{p["title"]} · {p["state"]}')
    stats(repo, pieces, lo, hi, {} if service_card(repo)[1].get("shared") else settings)
    if legacy:
        legacy_key = "staff_legacy_" + scope
        if not st.session_state.get(legacy_key):
            open_panel(legacy_key, "Consultar historial anterior")
            return
        df = legacy()
        available = {str(r["id"]): r for r in df.to_dict("records") if r.get("id")}
        used = {p.get("legacy_id") for p in pieces}
        choices = [ident for ident in available if ident not in used]
        if not choices:
            st.caption("No hay piezas anteriores disponibles para copiar.")
            return
        old_id = st.selectbox("Pieza anterior para copiar", choices, format_func=lambda i: available[i]["tema"] or i)
        old = available[old_id]
        if st.button("Copiar como borrador"):
            def copy():
                try:
                    stamp = datetime.fromisoformat(str(old["fecha"]))
                    if len(str(old["fecha"])) == 10:
                        stamp = stamp.replace(hour=10)
                except ValueError:
                    raise ValueError("La pieza anterior no tiene fecha válida.") from None
                channel_name, format_name = str(old["canal"]).strip().casefold(), str(old["formato"]).strip().casefold()
                channel = "Mailing" if channel_name == "email" else next((c for c in CHANNELS if c.casefold() == channel_name), "Otro")
                fmt = {"post": "Feed", "reels": "Reel", "historia": "Story", "historias": "Story"}.get(
                    format_name, next((f for f in FORMATS if f.casefold() == format_name), "Otro"))
                repo.import_legacy(planned_piece(old["tema"], stamp, channel, fmt, old["copy"], str(old["link_canva"])), old_id)
            attempt(copy)


def render_agenda(repo, scope, materials, display, visits, mode, lo, hi, staff, review_only, visible_plans, panel_key,
                  *, history=(), selection=None):
    selection = selection or {}
    selected_states = selection.get("state", ()) if staff else ()
    agenda = [(p["scheduled"], "piece", p["id"], p["revision"], p) for p in display
              if calendar_status_visible(p["state"], staff=staff, selected=selected_states,
                                         cancelled=p.get("calendar_cancelled"))]
    agenda.extend((max(s["start"], lo.isoformat()+"T00:00") if mode != "Todas" else s["start"],
                   "shoot", ident, rev, s) for ident, rev, s in visits if mode == "Todas" or
                  (s["start"][:10] <= hi.isoformat() and s["end"][:10] >= lo.isoformat()))
    for row in history:
        day = as_day(row["fecha"])
        if day and lo <= day <= hi and calendar_status_visible(
                row.get("estado"), staff=staff, selected=selected_states) and all(
                not selection.get(key) or str(row[field]).strip().casefold() in
                {value.casefold() for value in selection[key]} or
                (key == "state" and is_cancelled(row[field]) and any(is_cancelled(v) for v in selected_states))
                for key, field in (("net", "canal"), ("format", "formato"), ("state", "estado"))):
            agenda.append((day.isoformat(), "legacy", str(row["id"]), 0, row))
    today = now().date().isoformat()
    agenda.sort(key=lambda row: (row[0][:10] < today, row[:3]) if mode != "Mes" else (False, row[:3]))
    if not agenda:
        st.info("No hay piezas para esta vista." if review_only else "No hay piezas ni jornadas para esta vista.")
    limit = 20
    page_key = "agenda_page_" + scope
    pages = max(1, (len(agenda)-1)//limit+1)
    page = min(st.session_state.get(page_key, 1), pages)
    last_day = last_week = None
    for stamp, kind, ident, rev, item in agenda[(page-1)*limit:page*limit]:
        day = date.fromisoformat(stamp[:10])
        if mode == "Mes" and week_start(day) != last_week:
            last_week = week_start(day)
            first, last = max(lo, last_week), min(hi, last_week + timedelta(days=6))
            st.markdown(f"**Semana del {first:%d/%m} al {last:%d/%m}**")
        if day != last_day:
            label = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")[day.weekday()]
            st.markdown(f'<h3 class="am-ed-day">{label} {day:%d/%m}</h3>', unsafe_allow_html=True)
            last_day = day
        if kind == "piece":
            piece_card(repo, item, staff, visible_plans, opened=review_only and len(display) == 1, panel_key=panel_key)
        elif kind == "shoot":
            shoot_card(repo, scope, materials, ident, rev, item, panel_key=panel_key)
        else:
            legacy_card(item)
    if pages > 1:
        st.caption(f"Página {page} de {pages}")
        if page > 1:
            open_panel(page_key, "Anterior", page - 1)
        if page < pages:
            open_panel(page_key, "Siguiente", page + 1)


def legacy_card(item):
    with st.container(border=True):
        card_meta(str(item["canal"]), str(item["estado"]), title=str(item["tema"]))
        st.caption(f'{item["formato"]} · Calendario anterior')
        if item.get("objetivo"):
            safe_line(str(item["objetivo"]))
        if item.get("copy") or item.get("comentario_cliente"):
            with st.expander("Ver copy y comentarios"):
                for field in ("copy", "comentario_cliente"):
                    if item.get(field):
                        safe_line(str(item[field]))
        if item.get("link_canva"):
            try:
                url = valid_url(str(item["link_canva"]))
            except ValueError:
                st.caption("Enlace anterior no disponible.")
            else:
                st.markdown(f'<a href="{html.escape(url, quote=True)}" rel="noopener noreferrer" '
                            'target="_blank">Ver diseño</a>', unsafe_allow_html=True)


def internal_review_panel(repo, piece, key):
    from am_hub_editorial_internal_review import CHANGES, REQUESTED, READY, approve_draft_as_reviewer, decide, policy_for, request, set_brief
    policy = policy_for(repo)
    if not policy or piece["state"] != "Borrador":
        return
    reviewer = policy.can_review(repo.access.name)
    editor = policy.can_edit(repo.access.name)
    if not reviewer and not editor:
        return
    review = piece.get("internal_review", {})
    ident, rev = piece["id"], piece["revision"]
    with st.expander("Briefing y revisión interna", expanded=True):
        st.caption("Solo equipo autorizado. Jazmín no ve el briefing ni los comentarios internos.")
        if piece.get("briefing"):
            safe_line(piece["briefing"])
        if reviewer:
            with st.form(key + "_brief"):
                brief = st.text_area("Briefing para producción", value=piece.get("briefing", ""), max_chars=4000)
                if st.form_submit_button("Guardar briefing"):
                    attempt(lambda: set_brief(repo, ident, rev, brief))
        if review.get("note"):
            safe_line(review["note"])
        if editor and piece.get("briefing") and review.get("status") in (None, CHANGES):
            if (piece["channel"], piece["format"]) == ("Web", "Novedad"):
                st.caption("Cargá el copy y el PDF, enlace HTTPS o creatividad de esta versión.")
            else:
                st.caption("Adjuntá la versión final (PNG, JPG, MP4 o MOV) y el copy si no es una historia.")
            if st.button("Enviar a revisión interna", key=key + "_request"):
                attempt(lambda: request(repo, ident, rev))
        if reviewer and review.get("status") is None:
            st.caption("Revisá el archivo final y el copy. La aprobación interna no comparte la pieza con el cliente.")
            if st.button("Aprobar internamente", key=key + "_approve_draft", type="primary"):
                attempt(lambda: approve_draft_as_reviewer(repo, ident, rev))
        if reviewer and review.get("status") == READY:
            st.caption("Revisión interna aprobada. Podés compartir esta versión con el cliente.")
        if reviewer and review.get("status") == REQUESTED:
            with st.form(key + "_internal_decision"):
                note = st.text_area("Comentario interno (obligatorio si pedís cambios)", max_chars=2000)
                if st.form_submit_button("Aprobar internamente"):
                    attempt(lambda: decide(repo, ident, rev, approve=True, note=note))
                if st.form_submit_button("Pedir cambios internos"):
                    attempt(lambda: decide(repo, ident, rev, approve=False, note=note))


def piece_card(repo, p, staff, plans, opened=False, panel_key=None, on_reviewed=None, show_history=True):
    from am_hub_editorial_internal_review import can_edit_piece, can_handoff, ready_to_share
    state = p["state"]
    key = f'piece_{p["id"]}_{p["number"]}_{p["revision"]}_{staff}'
    with st.container(border=True):
        from am_hub_editorial_piece_detail import card_header, render_content, exact_visible_version
        st.markdown(card_header(p, staff=staff), unsafe_allow_html=True)
        if staff and state == "Borrador":
            from am_hub_editorial_internal_review import policy_for
            if policy_for(repo) and can_edit_piece(repo) and not p.get("internal_review", {}).get("status"):
                st.caption("Pendiente de revisión interna.")
        if staff:
            from am_hub_editorial_publication_source import render as publication_source
            publication_source(repo, p, st, attempt, opened=opened)
        if not opened:
            open_panel(panel_key, "Ver detalle", ("piece", p["id"]))
            return
        edit_key = key + "_edit"
        if staff and can_edit_piece(repo) and st.session_state.get(edit_key):
            back_panel(edit_key, "Cancelar edición")
            st.caption("Una nueva versión cierra la revisión anterior y deja sin efecto su aprobación y programación.")
            piece_editor(repo, p, plans=plans, done=lambda: st.session_state.pop(edit_key, None))
            piece_review_documents(repo, p, key, manage=True)
            return
        if p.get("strategy") and p["strategy"] in (plans if plans is not None else repo.strategies()):
            st.caption("Vinculada a estrategia " + p["strategy"])
        if p.get("published_at"):
            st.caption("Publicación real registrada: " + datetime.fromisoformat(p["published_at"]).strftime("%d/%m/%Y %H:%M"))
        with st.container(key=key+"_detail_content"):
            if not render_content(st, components, repo, p, key):
                return
        action = [(p["id"], p["revision"])]
        if not staff and p["review_open"]:
            st.markdown("#### Autorizar esta versión")
            def decide(target, note=""):
                # Form callbacks run before the next page rerender. Revalidate
                # the current session/tenant when the app supplies that live
                # checker, then the exact current version and existing writer.
                actor_check = getattr(repo, "tracking_actor_check", None)
                if actor_check is not None and not actor_check():
                    raise PermissionError("Tu acceso cambió. Volvé a iniciar sesión.")
                if not exact_visible_version(repo, p):
                    raise ValueError("Esta versión ya cambió. Volvé a abrir la pieza.")
                repo.transition(action, target, note)
                if on_reviewed:
                    on_reviewed(target)
            note_key = key+"_review_note"
            with st.form(key+"_review"):
                st.text_area("Comentario (obligatorio para pedir cambios)", max_chars=2000, key=note_key)
                st.form_submit_button("Autorizar", type="primary",
                                      on_click=lambda: attempt(lambda: decide("Aprobado"), rerun=False))
                st.form_submit_button("Pedir cambios", on_click=lambda: attempt(
                    lambda: decide("Cambios solicitados", st.session_state.get(note_key, "")), rerun=False))
        if not staff:
            piece_review_documents(repo, p, key)
        if staff:
            with st.container(key=key+"_staff_review"):
                internal_review_panel(repo, p, key)
                from am_hub_editorial_external_approval import form as external_approval_form
                external_approval_form(repo, p, st, attempt)
                from am_hub_editorial_changes_closure import form as changes_closure_form
                changes_closure_form(repo, p, st, attempt)
        if staff:
            reference = idea_reference(repo, p["id"])
            if reference:
                with st.expander("Referencia interna de la propuesta"):
                    safe_line(" · ".join(filter(None, (reference["origin"], reference["source_date"],
                                                       reference["jurisdiction"]))))
                    safe_line(reference["angle"])
                    if reference["source"]:
                        st.link_button("Abrir fuente", reference["source"])
        action = [(p["id"], p["revision"])]
        if staff:
            if ready_to_share(repo, p) and (p["channel"], p["format"]) == ("Web", "Novedad") and p.get("review_documents"):
                st.caption("Al compartir para revisión, el cliente también verá los PDF de esta versión revisada.")
            if ready_to_share(repo, p) and st.button("Compartir para revisión", key=key+"_share"):
                attempt(lambda: repo.transition(action, "Enviado"))
            if can_handoff(repo) and state in ("Aprobado", "Aprobada con cambios") and st.button("Marcar programación interna", key=key+"_schedule"):
                attempt(lambda: repo.transition(action, "Programado"))
            if can_handoff(repo) and state in ("Aprobado", "Aprobada con cambios", "Programado"):
                with st.expander("Registrar publicación ya realizada"):
                    with st.form(key+"_published"):
                        day = st.date_input("Fecha real", now().date())
                        hour = st.time_input("Hora real", now().time().replace(second=0, microsecond=0))
                        if st.form_submit_button("Confirmar registro interno"):
                            attempt(lambda: repo.transition(action, "Publicado", published_at=datetime.combine(day, hour, TZ)))
            if state not in ("Publicado", "Cancelado") and can_edit_piece(repo):
                open_panel(edit_key, "Editar")
            if state not in ("Publicado", "Cancelado") and can_handoff(repo):
                cancel_key = key+"_cancel_check"
                if st.session_state.get(cancel_key):
                    if st.button("Confirmar cancelación", key=key+"_cancel"):
                        def cancel_piece():
                            repo.transition(action, "Cancelado")
                            # Return only after a successful, current-version cancellation.
                            # The stored piece and its full history remain available.
                            if panel_key:
                                st.session_state.pop(panel_key, None)
                            st.session_state.pop(cancel_key, None)
                        attempt(cancel_piece)
                    back_panel(cancel_key, "Conservar pieza")
                else:
                    open_panel(cancel_key, "Anular pieza")
        if show_history:
            with st.expander("Historial y versiones"):
                for e in reversed(p["history"]):
                    safe_line(f'{e["at"][:16].replace("T", " ")} · v{e["version"]} · {e["action"]} · {e["actor"]}')
                    if e.get("scheduled_before") and e.get("scheduled_after"):
                        before = datetime.fromisoformat(e["scheduled_before"])
                        after = datetime.fromisoformat(e["scheduled_after"])
                        safe_line(f'Fecha prevista: {before:%d/%m/%Y %H:%M} → {after:%d/%m/%Y %H:%M} (Argentina)')
                    if e.get("external_approval"):
                        external = e["external_approval"]
                        safe_line(f'Visto bueno externo: {external["approved_on"]} · {external["source"]} · registrado por {external["recorded_by"]}')
                        safe_line(external["reference"])
                    if e["note"]:
                        safe_line(e["note"])
                older = {v["number"]: v for v in p["versions"] if v["number"] != p["number"]}
                version = st.selectbox("Ver otra versión", [None, *reversed(older)], key=key+"_history",
                                       format_func=lambda v: f"v{v}" if v else "Seleccionar")
                if version:
                    v = older[version]
                    st.caption(f'{v["title"]} · {v["scheduled"][:16].replace("T", " ")} · {v["channel"]} · {v["format"]}')
                    piece_link(v)
                    old_piece = dict(v, id=p["id"])
                    old_key = key + f"_old{version}"
                    # The historic view already lives inside an expander.
                    preview(repo, old_piece, old_key, show_documents=False)
                    piece_review_documents(repo, old_piece, old_key, collapsible=False)
        if staff:
            piece_review_documents(repo, p, key, manage=True)


def safe_line(line):
    st.markdown('<div style="white-space:pre-wrap;overflow-wrap:anywhere">'
                + html.escape(line) + "</div>", unsafe_allow_html=True)


def service_view(repo, scope, get_pieces, week, service_record, expanded=False, *, month=None, summary_activity=None,
                 allow_weekly_control=False):
    staff = repo.access.role == "staff"
    rev, record = service_record
    if not staff and not record:
        return
    draft = record.get("draft") if staff else None
    shared = record.get("shared") if staff else record
    changed = bool(staff and draft and (
        not shared or any(draft.get(k) != shared.get(k) for k in PUBLIC_FIELDS)))
    suffix = f"service_{scope}"
    label = "Servicio contratado"
    editor_key = "service_work_" + sha256(repr((repo.access.name, repo.client)).encode()).hexdigest() if staff else ""
    saved = staff and st.session_state.pop(editor_key + "_saved", False)
    if saved:
        st.session_state[suffix + "_open"] = True
        st.session_state[suffix + "_edit"] = False
    if not expanded:
        return
    if staff:
        work = st.session_state.get(editor_key)
        editing = st.session_state.get(suffix + "_edit")
        if summary_activity is not None and not editing:
            st.markdown(service_summary_html(summary_activity, shared or draft), unsafe_allow_html=True)
        if saved:
            st.success("Borrador guardado. El cliente todavía no ve estos cambios.")
        pending = bool(work and (work["card"] != work["initial"] or work["row"] is not None))
        if not shared:
            st.caption("Ficha interna. El cliente no la ve hasta que la compartas.")
        elif changed:
            st.caption("Hay cambios de borrador. El cliente sigue viendo la versión compartida.")
        if editing:
            back_panel(suffix + "_edit", "Volver a la ficha")
            service_editor(repo, rev, draft or {}, editor_key)
            return
        open_panel(suffix + "_edit", "Editar ficha", type="primary")
        if allow_weekly_control and can_manage_calendar(repo):
            rev_calendar, active = calendar_pilot(repo)
            with st.expander("Vista semanal y carga múltiple · ajuste privado"):
                st.caption("Activo para esta cuenta." if active else "Desactivado para esta cuenta.")
                st.caption("Solo afecta a Marketing digital de la cuenta seleccionada. No comparte piezas, "
                           "no envía avisos y no cambia el contenido ni los permisos existentes.")
                with st.form(suffix + "_pilot_" + str(rev_calendar)):
                    acknowledge = st.checkbox("Confirmo el cambio para " + repo.client)
                    label_calendar = "Desactivar vista semanal y carga múltiple" if active else "Activar vista semanal y carga múltiple"
                    if st.form_submit_button(label_calendar):
                        if acknowledge:
                            attempt(lambda: configure_calendar(repo, rev_calendar, not active))
                        else:
                            st.error("Confirmá que esta es la cuenta correcta.")

        if pending:
            st.info("Tenés cambios sin guardar. Volvé a abrir el editor para retomarlos.")
        elif changed:
            st.caption("Compartir muestra el borrador guardado. Las notas privadas no se incluyen y no se envían avisos.")
            if st.button("Compartir con el cliente", key=suffix + "_share"):
                attempt(lambda: mutate_service(repo, rev, "share"))
        if shared:
            with st.expander("Visibilidad en el portal"):
                if st.button("Retirar ficha del portal", key=suffix + "_hide"):
                    attempt(lambda: mutate_service(repo, rev, "hide"))
    if staff and shared and changed:
        view = st.radio("Versión de la ficha", ("Compartida", "Borrador interno"), horizontal=True,
                        key=suffix + "_view")
        card = shared if view == "Compartida" else draft
    else:
        card = shared or draft
    if not card:
        return
    if card.get("plan") and summary_activity is None:
        safe_line("Plan: " + card["plan"])
    card_title("Alcance y recursos")
    safe_line(card["description"])
    for field, title in (("included", "Incluye"), ("excluded", "No incluye"), ("notes", "Observaciones")):
        if card.get(field):
            st.markdown(f"**{title}**")
            safe_line(card[field])
    if staff and draft.get("internal"):
        with st.expander("Notas internas"):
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
        month = month or week + timedelta(days=3)
        begin, end = month_bounds(month.strftime("%Y-%m"))
        rows = service_progress(pieces, card["goals"], week, week + timedelta(days=6), ("Semanal",))
        rows += service_progress(pieces, card["goals"], begin, end, ("Mensual",))
        st.caption(f"Semana del {week:%d/%m} · {month_label(month)}")
        with st.expander("Ver cantidades contratadas"):
            for goal in card["goals"]:
                quantity = (f'{goal["target"]} · {goal["mode"]}' if goal["target"] is not None else "Sin meta numérica")
                formats = ", ".join(goal["formats"]) or "Sin formato específico"
                validity = f'Desde {date.fromisoformat(goal["start"]):%d/%m/%Y}'
                if goal["end"]:
                    validity += f' al {date.fromisoformat(goal["end"]):%d/%m/%Y}'
                safe_line(f'{goal["channel"]} · {formats} · {quantity} · {goal["window"]} · {validity}')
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
    bind(st.text_input, card, "plan", "Tipo o nombre del plan (opcional)", "", max_chars=100)
    bind(st.text_area, card, "description", "¿Qué contrató el cliente?", "", max_chars=220,
         placeholder="Ejemplo: Planificación, producción y gestión de contenidos.")
    bind(st.text_area, card, "included", "Qué incluye", "", max_chars=1800,
         placeholder="Escribí los puntos principales del servicio.")
    with st.expander("Exclusiones y observaciones"):
        bind(st.text_area, card, "excluded", "Qué no incluye", "", max_chars=1800)
        bind(st.text_area, card, "notes", "Observaciones para el cliente", "", max_chars=1800)
        bind(st.text_area, card, "internal", "Notas privadas del equipo", "", max_chars=1800,
             help="Nunca se incluyen en la ficha compartida.")

    card_title("2. Metas")
    st.caption("Sin cantidad, la pauta queda como referencia y no cuenta para el cumplimiento.")
    st.markdown("""<style>
    @media(max-width:600px) {
      [class*="st-key-am_goal_row_"] [data-testid="stHorizontalBlock"] {flex-wrap:wrap;gap:.45rem}
      [class*="st-key-am_goal_row_"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        flex:1 1 44% !important; width:auto !important; min-width:0 !important}
    }
    </style>""", unsafe_allow_html=True)
    work.setdefault("goal_keys", list(range(len(card["goals"]))))
    work.setdefault("goal_next", len(work["goal_keys"]))

    def add_goal():
        work["goal_keys"].append(work["goal_next"])
        work["goal_next"] += 1
        card["goals"].append(dict(label="", channel=CHANNELS[0], formats=["Feed"], window=PERIODS[0],
                                  mode=MODES[0], target=None, start=now().date().isoformat(), end="", note=""))

    def remove_goal(index):
        card["goals"].pop(index)
        work["goal_keys"].pop(index)

    for i, (identity, goal) in enumerate(zip(work["goal_keys"], card["goals"])):
        prefix = f'{work["prefix"]}_goal_{identity}'
        def cell(widget, field, label, default, **kwargs):
            return bind(widget, goal, field, label, default, prefix=prefix, **kwargs)
        with st.container(border=True, key=f"am_goal_row_{identity}"):
            if goal.get("label"):
                safe_line(goal["label"])
            network, formats, term, count = st.columns((1.05, 1.65, 1.05, .85))
            with network:
                cell(st.selectbox, "channel", "Canal", CHANNELS[0], options=CHANNELS)
            with formats:
                cell(st.multiselect, "formats", "Formato", [], options=FORMATS)
            with term:
                cell(st.selectbox, "window", "Frecuencia", PERIODS[0], options=PERIODS)
            with count:
                cell(st.number_input, "target", "Cantidad (opcional)", None, value=None,
                     min_value=1, max_value=999, step=1, placeholder="Sin cuota")
            cell(st.text_input, "note", "Pauta o condición", "", max_chars=240,
                 placeholder="Ej.: Replicar Instagram / Día por medio")
            with st.expander(f"Detalles · meta {i+1}"):
                cell(st.selectbox, "mode", "Modalidad", MODES[0], options=MODES[:-1],
                     decode=lambda mode: MODES[0] if mode == "Sin meta" else mode,
                     disabled=goal["target"] is None)
                cell(st.text_input, "label", "Nombre de la pieza (opcional)", "", max_chars=100)
                start, end = st.columns(2)
                for column, field, label in ((start, "start", "Vigente desde"), (end, "end", "Vigente hasta")):
                    with column:
                        cell(st.date_input, field, label, "", decode=lambda d: date.fromisoformat(d) if d else None,
                             encode=lambda d: d.isoformat() if d else "")
                st.button("Quitar meta del borrador", key=prefix+"_remove", on_click=remove_goal, args=(i,))
    st.button("Agregar meta", key=key+"_goals_add", on_click=add_goal, disabled=len(card["goals"]) >= 32)

    card_title("3. Enlaces de marca")
    def edit_link(index):
        work["serial"] += 1
        work["row"] = dict(field="resources", index=index, values=deepcopy(card["resources"][index])
                           if index is not None else dict(label="", kind="Otro recurso", url=""))

    def candidate():
        updated = deepcopy(card)
        for goal in updated["goals"]:
            if goal["target"] is None:
                if not goal["note"].strip() and goal["mode"] != "Sin meta":
                    raise ValueError("Si dejás la cantidad vacía, escribí una pauta o condición.")
                goal["mode"] = "Sin meta"
            elif goal["mode"] == "Sin meta":
                goal["mode"] = MODES[0]
            if not goal["label"].strip():
                goal["label"] = " / ".join(goal["formats"]) or "Referencia"
        if row:
            index, value = row["index"], deepcopy(row["values"])
            if index is None:
                updated["resources"].append(value)
            else:
                updated["resources"][index] = value
        return updated

    for i, item in enumerate(card["resources"]):
        safe_line(item["label"])
        st.button(f"Editar enlace: {item['label']}", key=f"{key}_resources_edit_{i}",
                  disabled=row is not None, on_click=edit_link, args=(i,))
    if not row:
        st.button("Agregar enlace", key=key+"_resources_add", on_click=edit_link, args=(None,))
    else:
        with st.container(border=True):
            v, i = row["values"], row["index"]
            rp = f'{work["prefix"]}_row_{work["serial"]}'
            bind(st.text_input, v, "label", "Nombre del enlace", "", prefix=rp, max_chars=100)
            bind(st.text_input, v, "url", "Enlace HTTPS", "", prefix=rp, max_chars=2048)
            with st.expander("Tipo de recurso (opcional)"):
                bind(st.selectbox, v, "kind", "Tipo de recurso", "Otro recurso", prefix=rp, options=RESOURCE_TYPES)
            if st.button("Listo", key=rp+"_apply"):
                def stage_link():
                    updated = candidate()
                    # Other in-progress goals need not be valid to stage a link.
                    clean = clean_card(dict(updated, description="Validación del enlace", goals=[]))
                    card["resources"] = clean["resources"]
                    work["row"] = None
                    st.rerun()
                attempt(stage_link, rerun=False)
            if st.button("Cancelar edición de esta fila", key=rp+"_cancel"):
                work["row"] = None
                st.rerun()
            if i is not None and st.button("Quitar enlace del borrador", key=rp+"_remove"):
                card["resources"].pop(i)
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
        "Pendiente": ("#fff0c9", "#624100"), "Pendiente de revisión": ("#fff0c9", "#624100"),
        "En curso": ("#e6effa", "#22476b"),
        "En revisión": ("#eee8fa", "#453462"), "Finalizada": ("#e1f2e9", "#17563e"),
        "Borrador": ("#fff1c5", "#76500a"), "Enviado": ("#dbeafe", "#174778"), "Cambios solicitados": ("#fce5e2", "#80271d"),
        "Cancelado": ("#fce5e2", "#80271d"),
        "Aprobada con cambios": ("#e1f2e9", "#17563e"), "Aprobado": ("#e1f2e9", "#17563e"), "Publicado": ("#e1f2e9", "#17563e"),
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


def tracking_view(repo, scope, window, weekly):
    staff = repo.access.role == "staff"
    if staff:
        from am_hub_review_digest import render_digest
        render_digest(st, repo, scope)
    rows = list_tracking(repo)
    people = available_people(repo) if rows or staff else {}
    saved = st.session_state.pop("track_saved_"+scope, None)
    if saved:
        st.session_state["track_new_"+scope] = False
        st.session_state["track_detail_"+scope] = saved
    editing_key = "track_edit_"+scope
    details_key = "track_detail_"+scope
    new_key = "track_new_"+scope
    request_key = "track_content_request_"+scope
    if not staff and st.session_state.get(request_key):
        back_panel(request_key, "Cancelar pedido")
        st.subheader("Pedir contenido")
        st.caption("El equipo revisará tu pedido. La fecha ideal no reserva una fecha de publicación.")
        with st.form(request_key+"_form"):
            title = st.text_input("Tema o título", max_chars=160)
            detail = st.text_area("Detalle (opcional)", max_chars=2000)
            ideal = st.date_input("Fecha ideal (opcional)", value=None)
            url = st.text_input("Enlace HTTPS (opcional)", max_chars=2048)
            upload = st.file_uploader("O adjuntá PDF, JPG o PNG (hasta 12 MB)", type=["pdf", "jpg", "jpeg", "png"])
            if st.form_submit_button("Enviar pedido", type="primary"):
                def submit():
                    if upload and upload.size > MAX_INSUMO:
                        raise ValueError("El adjunto supera los 12 MB.")
                    ident = request_content(repo, title, detail, ideal.isoformat() if ideal else None, url,
                                            (upload.name, upload.getvalue()) if upload else None)
                    st.session_state[request_key] = False
                    st.session_state["track_saved_"+scope] = ident
                    st.session_state["track_content_sent_"+scope] = True
                attempt(submit)
        return
    if st.session_state.pop("track_content_sent_"+scope, False):
        st.success("Pedido recibido. El equipo lo va a revisar.")
    if staff and st.session_state.get(new_key):
        back_panel(new_key, "Cancelar")
        st.markdown("## Nuevo seguimiento")
        tracking_editor(repo, scope, people=people)
        return
    selection = st.session_state.get(editing_key) or st.session_state.get(details_key)
    selected = next((r for r in rows if r["id"] == selection), None)
    if selected:
        key = editing_key if st.session_state.get(editing_key) else details_key
        back_panel(key, "Cancelar edición" if key == editing_key else "Volver al seguimiento")
        tracking_card(repo, scope, selected, staff, people)
        return
    if staff:
        open_panel(new_key, "Nuevo seguimiento", type="primary")
    else:
        open_panel(request_key, "Pedir contenido", type="primary")
    if not rows:
        st.caption("Todavía no hay seguimientos.")
        return
    mode = st.segmented_control("Mostrar seguimientos", ("Todas", "Abiertas", "Esperan insumo", "En revisión", "Cambios solicitados", "Autorizado"),
                                default="Todas", key="track_filter_"+scope,
                                label_visibility="collapsed") or "Todas"
    filtered = (tracking_filter(rows, mode, *window) if window else
                [r for r in rows if tracking_matches(r, mode)])
    groups = tracking_groups(filtered, window if weekly else None)
    incoming = [r for r in filtered if r.get("content_request") and r["state"] == "Pendiente"]
    if incoming:
        ids = {r["id"] for r in incoming}
        groups = [("Pedidos de contenido para revisar", incoming)] + [
            (label, [r for r in entries if r["id"] not in ids]) for label, entries in groups]
        groups = [(label, entries) for label, entries in groups if entries]
    shown = {r["id"] for _, group in groups for r in group}
    just_saved = [r for r in rows if r["id"] == saved and r["id"] not in shown]
    if just_saved:
        groups.insert(0, ("Actualizada fuera de la semana", just_saved))
    if not groups:
        st.caption("No hay seguimientos para este período y filtro.")
    for title, group in groups:
        if title:
            st.markdown(f"**{title}**")
        for row in group:
            tracking_card(repo, scope, row, staff, people)


def tracking_card(repo, scope, row, staff, people):
    item = row["id"]
    key = f"track_{scope}_{item}_{row['revision']}"
    editing_key = "track_edit_"+scope
    details_key = "track_detail_"+scope
    editing = staff and st.session_state.get(editing_key) == item
    answering = not staff and row["owner"] == "Cliente" and row["request_text"] and not row["received"]
    with st.container(border=True):
        date_label, bg, fg = tracking_date(row, now().date())
        name, group = people.get(row.get("responsible"), ("Sin asignar", ""))
        label = f"{group} · {name}" if group else name
        bg_owner, fg_owner = (("#ede9fe", "#4c3574") if group == "Cliente" else
                              ("#e6effa", "#22476b") if group else ("#edf0f4", "#344456"))
        st.markdown(f'<span class="am-ed-chip" style="background:{bg_owner};color:{fg_owner}">{html.escape(label)}</span>',
                    unsafe_allow_html=True)
        proposal = row.get("content_request")
        card_meta("Pedido de contenido" if proposal else "Seguimiento",
                  "Pendiente de revisión" if proposal and row["state"] == "Pendiente" else row["state"], title=row["title"])
        if row["due"] or not proposal:
            st.markdown(f'<span class="am-ed-chip" style="background:{bg};color:{fg}">{html.escape(date_label)}</span>',
                        unsafe_allow_html=True)
        if proposal and proposal.get("week"):
            from am_hub_weekly_requests import week_label
            st.caption("Semana objetivo: " + week_label(proposal["week"]))
            st.caption("Categoría: " + proposal["category"])
            if staff:
                st.caption("Solicitado por: " + proposal["author"])
        elif proposal and proposal["ideal"]:
            st.caption(f'Fecha ideal: {date.fromisoformat(proposal["ideal"]):%d/%m/%Y}')
        if row["progress"] is not None:
            st.caption(f"Avance informado por AM: {row['progress']} %")
        if staff and not row["shared_current"]:
            st.caption("Cambios no compartidos")
        if row["request_text"]:
            st.caption("AM · insumo recibido" if row["received"] else "Insumo pendiente del cliente")
        if editing:
            tracking_editor(repo, scope, row, people)
            return
        if st.session_state.get(details_key) != item:
            if staff:
                open_panel(editing_key, "Editar", item)
            open_panel(details_key, "Aportar insumo" if answering else "Ver detalle", item)
            return
        st.caption(f"Actualizado: {datetime.fromisoformat(row['updated']):%d/%m %H:%M}")
        if proposal and proposal["detail"]:
            safe_line(proposal["detail"])
        if row["step"]:
            safe_line(row["step"])
        if row["request_text"]:
            safe_line("Insumo solicitado: " + row["request_text"])
        resources = row.get("resources", [])
        if resources:
            st.markdown("**Archivos y enlaces**")
            for resource in resources:
                safe_line(resource["label"])
                if staff:
                    st.caption("Incluir al compartir" if resource["client_visible"] else "Solo equipo")
                if resource["url"]:
                    st.link_button("Abrir enlace", resource["url"])
                else:
                    file_key = f"{key}_{resource['id']}"
                    if not st.session_state.get(file_key):
                        open_panel(file_key, "Preparar descarga de " + resource["label"])
                    else:
                        attachment = tracking_resource_asset(repo, item, resource["id"])
                        if attachment:
                            encoded = base64.b64encode(attachment.payload).decode("ascii")
                            components.html(f'<a download="{html.escape(attachment.name, quote=True)}" '
                                            f'href="data:{attachment.mime};base64,{encoded}">Descargar archivo</a>', height=36)
        if staff:
            chosen = [r["label"] for r in resources if r["client_visible"]]
            confirmed = False
            if chosen and not row["shared_current"]:
                st.caption("El cliente verá estos recursos después de compartir:")
                for name in chosen:
                    safe_line("• " + name)
                confirmed = st.checkbox("Confirmo los archivos y enlaces que verá el cliente", key=key+"_visibility")
            if not row["shared_current"] and st.button("Compartir actualización", key=key+"_share",
                                                       disabled=bool(chosen) and not confirmed):
                attempt(lambda: share_tracking(repo, item, row["revision"], confirm_resources=confirmed))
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
        from am_hub_tracking_feedback import render_feedback
        render_feedback(st, repo, row, scope)
        if row["answers"]:
            st.caption("Historial de insumos recibidos")
            for answer in reversed(row["answers"]):
                n = answer["request"]
                safe_line(f'{answer["at"][:16].replace("T", " ")} · {answer["actor"]} · {answer["asked"]}')
                if answer["note"]:
                    safe_line(answer["note"])
                if answer["url"]:
                    st.link_button("Abrir enlace recibido", answer["url"])
                download_key = f"{key}_download_{n}"
                if answer["document"] and not st.session_state.get(download_key):
                    open_panel(download_key, "Preparar descarga privada")
                if answer["document"] and st.session_state.get(download_key):
                    attachment = tracking_asset(repo, item, n)
                    if attachment:
                        encoded = base64.b64encode(attachment.payload).decode("ascii")
                        components.html(f'<a download="{attachment.name}" '
                                        f'href="data:{attachment.mime};base64,{encoded}">Descargar insumo</a>', height=36)


def tracking_editor(repo, scope, row=None, people=None):
    data = row or {}
    people = people or {}
    opts = ["", *sorted(people, key=lambda ident: (people[ident][1] != "Equipo AM", people[ident][0].casefold(), ident))]
    def person_label(ident):
        if not ident:
            return "Sin asignar"
        name, group = people[ident]
        same = [i for i in opts[1:] if people[i] == (name, group)]
        return f"{name} · {group}" + (f" ({same.index(ident)+1})" if len(same) > 1 else "")
    def pick(label, options, key):
        return st.selectbox(label, options, index=options.index(data.get(key, options[0])))
    with st.form(f"tracker_{scope}_{data.get('id')}_{data.get('revision')}"):
        title = st.text_input("Título del seguimiento", value=data.get("title", ""), max_chars=160)
        current = data.get("responsible", "")
        responsible = st.selectbox("Responsable", opts, index=opts.index(current) if current in opts else 0,
                                   format_func=person_label)
        state_options = tuple(s for s in TRACK_STATES if s != "Autorizado")
        edit_state = data.get("draft_state") or data.get("state", "Pendiente")
        state = st.selectbox("Estado del seguimiento", state_options,
                             index=state_options.index(edit_state) if edit_state in state_options else 0)
        due = st.date_input("Vencimiento", value=date.fromisoformat(data["due"]) if data.get("due") else None)
        step = st.text_area("Próximo paso", value=data.get("step", ""), max_chars=500)
        with st.expander("Avance e insumos", expanded=bool(data.get("request_text"))):
            progress = st.number_input("Avance informado (%)", min_value=0, max_value=100, value=data.get("progress"),
                                       step=1, help="Dejalo vacío si no hay un avance medido.")
            request = st.text_area("Insumo a pedir al cliente", value=data.get("request_text", ""), max_chars=1000)
        with st.expander("Archivos y enlaces"):
            st.caption("Los recursos nuevos son privados. Para compartir uno, guardalo, volvé a editar y marcá "
                       "«Incluir al compartir». Los cambios no afectan al portal hasta compartir la actualización.")
            st.caption("Los enlaces externos conservan sus permisos originales.")
            edits = {}
            for resource in data.get("resources", []):
                rid = resource["id"]
                st.caption("Enlace" if resource["url"] else "Archivo privado")
                label = st.text_input("Nombre del recurso", value=resource["label"], max_chars=120, key=rid+"_name")
                url = (st.text_input("Dirección HTTPS", value=resource["url"], max_chars=2048, key=rid+"_url")
                       if resource["url"] else "")
                include = st.checkbox("Incluir al compartir", value=resource["client_visible"], key=rid+"_include")
                remove = st.checkbox("Quitar de la tarjeta", key=rid+"_remove")
                if not remove:
                    edits[rid] = (label, include, url)
            link = st.text_input("Agregar enlace HTTPS", max_chars=2048)
            link_name = st.text_input("Nombre del enlace", max_chars=120)
            upload = st.file_uploader("Agregar archivo privado (PDF, JPG o PNG · hasta 12 MB)",
                                      type=["pdf", "jpg", "jpeg", "png"])
        if st.form_submit_button("Guardar seguimiento"):
            def save():
                additions = []
                if link.strip() or link_name.strip():
                    additions.append((link_name, link, None))
                if upload:
                    if upload.size > MAX_INSUMO:
                        raise ValueError("El adjunto supera los 12 MB.")
                    additions.append((upload.name[:120], "", (upload.name, upload.getvalue())))
                ident = save_tracking(repo, title, state, progress, step, responsible,
                                      due.isoformat() if due else None, request, data.get("id"),
                                      data.get("revision", 0), resource_edits=edits, resource_additions=additions)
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


def client_service_summary(repo, activity=""):
    """Only the existing authorized client snapshot, never the staff draft."""
    if repo.access.role != "cliente":
        return
    shared_service = service_card(repo)[1]
    st.markdown(service_summary_html(activity, shared_service), unsafe_allow_html=True)
    def line(value):
        st.markdown('<div style="overflow-wrap:anywhere;white-space:pre-wrap">' + html.escape(value)
                    + '</div>', unsafe_allow_html=True)
    if shared_service:
        extras = (("description", "Alcance"), ("included", "Incluye"),
                  ("excluded", "No incluye"), ("notes", "Observaciones"))
        if any(shared_service.get(field) for field, _ in extras) or shared_service.get("resources"):
            with st.expander("Detalle del servicio"):
                for field, label in extras:
                    if shared_service.get(field):
                        line(f"{label}: {shared_service[field]}")
                for resource in shared_service.get("resources", []):
                    st.markdown(f'<a href="{html.escape(resource["url"], quote=True)}" '
                                f'rel="noopener noreferrer" target="_blank">{html.escape(resource["label"])}</a>',
                                unsafe_allow_html=True)


def strategy_view(repo, scope, pieces, selected_week, plans, month):
    staff = repo.access.role == "staff"
    period = month.strftime("%Y-%m")
    rev, data = plans.get(period, (0, {}))
    draft = data.get("draft", {}) if staff else data
    edit_key = f"strategy_edit_{scope}_{period}"
    view = st.session_state.get(edit_key)
    st.markdown(f"## Estrategia · {month:%m/%Y}")
    if staff and view == "summary":
        back_panel(edit_key, "Cancelar")
        with st.form(f"strategy_{scope}_{period}_{rev}"):
            fields = {name: st.text_area(label, draft.get(name, ""), max_chars=2000)
                      for name, label in STRATEGY_LABELS.items()}
            if st.form_submit_button("Guardar estrategia", type="primary"):
                def save():
                    repo.save_strategy(period, rev, fields, draft.get("focus", {}))
                    st.session_state.pop(edit_key, None)
                attempt(save)
        return
    if staff and view == "focus" and draft:
        back_panel(edit_key, "Volver")
        lo, hi = month_bounds(period)
        weeks = [d.isoformat() for i in range(6) for d in [week_start(lo)+timedelta(weeks=i)] if d <= hi]
        start = selected_week.isoformat() if selected_week else ""
        week = st.selectbox("Semana", weeks, index=weeks.index(start) if start in weeks else 0, key="focus_week_"+scope+period)
        channel = st.selectbox("Canal del foco", CHANNELS, key="focus_channel_"+scope+period)
        focus = {w: dict(channels) for w, channels in draft.get("focus", {}).items()}
        with st.form(f"focus_{scope}_{period}_{rev}_{week}_{channel}"):
            value = st.text_input("Foco semanal", focus.get(week, {}).get(channel, ""), max_chars=300)
            if st.form_submit_button("Guardar foco", type="primary"):
                channels = focus.setdefault(week, {})
                if value.strip():
                    channels[channel] = value.strip()
                else:
                    channels.pop(channel, None)
                if not channels:
                    focus.pop(week, None)
                attempt(lambda: repo.save_strategy(period, rev, draft, focus))
        return
    if not draft:
        st.caption("Todavía no hay estrategia para este mes." if staff else "Todavía no hay estrategia compartida.")
    else:
        for field, caption in STRATEGY_LABELS.items():
            if draft.get(field) and (staff or field not in ("owners", "inputs")):
                st.markdown(f"**{caption}**")
                safe_line(draft[field])
        for week, channels in sorted(draft.get("focus", {}).items()):
            if selected_week and week != selected_week.isoformat():
                continue
            st.markdown(f"**Foco de la semana del {date.fromisoformat(week):%d/%m}**")
            for channel, value in channels.items():
                safe_line(f"{channel}: {value}")
        linked = [p for p in pieces if p.get("strategy") == period]
        if linked:
            with st.expander("Piezas vinculadas"):
                for p in linked:
                    safe_line(f'{p["scheduled"][:10]} · {p["title"]} · {p["state"]}')
    if staff:
        open_panel(edit_key, "Editar estrategia" if draft else "Crear estrategia", "summary", type="primary")
        if draft:
            open_panel(edit_key, "Editar foco semanal", "focus")
            if data.get("shared_revision") != rev and st.button("Compartir estrategia con el cliente", key="share_"+scope+period):
                attempt(lambda: repo.share_strategy(period, rev))


def shoot_card(repo, scope, materials, ident, rev, s, *, opened=False, panel_key=None):
    staff = repo.access.role == "staff"
    start, end = (datetime.fromisoformat(s[key]) for key in ("start", "end"))
    with st.container(border=True):
        card_meta("Jornada", s["state"], f'{start:%d/%m %H:%M} a {end:%d/%m %H:%M} · {s["mode"]}',
                  title=s["title"])
        if not opened:
            open_panel(panel_key, "Ver jornada", ("shoot", ident))
            return
        edit_key = "edit_shoot_"+scope+ident+str(rev)
        if staff and st.session_state.get(edit_key):
            back_panel(edit_key, "Cancelar edición")
            shoot_editor(repo, scope, materials(), ident, rev, s, done=lambda: st.session_state.pop(edit_key, None))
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
            open_panel(edit_key, "Editar jornada")


def shoot_editor(repo, scope, materials, ident=None, rev=0, shoot=None, day=None, done=lambda: None):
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
            def save():
                repo.save_shoot(rev, fields, ident)
                done()
            attempt(save)


def report_sections(data):
    auto = data["auto"]
    from am_hub_report_history import history_lines
    groups = [("Calendario anterior · evidencia histórica", history_lines(auto))]
    seen = set()
    def collect(group, label, parts):
        key = (group, " ".join(label.split()).casefold(), tuple(part for part in parts if part))
        if key in seen:
            return None
        seen.add(key)
        return " · ".join(s for s in [label, *parts] if s)

    shoots = [collect("Jornadas", s["label"], [s["state"],
              f'Prevista: {s["planned"]}' if s["planned"] else "",
              f'Real: {s["real"]}' if s["real"] else ""])
              for s in auto.get("shoots", [])]
    groups.append(("Jornadas", shoots + [collect("Jornadas", r["label"], [r["state"], r["at"]])
                                         for r in auto.get("recordings", [])]))
    for name, field in (("Campañas", "campaigns"), ("Avances", "milestones")):
        groups.append((name, [collect(name, r["label"], [r["state"], r["at"]]) for r in auto.get(field, [])]))
    groups.append(("Avance del servicio contratado", [service_line(r) for r in auto.get("service_progress", [])]
        or [f"{label}: {done} publicadas de {plan} previstas · {target}."
            for label, plan, done, target in auto.get("contract", [])]))
    groups.append(("Métricas de referencia", [
        f"{label}: {value} · Fuente: informe previo del mismo mes" for label, value in auto.get("metrics", [])]))
    groups.append(("Aportes manuales", [
        f'{r["label"]} · {r["type"]}, {r["state"]} · {r["channel"]} · Fuente: {r["source"]}'
        for r in data["manual"] if r["type"] != "Muestra pública"]))
    groups = [(name, [line for line in lines if line]) for name, lines in groups]
    return [(name, lines) for name, lines in groups if lines]


def report_notes(data):
    auto = data["auto"]
    notes = []
    undated = auto.get("historical_calendar", {}).get("undated", 0)
    if undated:
        notes.append(f"{undated} registro(s) del calendario anterior sin fecha válida no se atribuyeron a este mes.")
    if auto.get("undated_campaigns"):
        notes.append(f'{auto["undated_campaigns"]} campaña(s) sin mes verificable no se computaron.')
    if any("varios informes anteriores" in note for note in auto.get("missing", [])):
        notes.append("No se consolidaron métricas de informes previos múltiples.")
    return notes


def render_pdf(client, period, data, samples=(), *, client_view=False):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.utils import ImageReader
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    out = io.BytesIO()
    styles = getSampleStyleSheet()
    blue = colors.HexColor("#1F4E79")
    styles.add(ParagraphStyle("MainAM", fontName="Helvetica-Bold", fontSize=23, leading=27, textColor=blue))
    styles.add(ParagraphStyle("SectionAM", fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=blue,
                              spaceBefore=12, spaceAfter=5, keepWithNext=True))
    styles.add(ParagraphStyle("TextAM", fontName="Helvetica", fontSize=9.6, leading=13, spaceAfter=4))
    styles.add(ParagraphStyle("NoteAM", parent=styles["TextAM"], fontSize=8.4, leading=11, textColor=colors.HexColor("#475569")))
    styles.add(ParagraphStyle("SubAM", parent=styles["TextAM"], textColor=blue, fontName="Helvetica-Bold",
                              spaceBefore=5, keepWithNext=True))
    styles.add(ParagraphStyle("RightAM", parent=styles["TextAM"], alignment=TA_RIGHT, textColor=blue))
    styles.add(ParagraphStyle("CountAM", parent=styles["TextAM"], alignment=TA_RIGHT))
    styles.add(ParagraphStyle("TableHeadAM", parent=styles["TextAM"], fontName="Helvetica-Bold", textColor=colors.white))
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
    story.append(Paragraph("Resumen del mes", styles["SectionAM"]))
    rows = calendar_rows(data, client=client_view)
    if rows:
        table = Table(
            [[Paragraph(esc(name), styles["TableHeadAM"]) for name in REPORT_COLUMNS]] +
            [[Paragraph(esc(value), styles["CountAM" if i >= 2 else "TextAM"]) for i, value in enumerate(row)]
             for row in rows], colWidths=[115, 98, 90, 95, 97], repeatRows=1, hAlign="LEFT",
        )
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), blue),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F0F5FA"), colors.white]),
            ("LINEBELOW", (0, 0), (-1, -1), .35, colors.HexColor("#CED9E5")),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.extend([table, Spacer(1, 5), Paragraph(
            "Previstas y pendientes se cuentan por fecha de agenda; publicadas, por fecha real registrada.",
            styles["NoteAM"])])
    else:
        story.append(Paragraph("No hay piezas del calendario editorial nuevo computadas para el período. El calendario anterior se informa por separado.", styles["TextAM"]))
    if samples:
        story.append(Paragraph("Muestras del mes", styles["SectionAM"]))
        for row in samples:
            status_line, dates_line = sample_details(row)
            content = [Paragraph(f'<b>{esc(row["title"])}</b>', styles["TextAM"]),
                       Paragraph(esc(status_line), styles["TextAM"])]
            if dates_line:
                content.append(Paragraph(esc(dates_line), styles["NoteAM"]))
            if row.get("url"):
                content.append(Paragraph(f'<link href="{esc(row["url"])}" color="#1F4E79">Abrir pieza o referencia</link>',
                                         styles["TextAM"]))
            if row.get("thumbnail"):
                image, (width, height) = row["thumbnail"]
                scale = min(105 / width, 69 / height)
                content = [Table([[Image(io.BytesIO(image), width=width * scale, height=height * scale), content]],
                                 colWidths=[116, 379], hAlign="LEFT",
                                 style=[("VALIGN", (0, 0), (-1, -1), "TOP")])]
            story.append(KeepTogether([*content, Spacer(1, 9)]))
    groups = report_sections(data)
    if groups:
        story.append(Paragraph("Otros hitos del mes", styles["SectionAM"]))
    for heading, lines in groups:
        story.append(Paragraph(esc(heading), styles["SubAM"]))
        story.extend(Paragraph(esc(line), styles["TextAM"]) for line in lines if line.strip())
    if data["notes"].strip():
        story.append(Paragraph("Lectura del mes y próximos pasos", styles["SectionAM"]))
        story.extend(Paragraph(esc(line), styles["TextAM"]) for line in data["notes"].splitlines() if line.strip())
    notes = report_notes(data)
    if notes:
        story.append(Spacer(1, 7))
        story.append(Paragraph(esc("Nota: " + " ".join(notes)), styles["NoteAM"]))
    SimpleDocTemplate(out, pagesize=A4, leftMargin=44, rightMargin=44, topMargin=44, bottomMargin=44,
                      title="Informe mensual", author="AM Consultora").build(story, onFirstPage=page, onLaterPages=page)
    return out.getvalue()


def show_report(repo, period, data, key):
    client_view = repo.access.role == "cliente"
    st.markdown("**Resumen del mes**")
    rows = calendar_rows(data, client=client_view)
    if rows:
        st.dataframe([dict(zip(REPORT_COLUMNS, row)) for row in rows], hide_index=True, use_container_width=True)
        st.caption("Previstas y pendientes: fecha de agenda. Publicadas: fecha real registrada.")
    else:
        st.caption("No hay piezas del calendario editorial nuevo computadas para el período. El calendario anterior se informa por separado.")
    samples = load_samples(repo, period, data)
    if samples:
        st.markdown("**Muestras del mes**")
        for row in samples:
            status_line, dates_line = sample_details(row)
            safe_line("\n".join(filter(None, (row["title"], status_line, dates_line))))
            if row.get("url"):
                st.link_button("Abrir pieza o referencia", row["url"])
    groups = report_sections(data)
    if groups:
        st.markdown("**Otros hitos del mes**")
    for title, lines in groups:
        st.markdown(f"**{title}**")
        for line in lines:
            safe_line(line)
    if data["notes"].strip():
        st.markdown("**Lectura del mes y próximos pasos**")
        safe_line(data["notes"])
    if report_notes(data):
        st.caption(" ".join(report_notes(data)))
    if not st.session_state.get("prepare_" + key):
        open_panel("prepare_" + key, "Preparar PDF")
    if st.session_state.get("prepare_" + key):
        pdf = render_pdf(getattr(repo, "display_client", repo.client), period, data, load_samples(repo, period, data, thumbnails=True),
                         client_view=client_view)
        # The only recipient is the currently authorized session; don't register a public media URL.
        encoded = base64.b64encode(pdf).decode("ascii")
        components.html(f'<a download="informe-{period}.pdf" href="data:application/pdf;base64,{encoded}">'
                        'Descargar PDF</a>', height=34)


def report_view(repo, sources=None, default_month=None, embedded=False, *, history_key=None,
                period_history=None):
    staff = repo.access.role == "staff"
    st.title("Informes mensuales")
    if not embedded:
        st.caption(getattr(repo, "display_client", repo.client))
    reports = {p: (rev, r) for p, rev, r in repo.reports()}
    # Editorial snapshots are a separate workflow; historical uploads remain untouched.
    if staff and history_key:
        today = now().date()
        choice_key = history_key + "_month_selected"
        widget_key = choice_key + "_widget"
        selected = st.session_state.setdefault(choice_key, default_month or today.replace(day=1))
        options = month_options(today, [selected, *(as_day(p + "-01") for p in reports)])

        def remember_month():
            st.session_state[choice_key] = st.session_state[widget_key]

        chosen = st.selectbox("Mes del informe", options, index=options.index(selected), format_func=month_label,
                              key=widget_key, on_change=remember_month)
        period = chosen.strftime("%Y-%m")
        st.caption(f"Período del informe: {chosen:%m/%Y}")
        if period_history and st.session_state.get(history_key):
            back_panel(history_key, "Volver a informes mensuales")
            period_history(period)
            return
        if period_history:
            open_panel(history_key, "Carga de PDF anterior")
    elif embedded and default_month:
        period = default_month.strftime("%Y-%m")
        st.caption(f"Período: {default_month:%m/%Y}. Para cambiar el mes, elegí una semana de ese mes.")
        if not staff and period not in reports:
            st.info("Todavía no hay informes mensuales compartidos.")
            return
    elif staff:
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
        feedback_key = f"report_feedback_{repo.client}_{period}"
        feedback = st.session_state.pop(feedback_key, None)
        if feedback:
            st.error(feedback)

        def generate():
            cols = sources(period)
            saved_periods = [{"mes": p} for p, (_, r) in reports.items() if r["closed"]]
            cols["previous"].extend(saved_periods)
            pieces = repo.pieces()
            card = service_card(repo)[1]["shared"]
            snapshot = report_snapshot(period, pieces, {} if card else repo.settings()[1], shoots=repo.shoots(), **cols)
            snapshot["samples"] = calendar_samples(pieces, period)
            start, end = month_bounds(period)
            snapshot["calendar_shared"] = quota_rows([p for p in pieces if p.get("shared")], start, end, {})
            if card:
                snapshot["service_progress"] = service_progress(
                    [p for p in pieces if p.get("shared")], card["goals"], start, end)
            repo.save_report(period, rev, "regenerate", auto=snapshot)

        def generate_from_selection():
            try:
                generate()
            except (ValueError, PermissionError) as exc:
                st.session_state[feedback_key] = str(exc)
            except SQLAlchemyError as exc:
                LOG.warning("Report generation failure: %s", type(exc).__name__)
                st.session_state[feedback_key] = "No se pudo generar el borrador."

        st.button("Regenerar datos automáticos" if record["draft"] else "Generar borrador", key="generate_"+key,
                  on_click=generate_from_selection)
        draft = record["draft"]
        if draft:
            manual = draft["manual"]
            notes_key = "notes_"+key
            saved_key = f"report_saved_{repo.client}_{period}"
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
                    st.session_state[feedback_key] = str(exc)
                except SQLAlchemyError as exc:
                    LOG.warning("Report storage failure: %s", type(exc).__name__)
                    st.session_state[feedback_key] = "No se pudo actualizar el informe."

            with st.form("draft_"+key):
                st.text_area("Lectura del mes y próximos pasos", draft["notes"], max_chars=10000, key=notes_key)
                st.form_submit_button("Guardar edición", on_click=mutate_report, args=("edit",))
            st.caption("Guardá los cambios antes de cerrar. Se cierra el último borrador guardado y el cliente no lo verá hasta que lo compartas.")
            confirm_close = st.checkbox("Confirmar cierre interno", key="confirm_close_"+key)
            st.button("Cerrar versión guardada", key="close_saved_"+key, disabled=not confirm_close,
                      on_click=mutate_report, args=("close",))
            with st.expander("Hitos, campañas, jornadas y métricas manuales"):
                idx = st.selectbox("Registro manual", [None, *[i for i, r in enumerate(manual) if r["type"] != "Muestra pública"]], key="entry_"+key,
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
            with st.expander("Muestras manuales · enlaces públicos"):
                st.caption("Agregá únicamente enlaces que ya sean públicos. AM Hub no abre el enlace ni modifica sus permisos.")
                indexes = [i for i, row in enumerate(manual) if row["type"] == "Muestra pública"]
                idx = st.selectbox("Muestra manual", [None, *indexes], key="sample_select_"+key,
                                   format_func=lambda i: "Agregar muestra" if i is None else manual[i]["label"])
                item = manual[idx] if idx is not None else {}
                with st.form(f"manual_sample_{key}_{idx}"):
                    title = st.text_input("Nombre de la muestra", item.get("label", ""), max_chars=160)
                    red = st.selectbox("Red", CHANNELS, index=CHANNELS.index(item.get("red", CHANNELS[0])))
                    fmt = st.selectbox("Formato", FORMATS, index=FORMATS.index(item.get("format", FORMATS[0])))
                    first, last = month_bounds(period)
                    day = st.date_input("Fecha de referencia", date.fromisoformat(item["day"]) if item else first,
                                        min_value=first, max_value=last)
                    url = st.text_input("Enlace público HTTPS", item.get("url", ""), max_chars=2048)
                    public = st.checkbox("Confirmo que el enlace ya es público", value=bool(item))
                    if st.form_submit_button("Guardar muestra"):
                        def save_sample():
                            if not public:
                                raise ValueError("Confirmá que el enlace ya es público.")
                            value = manual_sample(period, title, red, fmt, day, url)
                            rows = list(manual)
                            if idx is None:
                                if len(indexes) >= SAMPLE_LIMIT:
                                    raise ValueError("El informe admite hasta seis enlaces manuales.")
                                rows.append(value)
                            else:
                                rows[idx] = value
                            repo.save_report(period, rev, "edit", notes=draft["notes"], manual=rows)
                        attempt(save_sample)
                    if idx is not None and st.form_submit_button("Quitar muestra"):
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
