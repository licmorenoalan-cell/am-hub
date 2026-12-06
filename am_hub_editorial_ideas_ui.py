"""Inline staff-only view for weekly proposals."""
import json
from html import escape
from datetime import date, datetime, time, timedelta

import streamlit as st

from am_hub_editorial import CHANNELS, FORMATS, TZ, now
from am_hub_editorial_ideas import (
    change_ideas, idea_context, idea_rows, official_required, parse_idea_batch, save_idea_context,
)


def fields(data):
    title = st.text_input("Título", value=data.get("title", ""), max_chars=160)
    angle = st.text_input("Ángulo práctico", value=data.get("angle", ""), max_chars=300)
    copy = st.text_area("Bajada", value=data.get("copy", ""), max_chars=2000)
    channel = st.selectbox("Red", CHANNELS, index=CHANNELS.index(data.get("channel", CHANNELS[0])))
    fmt = st.selectbox("Formato", FORMATS, index=FORMATS.index(data.get("format", FORMATS[0])))
    source = st.text_input("Fuente HTTPS", value=data.get("source", ""), max_chars=2048)
    raw_date = data.get("source_date")
    source_date = st.date_input("Fecha de la fuente", value=date.fromisoformat(raw_date) if raw_date else None,
                                max_value=now().date())
    jurisdiction = st.text_input("Jurisdicción (si aplica)", value=data.get("jurisdiction", ""), max_chars=120)
    return dict(title=title, angle=angle, copy=copy, channel=channel, format=fmt, source=source,
                source_date=source_date.isoformat() if source_date else "", jurisdiction=jurisdiction)


def weekly_ideas(repo, scope, monday, lo, hi, month, attempt, safe_line):
    if repo.access.role != "staff":
        return
    with st.expander("Propuestas IA · internas"):
        if monday is None:
            st.caption("Elegí una semana para ver o cargar propuestas.")
            return
        week = monday.isoformat()
        profile_rev, context = idea_context(repo, month)
        rev, rows = idea_rows(repo, week)
        key = f"ideas_{scope}_{week}"
        official = official_required(repo, context)
        st.caption(f"Semana del {lo:%d/%m} al {hi:%d/%m} · No se comparte ni publica automáticamente.")
        missing = [label for field, label in (
            ("sector", "Rubro"), ("audience", "Público"), ("pillars", "Pilares"), ("networks", "Redes prioritarias")
        ) if not context.get(field)]
        if missing:
            st.caption("Contexto por completar: " + ", ".join(missing) + ".")
        if official:
            st.caption("Fiscal y societario: fuentes oficiales argentinas y revisión profesional obligatoria.")
        mode = st.selectbox("Acción", ("Ver propuestas", "Agregar propuesta", "Importar lote IA", "Editar contexto"),
                            key=key+"_mode")
        if mode == "Editar contexto":
            with st.form(key+"_context_"+str(profile_rev)):
                config = {fk: st.text_input(label, value=context.get(fk, ""), max_chars=limit)
                          for fk, label, limit in (("sector", "Rubro", 120), ("audience", "Público", 500),
                                                   ("pillars", "Pilares", 500))}
                config["networks"] = st.multiselect("Redes prioritarias", CHANNELS, context.get("networks", []))
                config["official"] = st.checkbox("Exigir fuentes oficiales y revisión profesional",
                                                 value=official, disabled=official_required(repo, {}))
                if st.form_submit_button("Guardar contexto"):
                    attempt(lambda: save_idea_context(repo, profile_rev, config))
        elif mode == "Agregar propuesta":
            with st.form(key+"_new_"+str(rev)):
                origin = st.selectbox("Origen", ("Manual", "Pedido del cliente", "IA") if not missing else
                                      ("Manual", "Pedido del cliente"))
                item = fields({"channel": (context.get("networks") or CHANNELS)[0]})
                if st.form_submit_button("Guardar propuesta"):
                    attempt(lambda: change_ideas(repo, week, rev, "add", origin=origin, additions=(item,)))
        elif mode == "Importar lote IA":
            st.caption("Pegá entre 1 y 3 ideas revisadas a partir de información pública. No pegues datos de clientes.")
            with st.popover("Ver ejemplo de formato"):
                st.code(json.dumps([dict(title="Título", angle="Ángulo práctico", copy="Bajada editable",
                                         source="https://www.argentina.gob.ar/", source_date=now().date().isoformat(),
                                         jurisdiction="Nación", channel="Instagram", format="Carrusel")],
                                   ensure_ascii=False, indent=2), language="json")
            with st.form(key+"_batch_"+str(rev)):
                raw = st.text_area("Lote JSON", max_chars=18000)
                if st.form_submit_button("Importar propuestas", disabled=bool(missing)):
                    attempt(lambda: change_ideas(repo, week, rev, "add", origin="IA", additions=parse_idea_batch(raw)))
        else:
            pending = [r for r in rows if r["state"] == "Pendiente"]
            if not pending:
                st.caption("No hay propuestas pendientes para esta semana.")
            if len(rows) != len(pending):
                st.caption(f"Procesadas o descartadas: {len(rows) - len(pending)}.")
            for row in pending:
                with st.container(border=True):
                    safe_line(row["title"])
                    st.caption(f'{row["origin"]} · {row["channel"]} · {row["format"]}')
                    safe_line(row["angle"])
                    safe_line(row["copy"])
                    if row["source"]:
                        st.markdown(f'<a href="{escape(row["source"], quote=True)}" target="_blank" '
                                    'rel="noopener noreferrer">Abrir fuente</a>', unsafe_allow_html=True)
                        safe_line(" · ".join(filter(None, (row["source_date"], row["jurisdiction"]))))
                    rid = row["id"]
                    control = st.selectbox("Gestionar propuesta", ("Elegir acción", "Editar", "Pasar al calendario",
                                                                  "Descartar"), key=key+"_"+rid+str(rev))
                    if control == "Editar":
                        with st.form(key+"_edit_"+rid+str(rev)):
                            change = fields(row)
                            if st.form_submit_button("Guardar cambios"):
                                attempt(lambda: change_ideas(repo, week, rev, "edit", ident=rid, changes=change))
                    elif control == "Pasar al calendario":
                        with st.form(key+"_convert_"+rid+str(rev)):
                            channel = st.selectbox("Red de la pieza", CHANNELS, index=CHANNELS.index(row["channel"]))
                            fmt = st.selectbox("Formato de la pieza", FORMATS, index=FORMATS.index(row["format"]))
                            day = st.date_input("Fecha de la pieza", value=min(max(now().date(), lo), hi),
                                                min_value=lo, max_value=hi)
                            hour = st.time_input("Hora", time(10))
                            reviewed = st.checkbox("Confirmo la revisión profesional" if official else
                                                   "Revisé la fuente y el contenido") if official or row["origin"] == "IA" else False
                            if st.form_submit_button("Crear borrador privado"):
                                attempt(lambda: change_ideas(repo, week, rev, "convert", ident=rid,
                                    changes={"channel": channel, "format": fmt},
                                    scheduled=datetime.combine(day, hour, TZ), reviewed=reviewed))
                    elif control == "Descartar":
                        if st.button("Confirmar descarte", key=key+"_discard_"+rid):
                            attempt(lambda: change_ideas(repo, week, rev, "discard", ident=rid))
