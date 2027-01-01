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

    from am_hub_editorial_link_swap import enabled, prepare, apply
    pair=(tuple(sorted(task_ids)),tuple(sorted(piece_ids)))
    last=st.session_state.get("_editorial_link_swap_completed")
    if last==pair:
        st.success("Los dos vínculos se corrigieron. Volvé a consultar las referencias; no se alteraron las versiones ni aprobaciones.")
        return
    if last:
        st.session_state.pop("_editorial_link_swap_completed",None)
    if len(task_ids)==len(piece_ids)==2:
        if not enabled():
            st.caption("Corrección de vínculos deshabilitada. El diagnóstico sigue siendo solo lectura.")
            return
        if not st.toggle("Preparar intercambio de los dos vínculos",key="editorial_link_swap_prepare"):
            return
        try:
            preview=prepare(repo,task_ids,piece_ids,role=role,username=username)
        except Exception:
            st.warning("El intercambio no cumple los controles de identidad y estado. No se realizó ningún cambio.")
            return
        st.dataframe(list(preview.rows),hide_index=True,use_container_width=True)
        st.caption("Solo se intercambian los dos vínculos internos. Las tareas finalizadas, versiones enviadas, archivos, textos, fechas y aprobaciones permanecen iguales.")
        with st.form("editorial_link_swap_"+preview.revision):
            confirmed=st.checkbox("Confirmo exactamente este intercambio de los dos vínculos mostrados.")
            submitted=st.form_submit_button("Intercambiar los dos vínculos")
        if submitted and confirmed:
            try:
                apply(repo,task_ids,piece_ids,role=role,username=username,expected=preview.revision,confirmed=True)
            except Exception:
                st.warning("No se corrigió el par. Revisá las referencias y repetí la confirmación.")
            else:
                st.session_state["_editorial_link_swap_completed"]=pair
                st.rerun()
