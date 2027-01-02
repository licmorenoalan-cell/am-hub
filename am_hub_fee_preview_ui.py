"""Admin-only dry-run in existing Cuenta corriente; no writes or lasting config."""
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
import pandas as pd

from am_hub_fee_planner import Terms, InvoiceCheck, preview_batch
from am_hub_fee_ipc import fetch_report, IPCUnavailable

ART=ZoneInfo("America/Argentina/Buenos_Aires")
_KEYS=("fee_preview_period","fee_preview_terms","fee_preview_checks","fee_preview_ipc")
_ACTOR="_fee_preview_actor"
_PERIOD="_fee_preview_selected_period"

def _clear(state,include_period=False):
    for k in _KEYS if include_period else _KEYS[1:]:
        state.pop(k,None)
    state.pop(_PERIOD,None)

def _text(v):
    return v if isinstance(v,str) else ""

def _flag(v):
    return isinstance(v,bool) and v

def _lag(v):
    return {"0":0,"1":1,"2":2}.get(_text(v),-1)

def render(st, *, clients, load_current, active_admin):
    state=st.session_state
    actor=state.get("username")
    try:
        ok=(state.get("role")=="admin_general" and state.get("auth") is True
            and state.get("logged_in") is True and bool(actor) and active_admin(actor) is True)
    except Exception:ok=False
    if not ok:
        _clear(state,True);state.pop(_ACTOR,None);return
    if state.get(_ACTOR)!=actor:
        _clear(state,True);state[_ACTOR]=actor
    with st.expander("Previsión mensual de honorarios (sin emitir)",expanded=False):
        st.caption("Vista previa solamente. Los abonos, fechas, condiciones y consultas deben estar revisados; no se arrastran valores de meses anteriores sin confirmar. No genera factura, correo, tarjeta ni movimiento. No guarda los acuerdos entre sesiones.")
        today=datetime.now(ART).date()
        last=date(today.year-(today.month==1),12 if today.month==1 else today.month-1,1)
        selected=st.date_input("Mes de servicio (no fecha de factura)",value=last,key=_KEYS[0])
        if type(selected) is not date:return
        period=selected.strftime("%Y-%m")
        if state.get(_PERIOD)!=period:
            _clear(state);state[_PERIOD]=period
        names=sorted({r.get("cliente") for r in clients if isinstance(r.get("cliente"),str) and r.get("cliente").strip()})
        if not names:
            st.info("No hay clientes en el maestro.");return
        if len(names)>250:
            st.warning("Inventario superior al límite de revisión; no se prepara un lote parcial.");return
        terms_df=pd.DataFrame([dict(cliente=n,importe="",moneda="",inicio_facturable="",mes_base="",ajuste="",
                                   primer_ajuste="",rezago="",redondeo="",primer_mes_completo=False,
                                   acuerdo_revisado=False,referencia="",abono_activo=False,fin_facturable="") for n in names])
        checks_df=pd.DataFrame([dict(cliente=n,consulta_actual=False,estado="",referencia="",comprobante="") for n in names])
        with st.form("fee_preview_form"):
            st.markdown("**1. Acuerdos vigentes revisados**")
            st.caption("Meses AAAA-MM; importe decimal con punto. Fin vacío solo si el acuerdo es indefinido. Fijo: rezago 0, sin primer ajuste. IPC compuesto trimestral sin piso/tope, incluye bajas: primer ajuste = mes base + 3; rezago contractual 1 o 2 meses; redondeo explícito a centavo o peso. Un primer mes parcial exige confirmar importe completo.")
            typed=st.data_editor(terms_df,key=_KEYS[1],num_rows="fixed",disabled=["cliente"],hide_index=True,
                column_config={
                  "moneda":st.column_config.SelectboxColumn("Moneda",options=["","ARS","USD"]),
                  "ajuste":st.column_config.SelectboxColumn("Ajuste",options=["","FIJO","IPC_TRIMESTRAL_COMPUESTO"]),
                  "rezago":st.column_config.SelectboxColumn("Rezago",options=["","0","1","2"]),
                  "redondeo":st.column_config.SelectboxColumn("Redondeo",options=["","CENTAVO","PESO"]),
                })
            st.markdown("**2. Consulta de comprobantes propios del mes**")
            st.caption("La consulta declarada no autentica ARCA. Para Emitida/NC se requiere referencia exacta del comprobante. Un registro existente de cuenta corriente bloquea una nueva emisión hasta conciliación.")
            checked=st.data_editor(checks_df,key=_KEYS[2],num_rows="fixed",disabled=["cliente"],hide_index=True,
                column_config={"estado":st.column_config.SelectboxColumn("Estado",options=["","NO_EMITIDA","EMITIDA","NC"])})
            urls=st.text_area("Informes oficiales INDEC de los meses requeridos (un enlace PDF por línea)",key=_KEYS[3],max_chars=2400)
            submit=st.form_submit_button("Previsualizar lote",type="primary")
        if not submit:return
        if active_admin(actor) is not True:return
        terms=[Terms(_text(r["cliente"]),_text(r["inicio_facturable"]),_text(r["mes_base"]),_text(r["importe"]),
                     _text(r["moneda"]),_text(r["ajuste"]),_text(r["primer_ajuste"]),_lag(r["rezago"]),
                     _text(r["redondeo"]),_flag(r["primer_mes_completo"]),_flag(r["acuerdo_revisado"]),
                     _text(r["referencia"]),_flag(r["abono_activo"]),_text(r["fin_facturable"])) for r in typed.to_dict("records")]
        checks=[InvoiceCheck(_text(r["cliente"]),period,_text(r["estado"]),today,
                             _text(r["referencia"]),_text(r["comprobante"]))
                for r in checked.to_dict("records") if _flag(r["consulta_actual"])]
        refs=[x.strip() for x in urls.splitlines() if x.strip()]
        ipc=[]
        if len(refs)>12 or len(set(refs))!=len(refs):
            st.warning("Fuentes IPC duplicadas o exceso de informes; no se usará ningún índice.")
        else:
            for ref in refs:
                try:ipc.append(fetch_report(ref,today))
                except IPCUnavailable:st.warning("Un informe IPC no pudo verificarse; el ajuste correspondiente queda bloqueado.")
        if active_admin(actor) is not True or state.get("username")!=actor or state.get("role")!="admin_general":return
        try:
            # The existing display cache may be stale or represent a failed
            # read as empty. Recheck a complete current minimal inventory.
            current_clients,ledger=load_current()
            current_names={r.get("cliente") for r in current_clients if isinstance(r.get("cliente"),str) and r.get("cliente").strip()}
            if current_names!=set(names):raise ValueError("La nómina de clientes cambió.")
            plan=preview_batch(role="admin_general",allowed=set(names),clients=current_clients,ledger=ledger,terms=terms,
                               checks=checks,ipc=ipc,period=period,today=today,inventory_complete=True)
        except Exception:
            st.warning("Inventario o alcance no verificable; no se preparó el lote.");return
        if (active_admin(actor) is not True or state.get("username")!=actor
                or state.get("role")!="admin_general" or state.get("auth") is not True
                or state.get("logged_in") is not True):return
        rows=plan["rows"];ready=[r for r in rows if r["Estado"]=="Lista para revisión"]
        st.markdown(f"**{len(ready)} para revisión · {len(rows)-len(ready)} restantes (bloqueos, emitidas o no corresponde)**")
        for currency in ("ARS","USD"):
            total=sum((Decimal(r["Honorario previsto"]) for r in ready if r["Moneda"]==currency),Decimal(0))
            st.caption(f"Previsto para revisión {currency}: {total}")
        st.dataframe(rows,hide_index=True,use_container_width=True)
        st.info("No se emitió ni se envió nada. Antes de una futura emisión se debe revalidar el estado oficial y el acuerdo exacto.")
