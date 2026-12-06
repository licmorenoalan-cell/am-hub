import base64
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine

from am_hub_editorial import (
    META, TZ, Access, Conflict, Editorial, contract_progress, lead_days, now,
    planned_piece, quota_rows, report_snapshot, valid_url, week_start,
)

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR3sAAAAASUVORK5CYII=")


@pytest.fixture
def accounts(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    META.create_all(engine)
    return (Editorial(engine, Access("Equipo", "staff", ("Cuenta A",)), "Cuenta A"),
            Editorial(engine, Access("A", "cliente", ("Cuenta A",)), "Cuenta A"),
            Editorial(engine, Access("B", "cliente", ("Cuenta B",)), "Cuenta B"))


def fields(title="Pieza de prueba", day=None, channel="Instagram", fmt="Feed"):
    return planned_piece(title, day or now()+timedelta(days=7), channel, fmt, "Copy de prueba")


def selections(repo):
    return [(p["id"], p["revision"]) for p in repo.pieces()]


def test_tenant_scope_and_asset_policy(accounts):
    staff, client, other = accounts
    ident = staff.save_piece(fields(), media=("prueba.png", "image/png", PNG))
    with pytest.raises(PermissionError):
        Editorial(staff.engine, staff.access, "Cuenta B")
    with pytest.raises(PermissionError):
        client.save_piece(fields())
    assert client.pieces() == []
    assert client.asset(ident, 1) is None
    assert other.asset(ident, 1) is None
    staff.transition(selections(staff), "Enviado")
    assert client.asset(ident, 1).payload == PNG
    assert other.asset(ident, 1) is None
    assert other.pieces() == []
    with pytest.raises(Conflict):
        other.transition([(ident, client.pieces()[0]["revision"])], "Aprobado")
    p = staff.pieces()[0]
    staff.save_piece(fields("versión privada"), ident, p["revision"], keep_media=False)
    assert client.pieces()[0]["title"] == "Pieza de prueba"
    assert client.asset(ident, 1).payload == PNG
    assert client.asset(ident, 2) is None


def test_versioned_state_machine_and_review_batch(accounts):
    staff, client, _ = accounts
    one, two = (staff.save_piece(fields(t)) for t in ("Primera", "Segunda"))
    with pytest.raises(ValueError):
        staff.transition(selections(staff), "Programado")
    staff.transition(selections(staff), "Enviado")
    with pytest.raises(ValueError):
        client.transition(selections(client), "Cambios solicitados", "  ")
    with pytest.raises(PermissionError):
        staff.transition(selections(client), "Aprobado")
    old = dict(selections(client))
    client.transition([(two, old[two])], "Cambios solicitados", "Ajustar copy")
    with pytest.raises(Conflict):
        client.transition(list(old.items()), "Aprobado")
    assert next(p for p in client.pieces() if p["id"] == one)["state"] == "Enviado"
    client.transition([(one, old[one])], "Aprobado")
    staff.transition([(one, dict(selections(staff))[one])], "Programado")
    p = next(p for p in staff.pieces() if p["id"] == one)
    assert p["state"] == "Programado" and not p.get("published_at")
    staff.save_piece(fields("Revisión nueva"), one, p["revision"])
    with pytest.raises(Conflict):
        client.transition([(one, old[one])], "Aprobado")
    visible = next(p for p in client.pieces() if p["id"] == one)
    assert visible["state"] == "Revisión cerrada" and not visible["review_open"]
    assert any("invalidada" in e["action"] for e in visible["history"])
    assert "Revisión nueva" not in str(visible)
    with pytest.raises(ValueError):
        staff.transition([(one, dict(selections(staff))[one])], "Publicado", published_at=now())
    staff.transition([(one, dict(selections(staff))[one])], "Enviado")
    client.transition([(one, dict(selections(client))[one])], "Aprobado")
    with pytest.raises(ValueError):
        staff.transition([(one, dict(selections(staff))[one])], "Publicado", published_at=now()+timedelta(days=1))
    staff.transition([(one, dict(selections(staff))[one])], "Publicado", published_at=now())
    p = next(p for p in staff.pieces() if p["id"] == one)
    assert p["state"] == "Publicado" and p["published_at"]
    with pytest.raises(ValueError):
        staff.save_piece(fields("No sobrescribir"), one, p["revision"])


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "https://a.example@b.example/", "http://canva.com",
                                 "https://127.0.0.1/", "https://foo.local/a", "https://foo.com:8080/a",
                                 "https://foo.com/a\nb", "https://foo.com\\@bar.com"])
def test_links(bad):
    with pytest.raises(ValueError):
        valid_url(bad)
    assert valid_url("https://www.canva.com/design/example/view").startswith("https")


def test_legacy_copy_is_idempotent_and_file_checks(accounts):
    staff, _, _ = accounts
    with pytest.raises(ValueError):
        staff.save_piece(fields(), media=("fake.png", "image/png", b"fake"))
    p = staff.import_legacy(fields(), "CON-1")
    with pytest.raises(Conflict):
        staff.import_legacy(fields(), "CON-1")
    staff.save_piece(fields("corregido"), p, staff.pieces()[0]["revision"])
    assert staff.pieces()[0]["legacy_id"] == "CON-1"


def test_dates_quota_and_missing_states(accounts):
    assert week_start(date(2026, 12, 1)) == date(2026, 11, 30)
    cfg = {"days": 3, "contract": True, "start": "2026-12-31"}
    assert lead_days(cfg, date(2027, 1, 30)) == 3
    assert lead_days(cfg, date(2027, 1, 31)) == 7
    cfg["start"] = "2026-10-01"
    pieces = [
        dict(fields(day=datetime(2026, 11, 30, 19, tzinfo=TZ)), number=2,
             state="Publicado", published_at="2026-12-01T19:00-03:00"),
        dict(fields(day=datetime(2026, 12, 2, 10, tzinfo=TZ)), number=1, state="Programado"),
        dict(fields(day=datetime(2026, 12, 2, 10, tzinfo=TZ), channel="Facebook"), number=1, state="Borrador"),
    ]
    low, high = date(2026, 12, 1), date(2026, 12, 31)
    rows = quota_rows(pieces, low, high, cfg)
    assert next(r for r in rows if r["canal"] == "Instagram") == dict(
        canal="Instagram", formato="Feed", planificado=1, publicado=1, pendiente=1)
    targets = contract_progress(pieces, low, high, cfg)
    assert any(t[0].startswith("Facebook") and "sin cuota adicional" in t[3] for t in targets)
    assert any("ventana parcial" in t[3] for t in targets)


def test_regeneration_sharing_metrics_and_pdf(accounts, tmp_path):
    from am_hub_editorial_ui import render_pdf
    staff, client, other = accounts
    staff.save_piece(fields("BORRADOR SECRETO", datetime(2026, 12, 16, 10, tzinfo=TZ)))
    legacy = [{"id": "x", "tema": "Histórica", "fecha": "2026-12-01", "estado": "Publicado"}]
    campaigns = [{"id": "C", "campania": "Sin mes"}, {"id": "B", "campania": "Con mes", "mes": "2026-12"}]
    auto = report_snapshot("2026-12", staff.pieces(), {}, legacy*2, campaigns*2, [], [], [{"mes":"2026-11"}])
    assert len(auto["legacy"]) == len(auto["campaigns"]) == auto["undated_campaigns"] == 1
    assert auto["calendar"][0]["publicado"] == 0
    staff.save_report("2026-12", 0, "regenerate", auto=auto)
    staff.save_report("2026-12", 1, "edit", notes="Observación única", manual=[])
    staff.save_report("2026-12", 2, "regenerate", auto=auto)
    assert staff.reports()[0][2]["draft"]["notes"] == "Observación única"
    staff.save_report("2026-12", 3, "close", notes="Edición final", manual=[])
    assert client.reports() == []
    staff.save_report("2026-12", 4, "share", version=1)
    staff.save_report("2026-12", 5, "regenerate", auto=dict(auto, missing=["NUEVO"]))
    assert other.reports() == []
    shared = client.reports()[0][2]["closed"][0]
    assert shared["notes"] == "Edición final"
    assert "NUEVO" not in str(shared)
    assert "BORRADOR SECRETO" not in str(shared) and "Histórica" not in str(shared)
    pdf = render_pdf("Cuenta A", "2026-12", shared)
    assert pdf[:5] == b"%PDF-" and len(pdf) > 1000


def test_client_report_rejects_direct_writes(accounts):
    _, client, _ = accounts
    with pytest.raises(PermissionError):
        client.save_report("2026-12", 0, "regenerate", auto={})


def test_historical_metrics_keep_original_period_and_do_not_sum():
    source = dict(id="rep-1", mes="2026-12", estado="Disponible", alcance="153",
                  consultas="0", inversion="", interacciones="Sin dato")
    def summary(prior):
        return report_snapshot("2026-12", [], {}, [], [], [], [], prior)
    assert summary([source, source])["metrics"] == [("Alcance", "153"), ("Consultas", "0")]
    assert summary([dict(source, estado="Borrador")])["metrics"] == []
    assert summary([dict(source, mes="2026-11")])["metrics"] == []
    assert summary([source, dict(source, id="rep-2")])["metrics"] == []
