import base64
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine

from am_hub_editorial import (
    META, TZ, Access, Conflict, Editorial, contract_progress, lead_days, now,
    planned_piece, quota_rows, report_snapshot, valid_url, week_start,
)

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR3sAAAAASUVORK5CYII=")


def test_tracking_week_separates_undated_and_retains_finalized_history():
    from am_hub_editorial_tracking_people import tracking_groups
    from am_hub_editorial_workspace import tracking_date
    rows = [
        dict(due="2026-12-07", state="Pendiente"),
        dict(due="2026-12-13", state="Finalizada"),
        dict(due="2026-12-14", state="Pendiente"),
        dict(due="", state="En curso"),
        dict(due="", state="Finalizada"),
    ]
    groups = dict(tracking_groups(rows, (date(2026, 12, 7), date(2026, 12, 13))))
    assert list(groups.values()) == [rows[:2], rows[3:4], rows[4:]]
    assert dict(tracking_groups(rows, None))["Con vencimiento"] == rows[:3]
    assert tracking_date(rows[0], date(2026, 12, 8))[0].endswith("Vencida")
    assert tracking_date(rows[1], date(2026, 12, 14))[0] == "13/12/2026"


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
    from am_hub_editorial_workspace import render_pdf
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


def test_strategy_snapshots_private_fields_and_piece_link(accounts):
    staff, client, other = accounts
    period = "2026-12"
    plan = dict(objective="Posicionamiento", audience="Empresas", owners="Equipo interno", inputs="No compartir")
    staff.save_strategy(period, 0, plan, {"2026-11-30": {"Instagram": "Guía del mes"}})
    assert not client.strategies()
    staff.share_strategy(period, 1)
    staff.save_strategy(period, 2, dict(plan, objective="Nuevo borrador"), {})
    assert client.strategies()[period][1]["objective"] == "Posicionamiento"
    assert "owners" not in client.strategies()[period][1] and not other.strategies()
    with pytest.raises(Conflict):
        staff.share_strategy(period, 2)
    with pytest.raises(PermissionError):
        client.save_strategy(period, 3, plan, {})
    with pytest.raises(ValueError):
        staff.save_strategy(period, 3, plan, {"2026-12-03": {"Instagram": "No es lunes"}})
    staff.save_piece(dict(fields(day=datetime(2026, 12, 3, tzinfo=TZ)), strategy=period))
    assert staff.pieces()[0]["strategy"] == period and not client.pieces()
    with pytest.raises(ValueError):
        staff.save_piece(dict(fields(day=datetime(2027, 1, 3, tzinfo=TZ)), strategy=period))


def test_jornada_plan_real_and_material_dedup(accounts, monkeypatch):
    staff, client, other = accounts
    monkeypatch.setattr("am_hub_editorial.now", lambda: datetime(2027, 1, 9, 13, tzinfo=TZ))
    data = dict(title="Jornada ficticia", owner="Equipo demo", mode="Presencial", state="Propuesta",
                start="2026-12-27T10:00", end="2026-12-27T13:00", location="Privada",
                agenda="Una entrevista", material_id="mat-1")
    with pytest.raises(ValueError):
        staff.save_shoot(0, dict(data, end=data["start"]))
    ident = staff.save_shoot(0, data)
    assert not client.shoots()
    staff.share_shoot(ident, 1)
    assert "location" not in client.shoots()[0][2] and "owner" not in client.shoots()[0][2] and not other.shoots()
    with pytest.raises(ValueError):
        staff.save_shoot(0, data)
    with pytest.raises(ValueError):
        staff.save_shoot(2, dict(data, state="Reprogramada"), ident)
    staff.save_shoot(2, dict(data, state="Reprogramada", end="2026-12-27T14:00"), ident)
    assert client.shoots()[0][2]["state"] == "Propuesta"
    with pytest.raises(ValueError):
        staff.save_shoot(3, dict(data, state="Realizada", actual="2027-02-01"), ident)
    staff.save_shoot(3, dict(data, state="Realizada", actual="2027-01-04", location_shared=True), ident)
    assert not staff.shoots()[0][2]["shared_current"]
    staff.share_shoot(ident, 4)
    assert client.shoots()[0][2]["location"] == "Privada"
    for month in ("2026-12", "2027-01"):
        r = report_snapshot(month, [], {}, [], [], [], [dict(id="mat-1", fecha_entrega=month+"-05")], [],
                            shoots=staff.shoots())
        assert r["recordings"] == [] and r["calendar"] == [] and len(r["shoots"]) == 1
        assert bool(r["shoots"][0]["real"]) == (month == "2027-01")


def test_editorial_account_allowlist(monkeypatch):
    from am_hub_editorial_workspace import editorial_enabled
    monkeypatch.setenv("AM_HUB_EDITORIAL_V2", "1")
    monkeypatch.setenv("AM_HUB_EDITORIAL_CLIENTS", " Me\u0301ndez ")
    assert editorial_enabled("Méndez")
    assert not editorial_enabled("Mendez") and not editorial_enabled("Otra")
    monkeypatch.setenv("AM_HUB_EDITORIAL_CLIENTS", "")
    assert not editorial_enabled("Méndez")


def test_visible_tracking_progress_requests_and_private_attachment(accounts):
    from am_hub_editorial_tracking_people import (
        list_tracking, respond_tracking, save_tracking, share_tracking, tracking_asset,
    )
    staff, client, other = accounts
    fields = ("Guía de aplicación digital de la marca", "En curso", None,
              "Revisar referencias", "", "2026-12-15", "Adjuntá una referencia.")
    ident = save_tracking(staff, *fields)
    assert list_tracking(client) == list_tracking(other) == []
    with pytest.raises(PermissionError):
        save_tracking(client, *fields)
    with pytest.raises(Conflict):
        respond_tracking(client, ident, 1, note="Todavía privado")
    share_tracking(staff, ident, 1)
    with pytest.raises(Conflict):
        respond_tracking(other, ident, 2, note="Otra cuenta")
    with pytest.raises(ValueError):
        respond_tracking(client, ident, 2, url="javascript:alert(1)")
    with pytest.raises(ValueError):
        respond_tracking(client, ident, 2, media=("fake.png", b"not an image"))
    respond_tracking(client, ident, 2, note="Referencia enviada", url="https://example.org/brand",
                     media=("mi-ruta/archivo.png", PNG))
    assert list_tracking(client)[0]["progress"] is None
    assert list_tracking(staff)[0]["received"]
    assert tracking_asset(staff, ident, 1).payload == PNG
    assert tracking_asset(other, ident, 1) is None
    assert client.asset(ident, 1) is None
    with pytest.raises(ValueError):
        respond_tracking(client, ident, 3, note="Duplicado")
    save_tracking(staff, *fields[:2], 50, *fields[3:], ident=ident, expected=3)
    assert list_tracking(client)[0]["progress"] is None
    share_tracking(staff, ident, 4)
    assert list_tracking(client)[0]["progress"] == 50 and list_tracking(client)[0]["received"]
    share_tracking(staff, ident, 5, reopen=True)
    assert not list_tracking(client)[0]["received"]
    respond_tracking(client, ident, 6, note="Segunda entrega")
    assert len(list_tracking(staff)[0]["answers"]) == 2


def test_tracking_staff_resources_are_private_until_explicitly_shared(accounts):
    from am_hub_editorial_tracking_people import (
        list_tracking, save_tracking, share_tracking, tracking_resource_asset,
    )
    staff, client, other = accounts
    fields = ("Guía de ejemplo", "En curso", 10, "", "", "", "")
    ident = save_tracking(staff, *fields, resource_additions=(
        ("Documento interno", "", ("guia.png", PNG)),
        ("Enlace interno", "https://example.org/interno", None),
    ))
    file, link = list_tracking(staff)[0]["resources"]
    assert file["id"] != link["id"]
    assert tracking_resource_asset(staff, ident, file["id"]).payload == PNG
    assert tracking_resource_asset(other, ident, file["id"]) is None
    assert tracking_resource_asset(client, ident, file["id"]) is None
    assert tracking_resource_asset(staff, "otra-tarjeta", file["id"]) is None
    share_tracking(staff, ident, 1)
    assert "resources" not in list_tracking(client)[0]
    edits = {file["id"]: ("Guía aprobada", True, ""),
             link["id"]: ("Enlace interno", False, "https://example.org/editado")}
    save_tracking(staff, *fields, ident=ident, expected=2, resource_edits=edits)
    assert "resources" not in list_tracking(client)[0]
    with pytest.raises(ValueError, match="Confirmá"):
        share_tracking(staff, ident, 3)
    share_tracking(staff, ident, 3, confirm_resources=True)
    assert list_tracking(staff)[0]["resources"][1]["url"] == "https://example.org/editado"
    assert [r["label"] for r in list_tracking(client)[0]["resources"]] == ["Guía aprobada"]
    assert tracking_resource_asset(client, ident, file["id"]).payload == PNG
    assert list_tracking(other) == []
    save_tracking(staff, *fields, ident=ident, expected=4, resource_edits={})
    assert tracking_resource_asset(client, ident, file["id"]).payload == PNG
    share_tracking(staff, ident, 5)
    assert "resources" not in list_tracking(client)[0]
    assert tracking_resource_asset(client, ident, file["id"]) is None
    assert tracking_resource_asset(staff, ident, file["id"]) is None
    with pytest.raises(ValueError):
        save_tracking(staff, *fields, ident=ident, expected=6,
                      resource_additions=(("No válido", "http://example.org", None),))
    with pytest.raises(PermissionError):
        save_tracking(client, *fields, ident=ident, expected=6, resource_edits={})


def test_tracking_responsible_scope_and_legacy(accounts):
    from am_hub_editorial_tracking_people import list_tracking, save_tracking, share_tracking, tracking_people
    staff, client, other = accounts
    users = {
        "alan": dict(name="Alan Moreno", role="admin_general"),
        "team": dict(name="Equipo asignado", role="equipo"),
        "outside": dict(name="Otro equipo", role="equipo"),
        "a1": dict(name="Primer perfil", role="cliente", cliente="Cuenta A"),
        "a2": dict(name="Segundo perfil", role="cliente", cliente="Cuenta A"),
        "b": dict(name="Otro cliente", role="cliente", cliente="Cuenta B"),
    }
    assignments = [
        dict(username="team", cliente="Cuenta A", activo="Sí"),
        dict(username="outside", cliente="Cuenta A", activo="No"),
        dict(username="b", cliente="Cuenta A", activo="Sí"),
    ]
    staff.tracking_people = lambda: tracking_people(staff.client, users, assignments)
    assert set(staff.tracking_people()) == {"alan", "team", "a1", "a2"}
    legacy = dict(title="Existente", type="Extraordinaria", state="Pendiente", progress=None,
                  step="", owner="AM", due="", request_text="", updated="2026-12-06T00:00:00")
    with staff.engine.begin() as conn:
        staff._save(conn, "tracking", "legacy", 0, dict(draft=legacy, shared=legacy))
    fields = ("Existente", "Pendiente", None, "")
    for blocked in ("outside", "b", "unknown"):
        with pytest.raises(ValueError, match="responsable activo"):
            save_tracking(staff, *fields, blocked, "", "", ident="legacy", expected=1)
    save_tracking(staff, *fields, "a2", "", "", ident="legacy", expected=1)
    assert list_tracking(staff)[0]["responsible"] == "a2"
    assert list_tracking(staff)[0]["type"] == "Extraordinaria"
    assert "responsible" not in list_tracking(client)[0]
    share_tracking(staff, "legacy", 2)
    assert list_tracking(client)[0]["responsible"] == "a2"
    assert list_tracking(other) == []
    users.pop("a2")
    with pytest.raises(ValueError, match="responsable activo"):
        save_tracking(staff, *fields, "a2", "", "", ident="legacy", expected=3)
