from pathlib import Path
import ast
import csv
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from streamlit.testing.v1 import AppTest

from am_hub_fiscal_scope_export import CARD_FIELDS, CLIENT_FIELDS, PROFILE_FIELDS, pin_for, project
from am_hub_fiscal_supervised_intake import private_case
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_tax_calendar import encode_metadata


@pytest.fixture
def selection(monkeypatch):
    monkeypatch.setenv("AMHUB_FISCAL_ONE_CARD_EXPORT", "1")
    client = "DEMO-IVA"
    monkeypatch.setenv("AMHUB_FISCAL_ONE_CARD_CLIENT", client)
    monkeypatch.setenv("AMHUB_FISCAL_ONE_CARD_PERIOD", "2026-11")
    cuit = validate_cuit("20999999906")
    selected = dict(id="demo-card",cliente=client,estado="Pendiente",recurrente="Sí",
                    serie_id="demo-series",fecha_limite="2026-12-23",
                    id_externo=encode_metadata(dict(impuesto="IVA",obligacion="MENSUAL",jurisdiccion="NACIONAL",
                                                    periodo="2026-11",verificado_el="private annotation")))
    from am_hub_fiscal_card_schedule import preview_existing_scope
    account = dict(cliente=client,estado="Activo",internal="no exportar")
    profile = dict(id="demo-profile",cliente=client,cuit=cuit,email_destinatarios="hidden@example.com")
    rows, blocked = preview_existing_scope(profile["id"],client,cuit,[selected["id"]],[account],[profile],[selected])
    assert not blocked
    selected["fecha_limite"] = rows[0]["due"].isoformat()
    monkeypatch.setenv("AMHUB_FISCAL_ONE_CARD_PIN", pin_for(selected))
    return dict(role="admin_general",username="admin-demo",allowed=[client],client=client,
                card=selected["id"],reference="9999999990",sequence="original",
                clients=[account],profiles=[profile],cards=[selected])


def test_rejects_other_card_account_and_non_admin_and_roundtrips(selection, tmp_path, monkeypatch):
    value, legal = project(**selection)
    raw = json.dumps(value)
    assert not any(x in raw for x in ("hidden@", "private annotation", "no exportar"))
    assert value["cards"][0]["fecha_limite"] == legal
    directory = tmp_path.resolve()
    directory.chmod(0o700)
    file = directory/"alcance.json"
    file.write_text(raw)
    file.chmod(0o600)
    assert private_case(directory).agenda_revision == value["reviewed_agenda_revision"]
    for changed in ({"card":"another"}, {"allowed":["another"]}, {"role":"contador"},
                    {"username":""}, {"cards":[dict(selection["cards"][0],cliente="other")]},
                    {"cards":[*selection["cards"],dict(selection["cards"][0],id="duplicate")]},
                    {"cards":[dict(selection["cards"][0],fecha_limite="2026-12-31")]}):
        with pytest.raises((ValueError, PermissionError)):
            project(**dict(selection,**changed))
    monkeypatch.setenv("AMHUB_FISCAL_ONE_CARD_PERIOD", "2026-10")
    with pytest.raises(ValueError):
        project(**selection)
    monkeypatch.delenv("AMHUB_FISCAL_ONE_CARD_EXPORT")
    with pytest.raises(PermissionError):
        project(**selection)


def test_card_export_entry_and_exact_application_reader(selection,tmp_path,monkeypatch):
    # Execute the same card widget and data callback used by Tareas internas,
    # with the normal local CSV fallback and no application startup I/O.
    files = []
    for label, cols in (("clients",CLIENT_FIELDS),("profiles",PROFILE_FIELDS),("cards",CARD_FIELDS)):
        path = tmp_path/(label+".csv")
        with path.open("w",newline="") as f:
            writer = csv.DictWriter(f,fieldnames=cols,extrasaction="ignore")
            writer.writeheader()
            writer.writerows([*selection[label],dict(selection[label][0],cliente="OTRO")])
        files.append(str(path))
    root = Path(__file__).resolve().parents[1]
    nodes = ast.parse((root/"app.py").read_text()).body
    fn = "\n".join(ast.unparse(n) for n in nodes if isinstance(n,ast.FunctionDef)
                   and n.name in ("_read_one_fiscal_scope","_lookup_one_fiscal_card",
                                  "_query_fiscal_card_window","_query_fiscal_account"))
    app = AppTest.from_string('''import streamlit as st
import os
from pathlib import Path
from am_hub_fiscal_scope_export import render
st.session_state.setdefault("role","admin_general")
st.session_state.setdefault("username","admin-demo")
usar_postgres = lambda: False
''' + f"CLIENTES_PATH, FISCAL_CLIENTES_PATH, TAREAS_PATH = map(Path, {files!r})\n" + fn
        + f"\nrender(st,row={selection['cards'][0]!r},allowed={selection['allowed']!r},load=_read_one_fiscal_scope,lookup=_lookup_one_fiscal_card)").run()
    assert not app.exception and not app.get("download_button")
    app.checkbox[0].check().run()
    app.text_input[0].set_value(selection["reference"]).run()
    assert not app.get("download_button")
    app.checkbox[-1].check().run()
    assert len(app.get("download_button")) == 1 and not app.exception
    app.run()
    assert len(app.get("download_button")) == 1 and not app.exception
    app.text_input[0].set_value("9999999991").run()
    assert not app.get("download_button")
    checker = app.checkbox[-1]
    checker.check().run()
    assert len(app.get("download_button")) == 1
    with Path(files[-1]).open("a",newline="") as stream:
        csv.DictWriter(stream,fieldnames=CARD_FIELDS).writerow(dict(selection["cards"][0],id="second-card"))
    app.run()
    assert not app.get("download_button") and app.warning
    monkeypatch.delenv("AMHUB_FISCAL_ONE_CARD_PIN")
    app.run()
    app.button[0].click().run()
    assert not app.get("download_button") and app.warning
    app.session_state["role"] = "equipo"
    app.run()
    assert not app.get("download_button")


def test_operator_grant_is_session_bound_expiring_and_single_use(selection, caplog):
    from am_hub_fiscal_operator_scope import Permits
    now = [10.]
    permits = Permits(lambda: now[0])
    row = selection["cards"][0]
    grant = permits.issue("admin", "session-1", 100., row)
    assert permits.current("admin", "session-2") is None
    with pytest.raises(PermissionError):
        permits.issue("admin", "session-2", 100., row)
    for actor, session, card in (
            ("other", "session-1", row), ("admin", "session-2", row),
            ("admin", "session-1", dict(row, id="wrong")),
            ("admin", "session-1", dict(row, estado="Finalizada")),
            ("admin", "session-1", dict(row, id_externo=encode_metadata({"periodo": "2026-10"})))):
        with pytest.raises(PermissionError):
            permits.consume(actor, session, grant, card)

    def redeem(_):
        try:
            permits.consume("admin", "session-1", grant, row)
        except PermissionError:
            return False
        return True
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(redeem, (1, 2))) == [False, True]
    grant = permits.issue("admin", "session-1", 20., row)
    now[0] = 20.
    with pytest.raises(PermissionError):
        permits.consume("admin", "session-1", grant, row)
    grant = permits.issue("admin", "session-1", 50., row)
    permits.revoke("admin", "session-2")
    assert permits.current("admin", "session-1") == grant
    permits.revoke("admin", "session-1")
    with pytest.raises(PermissionError):
        permits.consume("admin", "session-1", grant, row)
    assert "expired" in caplog.text and "consumed_for_export" in caplog.text and "revoked" in caplog.text
    assert "session-1" not in caplog.text and selection["profiles"][0]["cuit"] not in caplog.text


def test_operator_card_entry_fresh_login_and_exact_download(selection, monkeypatch):
    from am_hub_fiscal_operator_scope import SESSION
    monkeypatch.delenv("AMHUB_FISCAL_OPERATOR_EXPORT", raising=False)
    app = AppTest.from_string('''
import streamlit as st
from am_hub_fiscal_operator_scope import render, note_login
st.session_state.setdefault("auth", True)
st.session_state.setdefault("role", "admin_general")
st.session_state.setdefault("username", "operator-demo")
if st.button("Simular login con clave"):
    note_login(st.session_state, st.session_state.username)
def deliver(value):
    st.json(value)
''' + f"selected = {selection!r}\n" + '''
render(st, row=selected["cards"][0], allowed=selected["allowed"],
       active_admin=lambda actor: actor == "operator-demo",
       lookup=lambda client, period: selected["cards"],
       load=lambda client: (selected["clients"],selected["profiles"]), deliver=deliver)
''').run()
    assert len(app.button) == 1
    monkeypatch.setenv("AMHUB_FISCAL_OPERATOR_EXPORT", "1")
    app.run()
    assert len(app.button) == 1  # A restored cookie alone is insufficient.
    app.button[0].click().run()
    next(b for b in app.button if b.label == "Habilitar una exportación").click().run()
    app.text_input[0].set_value(selection["reference"])
    app.checkbox[0].check()
    next(b for b in app.button if b.label == "Exportar alcance privado").click().run()
    assert len(app.json) == 1 and not app.exception
    assert json.loads(app.json[0].value)["period"] == "2026-11"
    app.run()
    assert not app.json and not app.text_input
    app.session_state[SESSION] = ("operator-demo","nonpersistent",0.)
    app.run()
    assert len(app.button) == 1
    app.session_state["role"] = "equipo"
    app.run()
    assert not app.expander


def test_private_delivery_refuses_cached_messages(selection, monkeypatch):
    from streamlit import config
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
    from streamlit.runtime.runtime_util import is_cacheable_msg
    import streamlit.components.v1 as components
    from am_hub_fiscal_operator_scope import browser_delivery

    wire = []
    def collect(content, *, height):
        msg = ForwardMsg()
        msg.metadata.delta_path.extend([1, 2, 3, 8, 6])
        msg.delta.new_element.iframe.srcdoc = content
        wire.append(msg)
    monkeypatch.setattr(components, "html", collect)
    value, _ = project(**selection)
    browser_delivery(value)
    assert len(wire) == 1 and not is_cacheable_msg(wire[0])
    monkeypatch.setattr(config, "get_option", lambda key: 1000)
    with pytest.raises(ValueError, match="sin caché"):
        browser_delivery(value)
    assert len(wire) == 1
