from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

from reportlab.lib.pagesizes import landscape, A4
from reportlab.pdfgen import canvas
from streamlit.testing.v1 import AppTest

from am_hub_fiscal_card_schedule import demo_config
from am_hub_fiscal_intake_ui import package, snapshot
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
    assert app.get("download_button")[0].proto.label == "Descargar expediente privado"
    # Test the exact bytes sent by the page's download control, not a
    # separate simulation of the resulting manifest.
    from unittest.mock import patch
    import streamlit as st
    with patch.object(st,"download_button",wraps=st.download_button) as download:
        app.run()
        raw = download.call_args.args[1]
        app.run()
        assert raw == download.call_args.args[1]
    with ZipFile(BytesIO(raw)) as zip_file:
        assert set(zip_file.namelist()) == {"ddjj.pdf","acuse.pdf","revision-iva.json","vista-previa.html"}
        result = json.loads(zip_file.read("revision-iva.json"))
        for name in ("ddjj","acuse"):
            data = zip_file.read(name+".pdf")
            assert data == (directory/(name+".pdf")).read_bytes()
            assert sha256(data).hexdigest() == result["document_sha256"][name]
        html = zip_file.read("vista-previa.html")
        assert b"no enviar" in html and b"no asignado" in html and b"href=" not in html
        assert result["zoho_draft_created"] is False and result["notice"] == "not_verified"
        docs = {"detail":zip_file.read("ddjj.pdf"),"receipt":zip_file.read("acuse.pdf")}
        assert package(dict(result,reported_balance="Saldo a pagar informado"),docs)[1] is None
        assert package(dict(result,notice="sent_verified"),docs)[1] is None
    pdf(directory/"acuse.pdf", ACK.replace(pin["reference"], "9999999991"))
    app.run()
    assert not app.get("download_button") and any("bloqueado" in x.value for x in app.warning)
