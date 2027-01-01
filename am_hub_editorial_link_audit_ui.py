"""Optional explicit diagnostic, never shown in the client portal."""
from am_hub_editorial_link_audit import _allowed, audit
from am_hub_editorial_task_link import CREATIVE_CATEGORIES, _web_task, piece_from_reference


def render(st,repo,rows):
    role,username=st.session_state.get("role"),st.session_state.get("username")
    if not (_allowed(repo,role,username) and st.session_state.get("auth") is True
            and st.session_state.get("logged_in") is True):
        return
    st.caption("Solo lectura. Compara las referencias guardadas y detecta ocupación o duplicados. No corrige vínculos.")
    tasks={r["id"]:r for r in rows if r.get("id") and r.get("cliente")==repo.client
           and (piece_from_reference(r.get("id_externo")) or _web_task(r) or
                " ".join(str(r.get("categoria") or "").split()).casefold() in CREATIVE_CATEGORIES)}
    pieces={p["id"]:p for p in repo.pieces()}
    task_ids=st.multiselect("Tareas exactas (hasta dos)",tuple(tasks),
        format_func=lambda ident:f'{tasks[ident]["tarea"]} · {tasks[ident].get("fecha_limite","")} · {ident}',
        max_selections=2,key="link_audit_tasks")
    piece_ids=st.multiselect("Piezas exactas (hasta dos)",tuple(pieces),
        format_func=lambda ident:f'{pieces[ident]["title"]} · {pieces[ident]["channel"]}/{pieces[ident]["format"]} · {pieces[ident]["scheduled"][:10]} · {ident}',
        max_selections=2,key="link_audit_pieces")
    if st.button("Verificar referencias sin cambios",disabled=not task_ids or not piece_ids,key="link_audit_run"):
        try:
            task_rows,piece_rows=audit(repo,task_ids,piece_ids,role=role,username=username)
        except Exception:
            st.warning("No se pudo verificar el inventario exacto. No se realizaron cambios.")
            return
        st.dataframe(task_rows,hide_index=True,use_container_width=True)
        st.dataframe(piece_rows,hide_index=True,use_container_width=True)
