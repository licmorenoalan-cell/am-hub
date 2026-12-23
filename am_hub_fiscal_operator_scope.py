"""Single-use IVA export scoped to a recently password-authenticated admin."""
import base64
from dataclasses import dataclass
from hashlib import sha256
import json
import logging
import os
import secrets
from threading import Lock
import time

from am_hub_fiscal_scope_export import CARD_FIELDS, build_projection, matches_scope, pin_for, unique_in_scope
from am_hub_tax_calendar import metadata

SESSION = "_fiscal_operator_login"
USED = "_fiscal_operator_login_used"
FRESH_SECONDS = 300
PERMIT_SECONDS = 180
AUDIT = logging.getLogger("am_hub.fiscal_scope")


def enabled():
    return os.getenv("AMHUB_FISCAL_OPERATOR_EXPORT") == "1"


def card_revision(row):
    return sha256(json.dumps([row.get(key) for key in CARD_FIELDS],
                             ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Grant:
    id: str
    actor: str
    session: str
    pin: str
    revision: str
    expiry: float
    account_snapshot: str = ""


class Permits:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = Lock()
        self.active = {}  # At most one live grant per operator, per process.

    def _audit(self, grant, event):
        AUDIT.warning("fiscal_scope %s", json.dumps(dict(event=event, permit=grant.id,
                      operator=grant.actor, card_pin=grant.pin), ensure_ascii=True))

    def _prune(self, now):
        for actor, grant in list(self.active.items()):
            if now >= grant.expiry:
                del self.active[actor]
                self._audit(grant, "expired")

    def issue(self, actor, session, fresh_until, row, account_snapshot=""):
        with self.lock:
            now = self.clock()
            self._prune(now)
            if not actor or not session or not now < fresh_until or actor in self.active:
                raise PermissionError("No hay inicio reciente o ya existe un permiso activo.")
            grant = Grant(secrets.token_urlsafe(18), actor, session, pin_for(row),
                          card_revision(row), min(now + PERMIT_SECONDS, fresh_until), account_snapshot)
            self._audit(grant, "issued")
            self.active[actor] = grant
            return grant

    def current(self, actor, session):
        with self.lock:
            self._prune(self.clock())
            grant = self.active.get(actor)
            return grant if grant and grant.session == session else None

    def revoke(self, actor, session, reason="revoked"):
        with self.lock:
            self._prune(self.clock())
            grant = self.active.get(actor)
            if grant and grant.session == session:
                del self.active[actor]
                self._audit(grant, reason)

    def consume(self, actor, session, grant, row):
        with self.lock:
            self._prune(self.clock())
            if (not grant or self.active.get(actor) != grant or grant.session != session
                    or grant.pin != pin_for(row) or grant.revision != card_revision(row)):
                raise PermissionError("El permiso venció, se usó o cambió la tarjeta.")
            del self.active[actor]
            self._audit(grant, "consumed_for_export")


PERMITS = Permits()


def end_login(state):
    # Streamlit's pre-callback guard receives raw SessionState (not its proxy).
    if USED in state:
        del state[USED]
    login = state[SESSION] if SESSION in state else None
    if login:
        del state[SESSION]
        actor, session, _ = login
        PERMITS.revoke(actor, session)


def note_login(state, actor):
    end_login(state)
    state[SESSION] = (actor, secrets.token_urlsafe(32), time.monotonic() + FRESH_SECONDS)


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
    data = base64.b64encode(json.dumps(value, ensure_ascii=False, indent=2).encode()).decode("ascii")
    # Base64 alphabet only: no client field can inject markup or JavaScript.
    return f'''<button id="download" type="button">Guardar alcance.json</button><script>
const button = document.getElementById("download");
button.addEventListener("click", () => {{
  button.disabled = true;
  const a = document.createElement("a");
  const url = URL.createObjectURL(new Blob([Uint8Array.from(atob("{data}"), c => c.charCodeAt(0))],
    {{type: "application/json"}}));
  a.href = url; a.download = "alcance.json";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}}, {{once: true}});
</script>'''


def browser_delivery(value):
    """One uncached response, no Streamlit media URL or server-side file."""
    from streamlit import __version__, config
    from streamlit.components.v1 import html

    markup = delivery_markup(value)
    # Streamlit 1.40.2 otherwise offers larger ForwardMsgs by hash over HTTP.
    # Leave ample space for the iframe's protobuf envelope and delta path.
    ceiling = min(4096, int(config.get_option("global.minCachedMessageSize")) - 2048)
    if __version__ != "1.40.2" or len(markup.encode("ascii")) >= ceiling:
        raise ValueError("No se puede garantizar una entrega sin caché.")
    html(markup, height=42)


def render(st, *, row, allowed, active_admin, lookup, load, permits=PERMITS, deliver=browser_delivery):
    state = st.session_state
    if not eligible(state, row, allowed):
        return
    actor = state["username"]
    client, card, period = row["cliente"], row["id"], metadata(row)["periodo"]
    grant = None
    with st.expander("Permiso temporal de exportación IVA", expanded=False):
        login = state.get(SESSION)
        if not login or login[0] != actor or permits.clock() >= login[2]:
            st.caption("Para habilitar una exportación, volvé a ingresar con tu usuario y contraseña.")
            return
        _, session, fresh_until = login
        grant = permits.current(actor, session)
        key = "fiscal_operator_" + pin_for(row)
        if grant and grant.pin != pin_for(row):
            st.caption("Ya hay un permiso en otra tarjeta de esta sesión.")
            return
        if grant and st.button("Revocar permiso", key=key+"_revoke"):
            permits.revoke(actor, session)
            st.info("Permiso revocado.")
            return
        if not grant:
            if state.get(USED):
                st.caption("Esta confirmación de identidad ya se usó. Volvé a ingresar para otra tarjeta.")
                return
            if st.button("Habilitar una exportación", key=key+"_issue"):
                try:
                    if not active_admin(actor):
                        raise PermissionError()
                    selected = unique_in_scope(lookup(client, period), client, period, card)
                    if card_revision(selected) != card_revision(row):
                        raise ValueError()
                    snapshot = _account_snapshot(client, *load(client))
                    permits.issue(actor, session, fresh_until, selected, snapshot)
                except Exception:
                    st.warning("No se habilitó: verificá tu sesión y que exista una sola tarjeta vigente.")
                else:
                    state[USED] = True
                    st.rerun()
            return
        st.caption("Una descarga, hasta 3 minutos. No autoriza operaciones fiscales.")
        with st.form(key=key+"_"+grant.id):
            reference = st.text_input("Transacción del acuse archivado", max_chars=24).strip()
            sequence = st.text_input("Secuencia del F.2051", "original", max_chars=30).strip().lower()
            confirm = st.checkbox("Confirmo el alcance de esta tarjeta")
            export = st.form_submit_button("Exportar alcance privado")
        if not export or not confirm:
            return
        if not reference:
            st.warning("Ingresá la transacción del acuse.")
            return
        try:
            if not eligible(state, row, allowed) or not active_admin(actor):
                raise PermissionError()
            selected = unique_in_scope(lookup(client, period), client, period, card)
            if permits.current(actor, session) != grant or card_revision(selected) != grant.revision:
                raise PermissionError()
            accounts, profiles = load(client)
            final = unique_in_scope(lookup(client, period), client, period, card)
            if (grant.account_snapshot != _account_snapshot(client, accounts, profiles)
                    or (accounts, profiles) != load(client)):
                raise PermissionError()
            value, _ = build_projection(client, final, reference, sequence, accounts, profiles)
            if not eligible(state, row, allowed) or not active_admin(actor):
                raise PermissionError()
            permits.consume(actor, session, grant, final)
        except Exception:
            permits.revoke(actor, session, "rejected")
            st.warning("No se exportó. El permiso quedó cerrado; revisá el alcance y tu sesión.")
        else:
            try:
                deliver(value)
            except Exception:
                st.warning("No se pudo entregar el archivo de forma privada; el permiso quedó cerrado.")
            else:
                st.info("Permiso consumido. Guardá el archivo desde el botón de esta sesión.")
