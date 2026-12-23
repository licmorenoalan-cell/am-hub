"""Explicit one-card projection for offline IVA review; never issues an order."""
from datetime import date
import json
import os

from am_hub_fiscal_card_schedule import preview_existing_scope
from am_hub_fiscal_supervised_agenda import agenda_revision
from am_hub_fiscal_supervised_intake import select_case
from am_hub_tax_calendar import encode_metadata, metadata


CARD_FIELDS = ("id", "cliente", "estado", "recurrente", "serie_id", "id_externo", "fecha_limite")
PROFILE_FIELDS = ("id", "cliente", "cuit")
CLIENT_FIELDS = ("cliente", "estado")


def enabled(role, username):
    return bool(role == "admin_general" and username and os.getenv("AMHUB_FISCAL_ONE_CARD_EXPORT") == "1")


def available(role, username, row):
    meta = metadata(row)
    return (enabled(role, username) and bool(row.get("id") and row.get("cliente"))
            and row["cliente"] == os.getenv("AMHUB_FISCAL_ONE_CARD_CLIENT")
            and bool(meta.get("periodo")) and meta["periodo"] == os.getenv("AMHUB_FISCAL_ONE_CARD_PERIOD")
            and (meta.get("impuesto"),meta.get("obligacion"),meta.get("jurisdiccion"))
            == ("IVA","MENSUAL","NACIONAL"))


def project(*, role, username, allowed, client, card, reference, sequence, clients, profiles, cards,
            calendar=None, fixture=False):
    if not enabled(role, username) or not client or client not in allowed:
        raise PermissionError("La cuenta está fuera del alcance de exportación.")
    if len(clients) != 1 or len(profiles) != 1 or len(cards) != 1:
        raise ValueError("Se requiere una tarjeta y una ficha únicas.")
    if ((cards[0].get("id"),cards[0].get("cliente")) != (card,client)
            or clients[0].get("cliente") != client or profiles[0].get("cliente") != client
            or not available(role, username, cards[0])):
        raise ValueError("La tarjeta o ficha no coincide con la selección.")
    account = {k: clients[0][k] for k in CLIENT_FIELDS}
    profile = {k: profiles[0][k] for k in PROFILE_FIELDS}
    selected = {k: cards[0][k] for k in CARD_FIELDS}
    fiscal = metadata(selected)
    # Preserve actual qualifiers that can invalidate the legal date, discard
    # free text and evidence annotations from the source card.
    selected["id_externo"] = encode_metadata({k: fiscal[k] for k in (
        "impuesto","obligacion","jurisdiccion","periodo","terminacion","modo_fecha") if k in fiscal})
    if fixture:
        from am_hub_fiscal_card_schedule import plan
        rows, blocked = plan(profile["id"],profile["id"],[card],[dict(account,id=profile["id"])],
                             [profile],[selected],calendar=calendar,_fixture=True)
    else:
        rows, blocked = preview_existing_scope(profile["id"],client,profile["cuit"],[card],
                                               [account],[profile],[selected],calendar=calendar)
    if blocked or len(rows) != 1:
        raise ValueError("No se pudo verificar el vencimiento legal de la tarjeta.")
    row = rows[0]
    period = row["key"].period
    legal = row["due"].isoformat()
    if date.fromisoformat(selected["fecha_limite"]).isoformat() != legal:
        raise ValueError("La fecha de la tarjeta difiere del calendario legal. No se exportó.")
    revision = agenda_revision(dict(card=card,tax="IVA",jurisdiction="NACIONAL",period=period,
                                    legal_due=legal,legal_source=row["source"]))
    result = dict(client=client,profile=profile["id"],cuit=profile["cuit"],card=card,period=period,
                  route=("IVA","NACIONAL"),reference=reference,sequence=sequence,
                  clients=[account],profiles=[profile],cards=[selected],reviewed_agenda_revision=revision)
    select_case(**result, calendar=calendar, fixture=fixture)
    return result, legal


def render(st, *, row, allowed, load):
    role, username = st.session_state.get("role"), st.session_state.get("username")
    if not available(role, username, row) or row["cliente"] not in allowed:
        return
    card, client = row["id"], row["cliente"]
    with st.expander("Exportar alcance de esta tarjeta IVA", expanded=False):
        st.caption("Incluye CUIT y datos mínimos de una tarjeta. Es un archivo privado de revisión, no una autorización.")
        # An expander is not an execution boundary in Streamlit.
        if not st.checkbox("Preparar alcance para cotejo local", key="scope_start_"+card):
            return
        reference = st.text_input("Transacción del acuse archivado", key="scope_ref_"+card, max_chars=24).strip()
        sequence = st.text_input("Secuencia del F.2051 (original o rectificativa N)", "original",
                                 key="scope_seq_"+card, max_chars=30).strip().lower()
        if not reference or not st.checkbox("Confirmo que el expediente y la tarjeta corresponden a este cliente",
                                             key="scope_checked_"+card):
            return
        try:
            # Reload only the exact record and profile at download render;
            # do not reuse a stale cached confirmation.
            clients, profiles, cards = load(client,card)
            value, legal = project(role=role,username=username,allowed=allowed,client=client,card=card,
                                   reference=reference,sequence=sequence,clients=clients,profiles=profiles,cards=cards)
        except (ValueError, PermissionError):
            st.warning("No se exportó: cotejá tarjeta, ficha, fecha y alcance del acuse.")
            return
        except Exception:
            st.warning("No se exportó: lectura fiscal no disponible.")
            return
        st.caption(f"IVA · {value['period']} · vencimiento legal {legal} · {value['cards'][0]['estado']}")
        st.download_button("Descargar alcance privado", json.dumps(value,ensure_ascii=False,indent=2),
                           "alcance.json","application/json",key="scope_file_"+card)
