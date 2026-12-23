from datetime import date
import json

from reportlab.lib.pagesizes import landscape, A4
from reportlab.pdfgen import canvas
from streamlit.testing.v1 import AppTest

from am_hub_fiscal_card_schedule import demo_config
from am_hub_fiscal_intake_ui import snapshot
from am_hub_fiscal_supervised_intake import select_case
from test_fiscal_iva_local_check import ACK, DDJJ


def pdf(path, content):
    doc = canvas.Canvas(str(path), pagesize=landscape(A4))
    frame = doc.beginText(30, 500)
    frame.setFont("Courier", 8)
    for line in content.splitlines():
        frame.textLine(line)
    doc.drawText(frame)
    doc.save()
    path.chmod(0o600)


def test_local_intake_protects_case_and_preserves_real_action_boundary(tmp_path, monkeypatch):
    directory = tmp_path.resolve()
    directory.chmod(0o700)
    demo = demo_config()
    pin = {k: demo[k] for k in ("clients","profiles","cards")}
    pin.update(client=demo["client_id"], profile=demo["profile_id"], cuit=demo["profiles"][0]["cuit"],
               card=demo["card_ids"][0], period="2026-11", route=("IVA","NACIONAL"),
               reference="9999999990", sequence="original")
    pin["cards"] = pin["cards"][:1]
    pin["reviewed_agenda_revision"] = select_case(**pin, fixture=True).agenda_revision
    manifest = directory/"alcance.json"
    manifest.write_text(json.dumps(pin))
    manifest.chmod(0o600)
    pdf(directory/"ddjj.pdf", DDJJ)
    pdf(directory/"acuse.pdf", ACK)
    report = snapshot(directory,date(2027,1,1),fixture=True)
    assert report["filing"] == "document_match" and report["overdue"]
    assert report["totals_correlated"] and report["vep"] == report["fiscal_imputation"] == "not_verified"
    assert not report["new_draft_allowed"] and not report["new_vep_allowed"]
    assert {"ddjj","acuse"} == set(report["document_sha256"])
    for private in (pin["cuit"],pin["reference"],pin["card"]):
        assert private not in json.dumps(report)
    monkeypatch.setenv("AMHUB_FISCAL_LOCAL_CASE_DIR", str(directory))
    script = '''import streamlit as st
from am_hub_fiscal_pilot_ui import render
import am_hub_fiscal_intake_ui as ui
original = ui.render
st.session_state.setdefault("role", "admin_general")
from unittest.mock import patch
with patch.object(ui, "render", lambda s: original(s, fixture=True)):
    render(st)
'''
    app = AppTest.from_string(script).run()
    assert not any("archivado en esta Mac" in c.label for c in app.checkbox)
    with_loopback = script.replace('from unittest.mock import patch',
                                   'st.set_option("client.showErrorDetails", False)\nfrom unittest.mock import patch')
    with_loopback = with_loopback.replace('    render(st)', '''    get = st.get_option
    with patch.object(st, "get_option", side_effect=lambda k: "127.0.0.1" if k == "server.address" else get(k)):
        render(st)''')
    app = AppTest.from_string(with_loopback).run()
    next(c for c in app.checkbox if "archivado en esta Mac" in c.label).check().run()
    app.checkbox[-1].check().run()
    assert not app.exception and len(app.get("download_button")) == 1
    pdf(directory/"acuse.pdf", ACK.replace(pin["reference"], "9999999991"))
    app.run()
    assert not app.get("download_button") and any("bloqueado" in x.value for x in app.warning)
