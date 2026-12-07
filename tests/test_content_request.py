from datetime import date

import pytest
from sqlalchemy import create_engine

from am_hub_content_request import request_content
from am_hub_editorial import Access, Editorial, META
from am_hub_editorial_tracking_resources import list_tracking, respond_tracking, save_tracking, tracking_resource_asset


def test_customer_content_request_is_a_private_tracking_card_not_a_publication():
    db = create_engine("sqlite://")
    META.create_all(db)
    staff = Editorial(db, Access("Equipo", "staff", ("A",)), "A")
    client = Editorial(db, Access("Cliente", "cliente", ("A",)), "A")
    other = Editorial(db, Access("Otro", "cliente", ("B",)), "B")
    blob = b"%PDF-1.4\n% test"
    with pytest.raises(PermissionError):
        request_content(staff, "Tema")
    with pytest.raises(ValueError):
        request_content(client, "Tema", url="javascript:alert(1)")
    with pytest.raises(ValueError):
        request_content(client, "Tema", media=("X.pdf", b"invalid"))
    ident = request_content(client, "  Tema  ", "Detalle", date(2026, 12, 19).isoformat(),
                            media=("x.pdf", blob))
    row, = list_tracking(client)
    assert row["id"] == ident and row["title"] == "Tema" and not row["due"]
    assert row["content_request"] == {"detail": "Detalle", "ideal": "2026-12-19"}
    assert row["state"] == "Pendiente" and list_tracking(staff)[0]["shared_current"]
    rid = row["resources"][0]["id"]
    assert tracking_resource_asset(staff, ident, rid).payload == blob
    assert tracking_resource_asset(client, ident, rid).payload == blob
    assert tracking_resource_asset(other, ident, rid) is None
    assert tracking_resource_asset(client, "otra-tarjeta", rid) is None
    assert list_tracking(other) == []
    assert client.pieces() == staff.pieces() == []
    with pytest.raises(PermissionError):
        save_tracking(client, "Editada", "En curso", None, "", "", "", "", ident=ident, expected=1)
    with pytest.raises(ValueError):
        respond_tracking(client, ident, 1, note="No se pidió insumo")
    save_tracking(staff, "Tema", "En curso", None, "Revisión", "", "", "", ident=ident, expected=1)
    assert list_tracking(client)[0]["state"] == "Pendiente"
    assert list_tracking(staff)[0]["content_request"] == row["content_request"]
