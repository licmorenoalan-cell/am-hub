"""Compact, read-only rendering of the already-shared editorial service."""
from html import escape


def service_summary_html(activity, shared, checked=True):
    shared = shared or {}
    esc = lambda value: escape(str(value or ""))
    heading = esc(shared.get("plan")) or "Ficha del servicio"
    subtitle = (f'<p class="am-svc-activity">Actividad principal: {esc(activity)}</p>' if activity
                else '<p class="am-svc-activity">Actividad principal no informada.</p>')
    groups = {}
    for goal in shared.get("goals", []):
        groups.setdefault(goal["channel"], []).append(goal)
    bodies, notes = [], []
    for channel, goals in groups.items():
        rows = []
        for i, goal in enumerate(goals):
            label = esc(goal.get("label") or ", ".join(goal.get("formats", [])) or "Contenido")
            qty, mode = goal.get("target"), goal.get("mode")
            interval = {"Semanal": "por semana", "Mensual": "por mes"}.get(goal.get("window"), "")
            note = str(goal.get("note", "")).strip()
            if qty is None:
                freq = "Orientativa" if goal.get("formats") else "Sin cuota propia"
            else:
                freq = f'{"Hasta " if mode=="Hasta" else ""}<strong>{esc(qty)}</strong> {interval}'
                if mode == "Condicional":
                    freq += " *"
            if note and (qty is None or mode == "Condicional"):
                marker = "* " if mode == "Condicional" else ""
                # Notes are already shared fields and rendered as plain text.
                notes.append(f'{marker}{esc(channel)}: {esc(note)}')
            tag = (f'<th scope="rowgroup" rowspan="{len(goals)}"><span>{esc(channel)}</span></th>' if i == 0 else "")
            rows.append(f"<tr>{tag}<td>{label}</td><td>{freq}</td></tr>")
        bodies.append("<tbody>" + "".join(rows) + "</tbody>")
    if not bodies:
        empty = ("Todavía no hay cantidades contratadas compartidas." if checked
                 else "No pudimos consultar las cantidades contratadas.")
        content = f'<p class="am-svc-empty">{empty}</p>'
    else:
        content = ('<table aria-label="Contenido contratado"><colgroup><col><col><col></colgroup>'
                   '<thead><tr><th scope="col">Canal</th><th scope="col">Pieza</th>'
                   '<th scope="col">Frecuencia</th></tr></thead>' + "".join(bodies) + "</table>")
    footer = ('<p class="am-svc-note">' + " · ".join(dict.fromkeys(notes)) + "</p>") if notes else ""
    return f"""<style>
    .am-svc {{margin:0 0 .45rem; padding:.8rem .95rem; border:1px solid #d8e3ed; border-radius:14px;
      background:#fff; color:#233952; box-shadow:0 2px 8px #193c5d0c}}
    .am-svc h2 {{color:#21476e; font-size:1.12rem; padding:0; margin:0; line-height:1.3}}
    .am-svc p {{margin:0; padding:0}}
    .am-svc .am-svc-activity {{font-size:.84rem;color:#485d72; margin:.17rem 0 .62rem}}
    .am-svc table {{table-layout:fixed; border-collapse:collapse; width:100%; margin:0; border:0; font-size:.86rem}}
    .am-svc col:first-child {{width:24%}} .am-svc col:last-child {{width:27%}}
    .am-svc table th,.am-svc table td {{padding:.34rem .46rem; text-align:left; vertical-align:top;
      overflow-wrap:anywhere; border:0; border-bottom:1px solid #e7eef5; line-height:1.35}}
    .am-svc thead th {{background:#edf4fb;color:#294b6d; font-size:.77rem}}
    .am-svc tbody th {{background:#f9fbfd;color:#294b6d}}
    .am-svc td strong {{color:#173e67;font-size:1.04em}}
    .am-svc .am-svc-note,.am-svc .am-svc-empty {{font-size:.75rem;color:#485d72;margin-top:.46rem;line-height:1.4}}
    @media(max-width:600px) {{
      .am-svc {{padding:.65rem; border-radius:12px}}
      .am-svc table {{font-size:.76rem}}
      .am-svc table th,.am-svc table td {{padding:.32rem .29rem}}
      .am-svc col:first-child {{width:25%}} .am-svc col:last-child {{width:29%}}
    }}
    </style><section class="am-svc" aria-label="Ficha del servicio"><h2>{heading}</h2>{subtitle}{content}{footer}</section>"""
