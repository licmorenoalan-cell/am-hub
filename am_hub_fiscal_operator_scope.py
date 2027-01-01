"""Single-use IVA export scoped to a recently password-authenticated admin."""
import base64
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import os
import secrets

from am_hub_fiscal_scope_export import CARD_FIELDS, build_projection, build_prefiling_projection, matches_scope, pin_for, unique_in_scope
from am_hub_fiscal_card_schedule import TZ
from am_hub_tax_calendar import metadata
from am_hub_fiscal_operator_pg import new_id

SESSION = "_fiscal_operator_login"
GRANT = "_fiscal_operator_grant"


def enabled():
    return os.getenv("AMHUB_FISCAL_OPERATOR_EXPORT") == "1"


def card_revision(row):
    return sha256(json.dumps([row.get(key) for key in CARD_FIELDS],
                             ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Grant:
    id: str
    pin: str
    revision: str
    account_snapshot: str


def end_login(state, reason="revoked"):
    # Streamlit's raw SessionState callback guard exposes membership/deletion,
    # not the .pop method available on its public proxy.
    for key in ("_fiscal_stage_ingest_intent", "_fiscal_stage_ingest_completed"):
        if key in state:
            del state[key]
    if GRANT in state:
        del state[GRANT]
    login = state[SESSION] if SESSION in state else None
    if login:
        del state[SESSION]
        actor, session, permits = login
        try:
            permits.revoke(actor, session, reason)
        except Exception:
            # Never leave a usable local session on a database outage.
            # The next password login supersedes this lease; DB TTL still applies.
            pass


def note_login(state, actor, permits):
    end_login(state)
    session = secrets.token_urlsafe(32)
    try:
        permits.start(actor, session)
    except Exception:
        return
    state[SESSION] = (actor, session, permits)


def eligible(state, row, allowed):
    if not enabled() or not (state.get("auth") or state.get("logged_in")) or state.get("role") != "admin_general":
        return False
    client, period = row.get("cliente"), metadata(row).get("periodo")
    return bool(state.get("username") and client and client in allowed and period
                and matches_scope(row, client, period))


def _account_snapshot(client, accounts, profiles):
    if (len(accounts) != 1 or len(profiles) != 1
            or any(r.get("cliente") != client for r in (accounts[0], profiles[0]))
            or not profiles[0].get("id") or not profiles[0].get("cuit")):
        raise PermissionError()
    return sha256(json.dumps([dict(accounts[0]), dict(profiles[0])], sort_keys=True,
                             ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def delivery_markup(value):
    # Fixed allowlist; never interpolate a caller-supplied filename.
    filename="alcance-preliquidacion.json" if "reviewed_card_revision" in value and "reference" not in value and "sequence" not in value else "alcance.json"
    data = base64.b64encode(json.dumps(value, ensure_ascii=False, indent=2).encode()).decode("ascii")
    # Base64 alphabet only: no client field can inject markup or JavaScript.
    return f'''<button id="download" type="button">Guardar {filename}</button><script>
const button = document.getElementById("download");
button.addEventListener("click", () => {{
  button.disabled = true;
  const a = document.createElement("a");
  const url = URL.createObjectURL(new Blob([Uint8Array.from(atob("{data}"), c => c.charCodeAt(0))],
    {{type: "application/json"}}));
  a.href = url; a.download = "{filename}";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}}, {{once: true}});
</script>'''


def browser_delivery(value):
    """One uncached response, no Streamlit media URL or server-side file."""
    from streamlit import __version__, config
    from streamlit.components.v1 import html

    markup = delivery_markup(value)
    # Only this exact, wire-tested runtime is eligible. Fail closed on every
    # other version or configuration. Preserve the original conservative limit.
    if __version__ != "1.45.1":
        raise ValueError("No se puede garantizar una entrega sin caché.")
    ceiling = min(4096, int(config.get_option("global.minCachedMessageSize")) - 2048)
    if len(markup.encode("ascii")) >= ceiling:
        raise ValueError("No se puede garantizar una entrega sin caché.")
    # The official 1.45.1 classifier computes cacheability before the
    # ScriptRunContext checks the client's cached hashes. Check the same
    # iframe payload with the runtime classifier, in addition to the limit.
    try:
        from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
        from streamlit.runtime.forward_msg_cache import populate_hash_if_needed
        probe = ForwardMsg()
        probe.metadata.delta_path.extend([1, 2, 3, 8, 6])
        probe.delta.new_element.iframe.srcdoc = markup
        probe.delta.new_element.iframe.height = 42
        populate_hash_if_needed(probe)
        if probe.metadata.cacheable:
            raise ValueError("No se puede garantizar una entrega sin caché.")
    except Exception as exc:
        raise ValueError("No se puede garantizar una entrega sin caché.") from exc
    html(markup, height=42)


def render(st, *, row, allowed, active_admin, lookup, load, deliver=browser_delivery):
    state = st.session_state
    if not eligible(state, row, allowed):
        return
    actor = state["username"]
    client, card, period = row["cliente"], row["id"], metadata(row)["periodo"]
    grant = None
    with st.expander("Permiso temporal de exportación IVA", expanded=False):
        login = state.get(SESSION)
        if not login or login[0] != actor:
            st.caption("Para habilitar una exportación, volvé a ingresar con tu usuario y contraseña.")
            return
        _, session, permits = login
        grant = state.get(GRANT)
        key = "fiscal_operator_" + pin_for(row)
        if grant and grant.pin != pin_for(row):
            st.caption("Ya hay un permiso en otra tarjeta de esta sesión.")
            return
        if grant and st.button("Revocar permiso", key=key+"_revoke"):
            end_login(state)
            st.info("Permiso cerrado en esta sesión.")
            return
        if not grant:
            if st.button("Habilitar una exportación", key=key+"_issue"):
                try:
                    if not active_admin(actor):
                        raise PermissionError()
                    selected = unique_in_scope(lookup(client, period), client, period, card)
                    if card_revision(selected) != card_revision(row):
                        raise ValueError()
                    snapshot = _account_snapshot(client, *load(client))
                    grant = Grant(new_id(), pin_for(selected), card_revision(selected), snapshot)
                    permits.issue(actor, session, grant)
                except Exception:
                    st.warning("No se habilitó: verificá tu sesión y que exista una sola tarjeta vigente.")
                else:
                    state[GRANT] = grant
                    st.rerun()
            return
        st.caption("Una descarga, hasta 3 minutos. No autoriza operaciones fiscales.")
        purposes=["Cotejo de DDJJ presentada"]
        if row.get("estado")=="Pendiente" and period<datetime.now(TZ).date().isoformat()[:7]:
            purposes.append("Preparación de período cerrado")
        purpose=st.radio("Finalidad del alcance",purposes,key=key+"_purpose_"+grant.id)
        prefiling=purpose=="Preparación de período cerrado"
        with st.form(key=key+"_"+grant.id):
            reference=sequence=None
            if prefiling:
                st.caption("Solo proyección de la tarjeta. No acredita que esté sin presentar ni autoriza consultas o descargas en ARCA.")
            else:
                reference = st.text_input("Transacción del acuse archivado", max_chars=24).strip()
                sequence = st.text_input("Secuencia del F.2051", "original", max_chars=30).strip().lower()
            confirm = st.checkbox("Confirmo el alcance de esta tarjeta")
            export = st.form_submit_button("Exportar alcance privado")
        if not export or not confirm:
            return
        if not prefiling and not reference:
            st.warning("Ingresá la transacción del acuse.")
            return
        try:
            if not eligible(state, row, allowed) or not active_admin(actor):
                raise PermissionError()
            selected = unique_in_scope(lookup(client, period), client, period, card)
            if not permits.current(actor, session, grant) or card_revision(selected) != grant.revision:
                raise PermissionError()
            accounts, profiles = load(client)
            final = unique_in_scope(lookup(client, period), client, period, card)
            if (grant.account_snapshot != _account_snapshot(client, accounts, profiles)
                    or (accounts, profiles) != load(client)):
                raise PermissionError()
            if prefiling:
                value,_=build_prefiling_projection(client,final,accounts,profiles)
            else:
                value,_=build_projection(client, final, reference, sequence, accounts, profiles)
            if not eligible(state, row, allowed) or not active_admin(actor):
                raise PermissionError()
            if card_revision(final) != grant.revision or pin_for(final) != grant.pin:
                raise PermissionError()
            permits.consume(actor, session, grant)
        except Exception:
            end_login(state, "rejected")
            st.warning("No se exportó. El permiso quedó cerrado; revisá el alcance y tu sesión.")
        else:
            del state[GRANT]
            del state[SESSION]
            try:
                deliver(value)
            except Exception:
                st.warning("No se pudo entregar el archivo de forma privada; el permiso quedó cerrado.")
            else:
                st.info("Permiso consumido. Guardá el archivo desde el botón de esta sesión.")
