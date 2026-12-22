import json

import pytest

from am_hub_fiscal_ccma_ticket import demo_record, issue, review_request, run


KEY = b"f" * 32


def test_ticket_rejects_alteration_expiry_and_other_holder(tmp_path):
    tmp_path.chmod(0o700)
    original = issue(review_request(), key=KEY, now=100)
    with pytest.raises(ValueError):
        run(original.replace(b"2026-12", b"2026-11"), tmp_path, key=KEY, now=100, record=demo_record())
    with pytest.raises(ValueError):
        run(original, tmp_path, key=KEY, now=700, record=demo_record())
    assert not list(tmp_path.iterdir())
    with pytest.raises(ValueError):
        issue(dict(review_request(), client="OTHER"), key=KEY, now=100)
    result = run(original, tmp_path, key=KEY, now=100, record=dict(demo_record(), cuit="00000000099"))
    assert result["state"] == "needs_review" and result["draft"] == "blocked"


def test_reopen_and_export_cli(tmp_path, capsys):
    from scripts.fiscal_ccma_ticket_fixture import main

    tmp_path.chmod(0o700)
    request = tmp_path / "request.json"
    request.write_text(json.dumps(review_request()))
    args = ["--reviewed-fixture", str(request), "--private-spool", str(tmp_path.resolve())]
    main(args)
    first = json.loads(capsys.readouterr().out)
    assert first["vep"] == "existing_pending" and first["payment"] == "unverified"
    assert first["draft"] == "not_authorized" and first["replay"] is False
    main(args)
    assert json.loads(capsys.readouterr().out) == dict(first, replay=True)


@pytest.mark.parametrize("role,enabled,visible", [
    ("admin_general", None, False), ("equipo", "1", False), ("admin_general", "1", True),
])
def test_export_only_for_admin_with_preview_flag(monkeypatch, role, enabled, visible):
    from streamlit.testing.v1 import AppTest

    monkeypatch.delenv("AMHUB_FISCAL_CCMA_TICKET_PREVIEW", raising=False)
    if enabled:
        monkeypatch.setenv("AMHUB_FISCAL_CCMA_TICKET_PREVIEW", enabled)
    app = AppTest.from_string(
        "import streamlit as st\n"
        "from am_hub_fiscal_pilot_ui import render\n"
        f"st.session_state.role = {role!r}\n"
        "render(st)\n"
    ).run(timeout=15)
    assert not app.exception
    assert bool([e for e in app.expander if e.label == "Orden de consulta CCMA · prueba"]) == visible
    assert not any("Exportar solicitud de prueba" in e.proto.label for e in app.get("download_button"))
    if visible:
        next(c for c in app.checkbox if c.label == "Revisé el alcance de esta orden de prueba").check().run()
        assert any("Exportar solicitud de prueba" in e.proto.label for e in app.get("download_button"))
