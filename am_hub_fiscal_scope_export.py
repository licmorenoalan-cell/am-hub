"""Explicit one-card projection for offline IVA review; never issues an order."""
from datetime import date
from hashlib import sha256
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


def _matches_window(row):
    return matches_scope(row, os.getenv("AMHUB_FISCAL_ONE_CARD_CLIENT"), os.getenv("AMHUB_FISCAL_ONE_CARD_PERIOD"))


def matches_scope(row, client, period):
    meta = metadata(row)
    return (bool(row.get("id") and row.get("cliente"))
            and row["cliente"] == client
            and bool(meta.get("periodo")) and meta["periodo"] == period
            and (meta.get("impuesto"),meta.get("obligacion"),meta.get("jurisdiccion"))
            == ("IVA","MENSUAL","NACIONAL"))


def pin_for(row):
    """Opaque identifier obtained from the explicit admin lookup, not a secret."""
    return sha256(json.dumps([row["cliente"],row["id"],metadata(row)["periodo"]],
                             ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def available(role, username, row):
    return enabled(role, username) and _matches_window(row)


def unique_card(cards, client, expected):
    return unique_in_scope(cards, client, os.getenv("AMHUB_FISCAL_ONE_CARD_PERIOD"), expected)


def unique_in_scope(cards, client, period, expected):
    matches = [r for r in cards if matches_scope(r, client, period)]
    if len(matches) != 1 or matches[0]["id"] != expected:
        raise ValueError("La tarjeta IVA no es única o cambió.")
    return matches[0]


def project(*, role, username, allowed, client, card, reference, sequence, clients, profiles, cards,
            calendar=None, fixture=False):
    if not enabled(role, username) or not client or client not in allowed:
        raise PermissionError("La cuenta está fuera del alcance de exportación.")
    if len(clients) != 1 or len(profiles) != 1:
        raise ValueError("Se requiere una tarjeta y una ficha únicas.")
    item = unique_card(cards, client, card)
    if (clients[0].get("cliente") != client or profiles[0].get("cliente") != client
            or pin_for(item) != os.getenv("AMHUB_FISCAL_ONE_CARD_PIN")):
        raise ValueError("La tarjeta o ficha no coincide con la selección.")
    return build_projection(client, item, reference, sequence, clients, profiles, calendar=calendar, fixture=fixture)


def _minimal_projection(client, item, clients, profiles, *, calendar=None, fixture=False):
    if (len(clients) != 1 or len(profiles) != 1
            or any(rows[0].get("cliente") != client for rows in (clients, profiles))
            or item["cliente"] != client):
        raise ValueError("La tarjeta o ficha no coincide con la selección.")
    card = item["id"]
    account = {k: clients[0][k] for k in CLIENT_FIELDS}
    profile = {k: profiles[0][k] for k in PROFILE_FIELDS}
    selected = {k: item[k] for k in CARD_FIELDS}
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
                  route=("IVA","NACIONAL"),
                  clients=[account],profiles=[profile],cards=[selected],reviewed_agenda_revision=revision)
    return result, legal


def build_projection(client, item, reference, sequence, clients, profiles, *, calendar=None, fixture=False):
    result,legal=_minimal_projection(client,item,clients,profiles,calendar=calendar,fixture=fixture)
    result.update(reference=reference,sequence=sequence)
    select_case(**result,calendar=calendar,fixture=fixture)
    return result,legal


def build_prefiling_projection(client,item,clients,profiles,*,today=None):
    """Same minimal card/profile projection, no filing reference or grant.

    The protected one-card operator exporter is responsible for authentication,
    duplicate checks, fresh account snapshot and consuming its existing lease.
    The scope itself cannot attest an unfiled DDJJ or authorize portal access.
    """
    from datetime import datetime
    from am_hub_fiscal_card_schedule import TZ
    from am_hub_fiscal_operator_scope import card_revision
    from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
    today=datetime.now(TZ).date() if today is None else today
    if type(today) is not date:
        raise ValueError("Fecha de revisión no verificable.")
    period=metadata(item).get("periodo")
    if not matches_scope(item,client,period) or item.get("estado")!="Pendiente" or period>=today.isoformat()[:7]:
        raise ValueError("Preliquidación requiere período cerrado y tarjeta Pendiente.")
    result,legal=_minimal_projection(client,item,clients,profiles)
    # Revision of the minimal exported card, not its original annotations.
    # The operator's live grant separately binds the full original card.
    result["route"]=["IVA","NACIONAL"]
    result["reviewed_card_revision"]=card_revision(result["cards"][0])
    decode_prefiling_scope(json.dumps(result,ensure_ascii=False).encode())
    return result,legal


def render(st, *, row, allowed, load, lookup):
    role, username = st.session_state.get("role"), st.session_state.get("username")
    if not available(role, username, row) or row["cliente"] not in allowed:
        return
    card, client = row["id"], row["cliente"]
    configured = os.getenv("AMHUB_FISCAL_ONE_CARD_PIN")
    if configured and configured != pin_for(row):
        return
    with st.expander("Exportar alcance de esta tarjeta IVA", expanded=False):
        if not configured:
            st.caption("Solo resolución administrativa: no muestra CUIT ni permite descargar el alcance.")
            if st.button("Resolver tarjeta IVA única", key="scope_lookup_"+card):
                try:
                    candidate = unique_card(lookup(client),client,card)
                except Exception:
                    st.warning("No se pudo verificar una coincidencia única.")
                else:
                    st.code(pin_for(candidate),language=None)
            return
        st.caption("Incluye CUIT y datos mínimos de una tarjeta. Es un archivo privado de revisión, no una autorización.")
        # An expander is not an execution boundary in Streamlit.
        if not st.checkbox("Preparar alcance para cotejo local", key="scope_start_"+card):
            return
        reference = st.text_input("Transacción del acuse archivado", key="scope_ref_"+card, max_chars=24).strip()
        sequence = st.text_input("Secuencia del F.2051 (original o rectificativa N)", "original",
                                 key="scope_seq_"+card, max_chars=30).strip().lower()
        if not reference:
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
        review_key = sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        st.caption(f"IVA · {value['period']} · vencimiento legal {legal} · {value['cards'][0]['estado']}")
        if not st.checkbox("Confirmo que el expediente y la tarjeta corresponden a este cliente",
                           key="scope_checked_"+review_key):
            return
        st.download_button("Descargar alcance privado", json.dumps(value,ensure_ascii=False,indent=2),
                           "alcance.json","application/json",key="scope_file_"+review_key)
