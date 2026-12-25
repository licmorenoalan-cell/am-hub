"""Synthetic archived pairs through the same private Liquidaciones review entry."""
from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from unittest.mock import patch
from zipfile import ZipFile

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from am_hub_fiscal_card_schedule import demo_config
from am_hub_fiscal_intake_ui import package, snapshot
from am_hub_fiscal_supervised_intake import select_case
from am_hub_tax_calendar import metadata
from test_fiscal_iibb_local_check import ACK, ARBA, CM
from test_fiscal_intake_ui import pdf

SIFERE = """Acuse de recibo de DJ
Organismo Recaudador: SIFERE CONVENIO MULTILATERAL
Formulario: 5866 v600 - CM PRESENTACION Y
                  PAGO
CUIT: 00-00000001-9
Período: 2026-11
Nro. de Transacción: 9999999991
Fecha de presentación: 2026-12-03 Hora: 11:23:45
"""

CASES = [
    (("IIBB", "BUENOS AIRES"), "iibb-arba", "999999990",
     ARBA.replace("15/11/2026", "15/12/2026").replace("03/11/2026", "03/12/2026").replace("10/2026", "11/2026"),
     ACK.replace("2026 / 10", "2026 / 11").replace("03/11/2026", "03/12/2026")),
    (("IIBB", "COMARB"), "iibb-cm03", "9999999991",
     CM.replace("202610", "202611").replace("03/11/2026", "03/12/2026"), SIFERE),
]


def make_case(directory, route, ref, detail, receipt):
    directory = directory.resolve()
    directory.chmod(0o700)
    demo = demo_config()
    card = next(row for row in demo["cards"]
                if (metadata(row)["impuesto"], metadata(row)["jurisdiccion"]) == route)
    pin = {k: demo[k] for k in ("clients", "profiles")}
    pin.update(client=demo["client_id"], profile=demo["profile_id"],
               cuit=demo["profiles"][0]["cuit"], card=card["id"], period="2026-11",
               route=route, reference=ref, sequence="original", cards=[card])
    pin["reviewed_agenda_revision"] = select_case(**pin, fixture=True).agenda_revision
    write_pin(directory, pin)
    pdf(directory/"ddjj.pdf", detail)
    pdf(directory/"acuse.pdf", receipt)
    return pin


def write_pin(directory, pin):
    manifest = directory/"alcance.json"
    manifest.write_text(json.dumps(pin))
    manifest.chmod(0o600)


def ui(*, admin=True, loopback=True, authenticated=True):
    # Same pilot entry point and download control as a private Mac; only
    # synthetic CUIT and private temporary documents, no database or network.
    script = """
import streamlit as st
from am_hub_fiscal_pilot_ui import render
import am_hub_fiscal_intake_ui as ui
from unittest.mock import patch
original = ui.render
st.session_state["role"] = ROLE
st.session_state["logged_in"] = LOGGED
st.session_state["auth"] = LOGGED
st.session_state["username"] = "DEMO-ADMIN"
get = st.get_option
with patch.object(ui, "render", lambda s: original(s, fixture=True)):
    with patch.object(st, "get_option", side_effect=lambda k: ADDRESS if k == "server.address" else get(k)):
        render(st)
"""
    script = script.replace("ROLE", repr("admin_general" if admin else "client")).replace("LOGGED", repr(authenticated))
    script = script.replace("ADDRESS", repr("127.0.0.1" if loopback else "0.0.0.0"))
    return AppTest.from_string(script).run()


@pytest.mark.parametrize("route,suffix,ref,detail,receipt", CASES)
def test_grouped_iibb_archive_exact_gates(tmp_path, monkeypatch, route, suffix, ref, detail, receipt):
    directory = tmp_path.resolve()
    pin = make_case(directory, route, ref, detail, receipt)
    monkeypatch.setenv("AMHUB_FISCAL_LOCAL_CASE_DIR", str(directory))
    monkeypatch.delenv("AMHUB_FISCAL_LOCAL_IIBB_REVIEW", raising=False)
    # Existing IVA pilot remains available, but IIBB expansion is OFF.
    with pytest.raises(ValueError, match="Ruta no habilitada"):
        snapshot(directory, date(2026, 12, 24), fixture=True)
    app = ui()
    next(c for c in app.checkbox if "archivado en esta Mac" in c.label).check().run()
    app.checkbox[-1].check().run()
    assert len(app.get("download_button")) == 0

    monkeypatch.setenv("AMHUB_FISCAL_LOCAL_IIBB_REVIEW", "1")
    for blocked in (ui(admin=False), ui(loopback=False), ui(authenticated=False)):
        assert not any("archivado en esta Mac" in c.label for c in blocked.checkbox)
        assert all(b.proto.label != "Descargar expediente privado" for b in blocked.get("download_button"))
    app = ui()
    next(c for c in app.checkbox if "archivado en esta Mac" in c.label).check().run()
    app.checkbox[-1].check().run()
    assert not app.exception and len(app.get("download_button")) == 1
    inputs_before = {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in directory.iterdir()}
    with patch.object(st, "download_button", wraps=st.download_button) as download:
        app.run()
        assert download.call_args.args[2] == f"expediente-{suffix}-revision.zip"
        raw = download.call_args.args[1]
        app.run()
        assert raw == download.call_args.args[1]
    assert {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in directory.iterdir()} == inputs_before

    with ZipFile(BytesIO(raw)) as z:
        assert set(z.namelist()) == {"ddjj.pdf", "acuse.pdf", f"revision-{suffix}.json"}
        assert all(info.external_attr >> 16 == 0o600 for info in z.infolist())
        report = json.loads(z.read(f"revision-{suffix}.json"))
        assert report["filing"] == "document_match" and report["totals_correlated"]
        assert report["vep"] == report["fiscal_imputation"] == report["import_acceptance"] == "not_verified"
        assert report["notice_preview"] == "blocked_iibb_document_review_only"
        assert report["notice"] == "not_verified" and not report["zoho_draft_created"]
        assert not report["new_vep_allowed"] and not report["new_draft_allowed"]
        for token in (pin["cuit"], pin["reference"], pin["card"], pin["client"], pin["profile"]):
            assert token not in json.dumps(report)
        for label in ("ddjj","acuse"):
            data = z.read(label+".pdf")
            assert data == (directory/(label+".pdf")).read_bytes()
            assert sha256(data).hexdigest() == report["document_sha256"][label]
        docs = {"detail":z.read("ddjj.pdf"), "receipt":z.read("acuse.pdf")}
        # Even a manipulated balance label cannot turn a local IIBB review
        # into an IVA-style internal mail notice.
        assert package(dict(report, reported_balance="Saldo a favor informado"), docs)[1] is None
        assert package(dict(report, new_draft_allowed=True), docs) == (None,None)
        assert package(dict(report, import_acceptance="accepted"), docs) == (None,None)
        with pytest.raises(ValueError, match="respaldos"):
            package(report, dict(docs, receipt=docs["receipt"]+b"changed"))

    # Change transaction, represented CUIT, month, failed filing, or pair
    # bytes after the successful review. Every rerun recomputes; no cached ZIP.
    changes = [receipt.replace(ref, "9999999992"), receipt.replace("00-00000001-9", "00-00000002-7"),
               receipt.replace("2026 / 11", "2026 / 10").replace("2026-11", "2026-10"),
               receipt + "\nAnulada"]
    for changed in changes:
        assert changed != receipt
        pdf(directory/"acuse.pdf", changed)
        app.run()
        assert not app.get("download_button")
    pdf(directory/"acuse.pdf", receipt)
    write_pin(directory, dict(pin, reviewed_agenda_revision="f"*64))
    app.run()
    assert not app.get("download_button")
    write_pin(directory, dict(pin, sequence="rectificativa 1"))
    app.run()
    assert not app.get("download_button")

    # Another row in the projection for this *same* obligation is disallowed,
    # even if the original card ID is unique. An unrelated account is fine.
    other = dict(pin["cards"][0], id="DEMO-OTHER-CARD", cliente="DEMO-OTRA-CUENTA")
    write_pin(directory, dict(pin, cards=[*pin["cards"], other]))
    app.run()
    assert app.get("download_button")
    write_pin(directory, dict(pin, cards=[*pin["cards"], dict(other, cliente=pin["cards"][0]["cliente"], estado="Finalizada")]))
    app.run()
    assert not app.get("download_button")

    write_pin(directory, pin)
    # The narrow one-page parser cannot certify a second unparsed page.
    from pypdf import PdfReader, PdfWriter
    original = PdfReader(directory/"ddjj.pdf")
    doubled = PdfWriter()
    doubled.add_page(original.pages[0])
    doubled.add_page(original.pages[0])
    doubled.write(directory/"ddjj.pdf")
    app.run()
    assert not app.get("download_button")
    pdf(directory/"ddjj.pdf", detail)
    # Different names for the same bytes are not two independent documents.
    (directory/"acuse.pdf").write_bytes((directory/"ddjj.pdf").read_bytes())
    app.run()
    assert not app.get("download_button")


def test_sifere_missing_row_and_nonpayable_aggregate_stop_archive(tmp_path, monkeypatch):
    route, _, ref, detail, receipt = CASES[1]
    directory = tmp_path.resolve()
    make_case(directory, route, ref, detail, receipt)
    monkeypatch.setenv("AMHUB_FISCAL_LOCAL_IIBB_REVIEW", "1")
    for invalid in (
        detail.replace("totales $ 170,00", "totales $ 175,00"),
        detail.replace("totales $ 170,00", "otra jurisdiccion $ 10,00  $ 0,00\ntotales $ 170,00"),
        detail + "\nRechazada",
    ):
        pdf(directory/"ddjj.pdf", invalid)
        report = snapshot(directory, date(2026, 12, 24), fixture=True)
        assert not report["totals_correlated"]
        assert report["preparation"] != "review_notice"
