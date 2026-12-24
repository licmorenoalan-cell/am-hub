from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import sys

import pytest
from reportlab.pdfgen import canvas

from am_hub_fiscal_iva_portal_handoff import FLAG, VIEW, review
from am_hub_fiscal_supervised_intake import Case
from test_fiscal_iva_local_check import ACK, DDJJ


CASE = Case("DEMO-card", "00000000019", "2026-11", ("IVA", "NACIONAL"),
            date(2026, 12, 21), "9999999990", "original", "a" * 64)


def pdf(path, content):
    doc = canvas.Canvas(str(path))
    doc.setFont("Courier", 8)
    for i, line in enumerate(content.splitlines()):
        doc.drawString(20, 790 - i * 14, line)
    doc.save()
    path.chmod(0o600)
    return sha256(path.read_bytes()).hexdigest()


def observation(directory, row):
    path = directory / "consulta-iva.json"
    path.write_text(json.dumps(row))
    path.chmod(0o600)
    return path


@pytest.fixture
def intake(tmp_path, monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    directory = tmp_path.resolve()
    directory.chmod(0o700)
    now = datetime.now(timezone.utc)
    row = dict(view=VIEW, status="presentada", cuit=CASE.cuit, period=CASE.period,
               reference=CASE.reference, sequence=CASE.sequence, observed_at=now.isoformat(),
               ddjj_sha256=pdf(directory / "ddjj.pdf", DDJJ),
               acuse_sha256=pdf(directory / "acuse.pdf", ACK))
    observation(directory, row)
    return directory, row, now


def test_existing_cli_returns_only_documentary_status(intake, monkeypatch, capsys):
    from scripts import fiscal_supervised_intake as cli

    directory, row, _ = intake
    saved = {p.name: p.read_bytes() for p in directory.iterdir()}
    monkeypatch.setattr(cli, "private_case", lambda scope: CASE if scope == directory else pytest.fail())
    monkeypatch.setattr(sys, "argv", ["intake", "--private-dir", str(directory), "--iva-portal-handoff"])
    cli.main()
    out = capsys.readouterr().out
    assert json.loads(out) == dict(state="portal_pair_reviewed", source="operator_observed",
                                   presentation="document_match", totals_correlated=True,
                                   reported_balance="Saldo a favor informado",
                                   payment="not_verified", vep="not_verified", draft="not_authorized")
    assert not any(row[k] in out for k in ("cuit", "reference", "ddjj_sha256", "acuse_sha256"))
    cli.main()
    assert capsys.readouterr().out == out
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == saved


@pytest.mark.parametrize("key,value", [
    ("view", "SIFERE"), ("status", "sesión vencida"), ("status", "CAPTCHA"),
    ("status", "MFA"), ("status", "borrador"), ("cuit", "00000000027"),
    ("period", "2026-10"), ("reference", "9999999991"), ("sequence", "rectificativa 1"),
    ("observed_at", "2026-01-01T00:00:00"), ("ddjj_sha256", "0" * 64),
])
def test_observation_must_match_exactly(intake, key, value):
    directory, row, now = intake
    observation(directory, dict(row, **{key: value}))
    with pytest.raises(ValueError):
        review(CASE, directory, now=now)


def test_off_expiration_future_and_wrong_pdf_even_with_matching_hash(intake, monkeypatch):
    directory, row, now = intake
    monkeypatch.delenv(FLAG)
    with pytest.raises(PermissionError):
        review(CASE, directory, now=now)
    monkeypatch.setenv(FLAG, "1")
    for clock in (now - timedelta(seconds=1), now + timedelta(minutes=16)):
        with pytest.raises(ValueError):
            review(CASE, directory, now=clock)
    wrong = pdf(directory / "acuse.pdf", ACK.replace("9999999990", "9999999991"))
    observation(directory, dict(row, acuse_sha256=wrong))
    with pytest.raises(ValueError):
        review(CASE, directory, now=now)


def test_missing_or_insecure_inputs_fail_closed(intake):
    directory, row, now = intake
    path = observation(directory, row)
    path.chmod(0o644)
    with pytest.raises(ValueError):
        review(CASE, directory, now=now)
    path.chmod(0o600)
    (directory / "acuse.pdf").unlink()
    with pytest.raises(OSError):
        review(CASE, directory, now=now)
