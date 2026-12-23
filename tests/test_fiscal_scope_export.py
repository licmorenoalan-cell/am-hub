from pathlib import Path
import ast
import csv
import json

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
                   and n.name in ("_read_one_fiscal_scope","_lookup_one_fiscal_card"))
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
