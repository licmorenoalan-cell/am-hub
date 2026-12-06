from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine

from am_hub_editorial import Access, Conflict, Editorial, META, TZ, now, week_start
from am_hub_editorial_ideas import change_ideas, idea_context, idea_reference, idea_rows, parse_idea_batch, save_idea_context


def account_pair(name="Cuenta A"):
    engine = create_engine("sqlite://")
    META.create_all(engine)
    return (Editorial(engine, Access("Lali", "staff", (name,)), name),
            Editorial(engine, Access("Cliente", "cliente", (name,)), name),
            Editorial(engine, Access("Otro", "staff", ("Cuenta B",)), "Cuenta B"))


def sample(**overrides):
    return dict({"title": "Una guía de prueba", "angle": "Qué cambia", "copy": "Bajada ficticia",
                 "source": "https://www.argentina.gob.ar/pagina", "source_date": now().date().isoformat(),
                 "jurisdiction": "Nación", "channel": "Instagram", "format": "Carrusel"}, **overrides)


def test_private_workflow_and_source_survives_version():
    staff, client, other = account_pair()
    monday = week_start(now().date())
    week = monday.isoformat()
    change_ideas(staff, week, 0, "add", additions=[sample(), sample(title="Otra propuesta")], origin="IA")
    assert staff.pieces() == client.pieces() == []
    assert idea_rows(other, week) == (0, [])
    assert not idea_rows(staff, (monday + timedelta(days=7)).isoformat())[1]
    with pytest.raises(PermissionError):
        idea_rows(client, week)
    rid, discard = [r["id"] for r in idea_rows(staff, week)[1]]
    with pytest.raises(ValueError, match="tema"):
        change_ideas(staff, week, 1, "add", additions=[sample(title="Una guía de prueba!")])
    change_ideas(staff, week, 1, "edit", ident=rid, changes=sample(copy="Nueva bajada"))
    change_ideas(staff, week, 2, "discard", ident=discard)
    when = datetime.combine(monday, datetime.min.time(), TZ)
    with pytest.raises(ValueError, match="revisión"):
        change_ideas(staff, week, 3, "convert", ident=rid, scheduled=when)
    with pytest.raises(ValueError, match="semana"):
        change_ideas(staff, week, 3, "convert", ident=rid, scheduled=when+timedelta(days=7), reviewed=True)
    piece = change_ideas(staff, week, 3, "convert", ident=rid, scheduled=when, reviewed=True,
                         changes={"channel": "LinkedIn", "format": "Feed"})
    row = staff.pieces()[0]
    assert row["id"] == piece and row["state"] == "Borrador" and row["copy"] == "Nueva bajada"
    assert row["format"] == "Feed" and client.pieces() == other.pieces() == []
    assert idea_reference(staff, piece)["source"] == sample()["source"]
    assert idea_reference(other, piece) is None
    with pytest.raises(PermissionError):
        idea_reference(client, piece)
    with pytest.raises(Conflict):
        change_ideas(staff, week, 4, "convert", ident=rid, scheduled=when, reviewed=True)
    staff.save_piece(dict(row, title="Versión nueva"), ident=piece, expected=row["revision"])
    assert idea_reference(staff, piece)["source_date"] == sample()["source_date"]
    with pytest.raises(ValueError, match="hasta 3"):
        change_ideas(staff, week, 4, "add", additions=[sample(title="Tercera"), sample(title="Cuarta")], origin="IA")


def test_context_batch_and_fiscal_validation():
    staff, client, _ = account_pair("Estudio Méndez & Asociados")
    monday = week_start(now().date()).isoformat()
    month = now().strftime("%Y-%m")
    assert not idea_context(staff, month)[1].get("sector")
    save_idea_context(staff, 0, dict(sector="Contable", audience="Empresas", pillars="Prevención", networks=["LinkedIn"]))
    assert idea_context(staff, month)[1]["sector"] == "Contable"
    with pytest.raises(PermissionError):
        idea_context(client, month)
    with pytest.raises(ValueError, match="fuente oficial"):
        change_ideas(staff, monday, 0, "add", origin="IA", additions=[sample(source="https://example.org/nota")])
    with pytest.raises(ValueError, match="jurisdicción"):
        change_ideas(staff, monday, 0, "add", origin="IA", additions=[sample(jurisdiction="")])
    assert idea_rows(staff, monday) == (0, [])
    assert parse_idea_batch('[{"title": "Demo"}]') == [{"title": "Demo"}]
    for bad in ("{}", "[]", "[1]", '[{}, {}, {}, {}]'):
        with pytest.raises(ValueError):
            parse_idea_batch(bad)
