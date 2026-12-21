from datetime import date, datetime

import pytest
from sqlalchemy import create_engine

from am_hub_editorial import META, TZ, Access, Conflict, Editorial, planned_piece
from am_hub_editorial_service import clean_card, mutate_service, progress_labels, service_card, service_progress


def goal(**updates):
    return dict(dict(label="Reels", channel="Instagram", formats=["Reel", "Video"], window="Mensual",
                     mode="Condicional", target=4, start="2026-11-01", end="", note="Sujeto a material"), **updates)


def test_share_snapshots_and_permissions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'service.db'}")
    META.create_all(engine)
    staff = Editorial(engine, Access("Equipo", "staff", ("A",)), "A")
    client = Editorial(engine, Access("Cliente", "cliente", ("A",)), "A")
    other = Editorial(engine, Access("Otro", "cliente", ("B",)), "B")
    with pytest.raises(PermissionError):
        Editorial(engine, staff.access, "B")
    card = dict(description="Descripción compartible", internal="NO COMPARTIR",
                resources=[dict(kind="Drive", label="Carpeta", url="https://drive.google.com/fixture")], goals=[goal()])
    mutate_service(staff, 0, "save", card)
    assert service_card(client) == (None, None)
    with pytest.raises(PermissionError):
        mutate_service(client, 1, "share")
    with pytest.raises(Conflict):
        mutate_service(staff, 0, "share")
    mutate_service(staff, 1, "share")
    assert service_card(other) == (None, None)
    shared = service_card(client)[1]
    assert "internal" not in shared and shared["goals"][0]["target"] == 4
    mutate_service(staff, 2, "save", dict(card, description="Revisión privada"))
    assert service_card(client)[1] == shared
    mutate_service(staff, 3, "hide")
    assert service_card(client) == (None, None)


def test_validates_link_condition_and_overlap():
    card = dict(description="Servicio", goals=[goal()])
    assert clean_card(card)["goals"] == card["goals"]
    with pytest.raises(ValueError, match="superpuestas"):
        clean_card(dict(card, goals=[goal(), goal(label="Duplicada", formats=["Reel"])]))
    with pytest.raises(ValueError, match="condicional"):
        clean_card(dict(card, goals=[goal(note="")]))
    with pytest.raises(ValueError, match="HTTPS"):
        clean_card(dict(card, resources=[dict(kind="Canva", label="X", url="javascript:alert(1)")]))


def test_progress_counts_current_approval_and_real_publication_in_argentina(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'service.db'}")
    META.create_all(engine)
    staff = Editorial(engine, Access("Equipo", "staff", ("A",)), "A")
    client = Editorial(engine, Access("Cliente", "cliente", ("A",)), "A")
    import am_hub_editorial
    monkeypatch.setattr(am_hub_editorial, "now", lambda: datetime(2026, 12, 5, 14, tzinfo=TZ))
    scheduled = datetime(2026, 12, 12, 12, tzinfo=TZ)
    fields = planned_piece("Reel", scheduled, "Instagram", "Reel", "Texto")
    ident = staff.save_piece(fields)
    staff.save_piece(planned_piece("Adaptación", scheduled, "Facebook", "Reel", "Texto", adaptation=True))
    staff.transition([(ident, 1)], "Enviado")
    client.transition([(ident, 2)], "Aprobado")
    first, last = date(2026, 12, 1), date(2026, 12, 31)

    def counts(pieces):
        return service_progress(pieces, [goal()], first, last)[0]

    approved = staff.pieces()
    assert progress_labels(counts(approved + approved))[:2] == ("Aprobadas 1 de 4 (25%)", "Publicadas 0 de 4 (0%)")
    staff.transition([(ident, 3)], "Programado")
    assert progress_labels(counts(staff.pieces()))[1:] == ("Publicadas 0 de 4 (0%)", "Programadas 1")
    staff.save_piece(dict(fields, copy="Otra revisión"), ident=ident, expected=4)
    assert counts(staff.pieces() + approved)["approved"] == counts(client.pieces())["approved"] == 0
    staff.transition([(ident, 5)], "Enviado")
    client.transition([(ident, 6)], "Aprobado")
    staff.transition([(ident, 7)], "Cancelado")
    assert counts(staff.pieces())["approved"] == counts(client.pieces())["approved"] == 0
    assert not client.pieces()[0]["review_open"]

    piece = dict(next(p for p in approved if p["id"] == ident), state="Publicado",
                 published_at="2027-01-01T01:59:00+00:00")
    periods = service_progress([piece], [goal(), goal(window="Semanal", target=3)], first, last)
    weekly = [row for row in periods if row["window"] == "Semanal"]
    assert len(weekly) == 5 and weekly[0]["partial"] and weekly[-1]["partial"]
    assert progress_labels(weekly[0])[0] == "Aprobadas 0"
    assert periods[0]["published"] == 1
    assert not service_progress([piece], [goal()], first, date(2026, 12, 7), ("Semanal",))
    cap = service_progress([piece], [goal(mode="Hasta")], first, last)[0]
    assert progress_labels(cap)[0] == "Aprobadas 1"
