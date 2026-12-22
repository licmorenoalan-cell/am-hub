from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import sqlite3

from am_hub_fiscal_period_materialization import reconcile_period, materialize_fixture
from am_hub_tax_calendar import encode_metadata, load_calendar, metadata


ROUTE = ("MONOTRIBUTO", "MENSUAL", "NACIONAL")
SERIES = "DEMO-CUOTA"


def card(holder, period, obligation="MENSUAL", **fields):
    return dict(cliente=holder, serie_id=SERIES, recurrente="Sí", estado="Pendiente",
                id_externo=encode_metadata(dict(impuesto="MONOTRIBUTO", obligacion=obligation,
                                                 jurisdiccion="NACIONAL", periodo=period)), **fields)


def scope(holder, inventory, **overrides):
    args = dict(account=dict(id=holder, cliente=holder, estado="Activo"),
                profile=dict(id=f"{holder}-FICHA", cliente=holder, cuit="00000000019"),
                series=SERIES, route=ROUTE, target="2026-12", inventory=inventory)
    return dict(args, **overrides)


def test_materialize_current_month_with_two_old_open_cards_and_one_existing(tmp_path):
    tmp_path.chmod(0o700)
    inv = [
        card("DEMO-A","2026-11",fecha_limite="2026-11-20",checklist=[False,False,False],
             evidencias={"borrador":"Listo","envio":"No verificado","pago":"No verificado"}),
        card("DEMO-B","2026-11",fecha_limite="2026-11-20",checklist=[False,False,False],
             evidencias={"borrador":"Listo","envio":"Enviado","pago":"No verificado"},qr="DEMO-QR",acuse="DEMO-ACUSE"),
        card("DEMO-A","2026-H2","RECATEGORIZACION"),
        card("DEMO-B","2026-H2","RECATEGORIZACION"),
        card("DEMO-C","2026-12",checklist=[False,False,False]),
    ]
    prior = deepcopy(inv)
    for holder in ("DEMO-A","DEMO-B"):
        first = reconcile_period(**scope(holder,inv))
        new = first["tarjeta"]
        assert new["estado"] == "Pendiente" and new["checklist"] == []
        assert new["fecha_limite"] == "2026-12-21" and metadata(new)["periodo"] == "2026-12"
        assert new["evidencias"] == {"borrador":"No generado","envio":"No verificado","pago":"No verificado"}
        assert "acuse" not in new and "qr" not in new
        assert materialize_fixture(tmp_path.resolve(),first) == "materializado_en_prueba"
        assert materialize_fixture(tmp_path.resolve(),reconcile_period(**scope(holder,inv))) == "ya_materializado"
        assert reconcile_period(**scope(holder,[*inv,new])) == {"estado":"periodo_existente"}
    assert reconcile_period(**scope("DEMO-C",inv)) == {"estado":"periodo_existente"}
    assert inv == prior
    with sqlite3.connect(tmp_path / "fiscal-period-fixtures.sqlite3") as conn:
        assert conn.execute("SELECT count(*) FROM period_fixture").fetchone() == (2,)


def test_block_ambiguous_calendar_series_and_duplicate_current_period():
    owner = "DEMO-A"
    prev = card(owner,"2026-11")
    dec = card(owner,"2026-12")
    assert reconcile_period(**scope(owner,[dec,dict(dec,serie_id="DEMO-OTRA")])) == {"estado":"periodo_duplicado"}
    assert reconcile_period(**scope(owner,[prev,prev.copy()])) == {"estado":"serie_ambigua"}
    assert reconcile_period(**scope(owner,[prev],calendar=[]))["estado"] == "fecha_oficial_no_verificada"
    catalog = load_calendar()
    official = next(row for row in catalog if row["impuesto"]=="MONOTRIBUTO" and row["periodo"]=="2026-12")
    assert reconcile_period(**scope(owner,[prev],calendar=[*catalog,official]))["estado"] == "fecha_oficial_no_verificada"
    assert reconcile_period(**scope(owner,[card(owner,"2026-H2","RECATEGORIZACION")])) == {"estado":"serie_no_verificada"}
    assert reconcile_period(**scope(owner,[prev,dict(cliente=owner,tarea="Monotributo histórico")])) == {
        "estado":"inventario_fiscal_ambiguo"}


def test_simultaneous_recovery_only_materializes_once(tmp_path):
    tmp_path.chmod(0o700)
    target = reconcile_period(**scope("DEMO-A",[card("DEMO-A","2026-11")]))
    with ThreadPoolExecutor(max_workers=2) as pool:
        actions = [pool.submit(materialize_fixture,tmp_path.resolve(),target) for _ in range(2)]
        assert {item.result() for item in actions} == {"materializado_en_prueba","ya_materializado"}
    changed = deepcopy(target)
    changed["tarjeta"]["fecha_limite"] = "2026-12-22"
    assert materialize_fixture(tmp_path.resolve(),changed) == "revision_requerida"
