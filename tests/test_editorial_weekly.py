from datetime import date

import pytest
from sqlalchemy import create_engine

from am_hub_editorial import META, Access, Conflict, Editorial
from am_hub_editorial_weekly import approved_link, batch_input, day_groups, enabled


def test_pilot_and_paste(monkeypatch):
    monkeypatch.delenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS", raising=False)
    assert not enabled("Cuenta Piloto QA")
    monkeypatch.setenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS", " cuenta piloto qa | Otra cuenta QA ")
    assert enabled("Cuenta Piloto QA")
    assert not enabled("Otro estudio")
    rows = batch_input("21/12/2026 | IG | Historia | Fin de año | https://canva.link/example | 12:30\n2026-12-23\tLinkedIn\tPlaca\tCierre")
    assert rows[0]["format"] == "Story"
    assert rows[0]["scheduled"] == "2026-12-21T12:30-03:00"
    assert rows[1]["scheduled"] == "2026-12-23T10:00-03:00"
    with pytest.raises(ValueError, match=r"Fila 2:"):
        batch_input("2026-12-23|IG|Placa|Válido\n2026-12-24|Instagram|Historia|Inválido|http://canva.com")
    with pytest.raises(ValueError):
        batch_input("2026-12-23|IG|Placa|Test|https://canva.com|10:00+03:00")


def test_week_review_and_duplicate_rollback():
    engine = create_engine("sqlite://")
    META.create_all(engine)
    name = "Cuenta Piloto QA"
    staff = Editorial(engine, Access("Equipo", "staff", (name,)), name)
    client = Editorial(engine, Access("Cliente", "cliente", (name,)), name)
    other = Editorial(engine, Access("Otro", "cliente", ("Otro",)), "Otro")
    rows = batch_input("21/12/2026|Instagram|Story|A|https://canva.link/example\n2026-12-23|LinkedIn|Placa|B|https://canva.link/another")
    assert staff.create_drafts(rows) == 2
    with pytest.raises(Conflict):
        staff.create_drafts([dict(rows[0], title="This row should roll back"), rows[1]])
    assert len(staff.pieces()) == 2
    with pytest.raises(PermissionError):
        client.create_drafts(rows)
    assert not client.pieces()
    staff.transition([(p["id"], p["revision"]) for p in staff.pieces()], "Enviado")
    a, b = client.pieces()
    assert not approved_link(a)
    assert not other.pieces()
    client.transition([(a["id"], a["revision"])], "Aprobado")
    client.transition([(b["id"], b["revision"])], "Cambios solicitados", "Cambiar el cierre")
    a2, b2 = client.pieces()
    assert approved_link(a2) == rows[0]["url"]
    assert b2["state"] == "Cambios solicitados" and not approved_link(b2)
    groups = [p for _, p in day_groups(client.pieces(), date(2026,12,21), date(2026,12,27))]
    assert list(map(len, groups)) == [1,0,1,0,0,0,0]
    staff.save_piece(dict(rows[0], title="Versión nueva"), a2["id"], a2["revision"])
    assert not approved_link(client.pieces()[0])


def test_batch_media_stays_private_until_shared():
    from test_editorial import PNG
    engine = create_engine("sqlite://")
    META.create_all(engine)
    name = "Cuenta Piloto QA"
    staff = Editorial(engine, Access("Equipo", "staff", (name,)), name)
    client = Editorial(engine, Access("Cliente", "cliente", (name,)), name)
    rows = batch_input("21/12/2026|IG|Historia|Saludo||14:30||saludo.png")
    with pytest.raises(ValueError, match="coincidir"):
        staff.create_drafts(rows)
    with pytest.raises(ValueError, match="JPG"):
        staff.create_drafts(rows, {"saludo.png": ("saludo.png", "image/png", b"wrong-format")})
    assert not staff.pieces()
    staff.create_drafts(rows, {"saludo.png": ("saludo.png", "image/png", PNG)})
    ident = staff.pieces()[0]["id"]
    assert not client.asset(ident, 1)
    staff.transition([(ident, 1)], "Enviado")
    assert client.asset(ident, 1).payload == PNG


def test_private_calendar_setting_is_tenant_specific_admin_only_and_audited(monkeypatch):
    from am_hub_editorial_service_plan import service_card
    from am_hub_editorial_weekly import calendar_pilot, configure_calendar
    monkeypatch.delenv("AM_HUB_EDITORIAL_WEEKLY_CLIENTS", raising=False)
    engine = create_engine("sqlite://")
    META.create_all(engine)
    name = "Cuenta Piloto QA"
    admin = Editorial(engine, Access("Admin", "staff", (name,)), name)
    staff = Editorial(engine, Access("Staff", "staff", (name,)), name)
    client = Editorial(engine, Access("Cliente", "cliente", (name,)), name)
    other = Editorial(engine, Access("Otra cuenta", "cliente", ("Otra",)), "Otra")
    assert calendar_pilot(admin) == (0, False)
    with pytest.raises(PermissionError):
        configure_calendar(staff, 0, True)
    admin.calendar_admin_check = lambda: True
    configure_calendar(admin, 0, True)
    assert calendar_pilot(client) == (1, True)
    assert calendar_pilot(other) == (0, False)
    assert service_card(client) == (None, None)
    with pytest.raises(PermissionError):
        configure_calendar(client, 1, False)
    with pytest.raises(Conflict):
        configure_calendar(admin, 0, False)
    configure_calendar(admin, 1, False)
    assert calendar_pilot(client) == (2, False)
    with engine.connect() as conn:
        _, doc = admin._read(conn, "service_card", "weekly_calendar")
    assert [e["enabled"] for e in doc["history"]] == [True, False]
    assert all(e["actor"] == "Admin" for e in doc["history"])
