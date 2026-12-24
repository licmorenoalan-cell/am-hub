from copy import deepcopy
import ast
from datetime import datetime, timezone
import os
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from am_hub_fiscal_card_link import commitment, lookup, resolve
from am_hub_fiscal_operator_scope import SESSION
from am_hub_tax_calendar import encode_metadata


CUIT = "00000000019"
PERSON = "00000000027"
REGIME = "Convenio Multilateral (CM03)"
PERIOD = "2026-11"
ADMIN = dict(logged_in=True, auth=True, role="admin_general", username="demo-operator")
NONCE = "3" * 64


class Lease:
    def __init__(self):
        self.issued = None
        self.used = set()

    def issue(self, actor, session, grant):
        if grant.id in self.used:
            raise PermissionError
        self.issued = (actor, session, grant)

    def consume(self, actor, session, grant):
        assert self.issued == (actor, session, grant)
        self.used.add(grant.id)

    def revoke(self, *_):
        pass


def approve(monkeypatch, *, expired=False):
    now = int(datetime.now(timezone.utc).timestamp())
    end = now - 1 if expired else now + 120
    start = now - 120
    digest = commitment(ADMIN["username"], (CUIT, "IIBB", "CM03", "COMARB", PERIOD), NONCE, start, end)
    monkeypatch.setenv("AMHUB_FISCAL_CARD_READ_COMMITMENT", f"{digest}:{start}:{end}")


def card(**kwargs):
    return dict(dict(cliente="DEMO SAS", id="synthetic-card", estado="Pendiente",
                     recurrente="Sí", serie_id="synthetic-series",
                     id_externo=encode_metadata(dict(impuesto="IIBB", obligacion="CM03",
                           jurisdiccion="COMARB", periodo=PERIOD))), **kwargs)


@pytest.fixture
def projection():
    return dict(clients=[dict(cliente="DEMO SAS", estado="Activo")],
                profiles=[dict(cliente="DEMO SAS", id="synthetic-profile", cuit=CUIT,
                               iibb_regimen="Convenio Multilateral", iibb_jurisdiccion="COMARB")],
                cards=[card()])


def test_unique_projection_and_revision(projection):
    before = deepcopy(projection)
    result = resolve(CUIT, REGIME, PERIOD, **projection)
    assert set(result) == {"estado", "id", "revision"}
    assert result["estado"] == "unica" and result["id"] == "synthetic-card"
    assert projection == before
    projection["cards"][0]["estado"] = "Finalizada"
    historical = resolve(CUIT, REGIME, PERIOD, **projection)
    assert historical["estado"] == "historica" and historical["revision"] != result["revision"]


@pytest.mark.parametrize("case, expected", [
    ("homonym", "ambigua"), ("same_account_other_cuit", "ambigua"),
    ("different_person", "sin_coincidencia"), ("period", "sin_coincidencia"),
    ("regime", "sin_coincidencia"), ("nonrecurring", "sin_coincidencia"),
    ("closed_without_series", "sin_coincidencia"), ("cancelled", "sin_coincidencia"),
    ("duplicate_card", "ambigua"), ("duplicate_id", "ambigua"),
])
def test_never_returns_card_on_mismatch(projection, case, expected):
    period = PERIOD
    if case == "homonym":
        projection["clients"].append(dict(projection["clients"][0]))
    elif case == "same_account_other_cuit":
        projection["profiles"].append(dict(projection["profiles"][0], id="other", cuit=PERSON))
    elif case == "different_person":
        projection["profiles"][0]["cuit"] = PERSON
    elif case == "period":
        period = "2026-10"
    elif case == "regime":
        projection["profiles"][0]["iibb_regimen"] = "Local"
    elif case == "nonrecurring":
        projection["cards"][0]["recurrente"] = "No"
    elif case == "closed_without_series":
        projection["cards"][0].update(estado="Finalizada", serie_id="")
    elif case == "cancelled":
        projection["cards"][0]["estado"] = "Cancelada"
    elif case == "duplicate_card":
        projection["cards"].append(card(id="other"))
    elif case == "duplicate_id":
        projection["cards"].append(card(cliente="Different"))
    assert resolve(CUIT, REGIME, period, **projection) == {"estado": expected}


def test_flag_role_active_user_and_obligation_checked_before_inventory(monkeypatch):
    def no_read(*_):
        pytest.fail("Unexpected inventory read")

    def check(state, obligation="CM03", active_admin=lambda _: True):
        return lookup(state, CUIT, REGIME, PERIOD, obligation, active_admin=active_admin, read=no_read, nonce=NONCE)

    monkeypatch.delenv("AMHUB_FISCAL_CARD_LINK", raising=False)
    with pytest.raises(PermissionError):
        check(ADMIN)
    monkeypatch.setenv("AMHUB_FISCAL_CARD_LINK", "1")
    approve(monkeypatch)
    for state in (dict(ADMIN, role="cliente"), dict(ADMIN, logged_in=False)):
        with pytest.raises(PermissionError):
            check(state)
    with pytest.raises(PermissionError):
        check(dict(ADMIN, **{SESSION: (ADMIN["username"], "lease", Lease())}), active_admin=lambda _: False)
    with pytest.raises(ValueError):
        check(ADMIN, obligation="MENSUAL")


def test_exact_commitment_rejects_other_scopes_and_replay(monkeypatch):
    monkeypatch.setenv("AMHUB_FISCAL_CARD_LINK", "1")
    approve(monkeypatch)
    lease = Lease()
    calls = []

    def attempt(user=ADMIN["username"], session="one", cuit=CUIT, period=PERIOD,
                regime=REGIME, obligation="CM03", nonce=NONCE):
        state = dict(ADMIN, username=user, **{SESSION: (user, session, lease)})
        return lookup(state, cuit, regime, period, obligation, active_admin=lambda _: True,
                      read=lambda *args: calls.append(args) or {"estado": "sin_coincidencia"}, nonce=nonce)

    for params in ({"user": "other"}, {"cuit": PERSON}, {"period": "2026-10"},
                   {"regime": "IVA", "obligation": "MENSUAL"}, {"nonce": "1" * 64}):
        with pytest.raises(PermissionError):
            attempt(**params)
    assert not calls
    assert attempt() == {"estado": "sin_coincidencia"}
    with pytest.raises(PermissionError):
        attempt(session="new-login")
    approve(monkeypatch, expired=True)
    with pytest.raises(PermissionError):
        attempt()
    assert calls == [(CUIT, REGIME, PERIOD)]


def test_streamlit_exact_form(monkeypatch):
    def screen():
        import streamlit as st
        from am_hub_fiscal_card_link import render
        from am_hub_fiscal_operator_scope import SESSION
        from test_fiscal_card_link import Lease
        st.session_state.update(dict(logged_in=True, auth=True, role="admin_general", username="demo-operator"))
        st.session_state[SESSION] = ("demo-operator", "fixture-login", Lease())
        render(st, active_admin=lambda user: user == "demo-operator",
               read=lambda cuit, regime, period: {"estado": "unica", "id": "demo", "revision": "opaque"})

    monkeypatch.delenv("AMHUB_FISCAL_CARD_LINK", raising=False)
    app = AppTest.from_function(screen).run()
    assert not app.button
    monkeypatch.setenv("AMHUB_FISCAL_CARD_LINK", "1")
    approve(monkeypatch)
    app.run()
    app.text_input[0].set_value(CUIT)
    app.text_input[1].set_value(PERIOD)
    app.selectbox[0].set_value(REGIME)
    app.selectbox[1].set_value("CM03")
    app.text_input[2].set_value(NONCE)
    app.checkbox[0].check()
    app.button[0].click().run()
    assert not app.exception and "opaque" in app.json[0].value and CUIT not in app.json[0].value


def test_postgres_reader_checks_global_id_and_uses_read_only_snapshot(projection):
    from sqlalchemy import create_engine, event, text

    port = os.getenv("AMHUB_TEST_FISCAL_POSTGRES_PORT", "")
    if not port:
        pytest.skip("Requires the ephemeral PostgreSQL fixture from Calidad")
    engine = create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{int(port)}/fiscal_fixture")
    # Load exactly the application's adapter, not its Streamlit startup and storage init.
    source = Path(__file__).resolve().parents[1] / "app.py"
    reader = next(fn for fn in ast.parse(source.read_text()).body
                  if isinstance(fn, ast.FunctionDef) and fn.name == "_read_fiscal_card_link")
    env = dict(usar_postgres=lambda: True, tabla_postgres_para_path=lambda name: name,
               get_postgres_engine=lambda: engine, sql_text=text,
               _sql_cols=lambda fields: ", ".join(f'"{field}"' for field in fields),
               FISCAL_CLIENTES_PATH="fixture_exact_profiles", CLIENTES_PATH="fixture_exact_clients",
               TAREAS_PATH="fixture_exact_cards")
    exec(compile(ast.Module(body=[reader], type_ignores=[]), str(source), "exec"), env)
    read = env[reader.name]
    specs = {
        "fixture_exact_profiles": ("id", "cliente", "cuit", "iibb_regimen", "iibb_jurisdiccion", "condicion_iva"),
        "fixture_exact_clients": ("cliente", "estado"),
        "fixture_exact_cards": ("id", "cliente", "estado", "recurrente", "serie_id", "id_externo",
                                "fecha_limite", "tarea", "categoria", "descripcion"),
    }
    rows = dict(zip(specs, (projection["profiles"][0], projection["clients"][0], projection["cards"][0])))
    try:
        with engine.begin() as con:
            for table, columns in specs.items():
                con.exec_driver_sql(f'CREATE TABLE {table} (' + ', '.join(f'"{c}" text' for c in columns) + ')')
                con.execute(text(f'INSERT INTO {table} (' + env["_sql_cols"](columns) + ') VALUES ('
                                 + ', '.join(f':{c}' for c in columns) + ')'),
                            {c: rows[table].get(c) for c in columns})
        audited = []

        @event.listens_for(engine, "before_cursor_execute")
        def audit(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("SELECT"):
                cursor.execute("SHOW transaction_read_only")
                readonly, = cursor.fetchone()
                cursor.execute("SHOW transaction_isolation")
                isolation, = cursor.fetchone()
                audited.append((readonly, isolation))

        assert read(CUIT, REGIME, PERIOD)["estado"] == "unica"
        assert read(PERSON, REGIME, PERIOD) == {"estado": "sin_coincidencia"}
        with engine.begin() as con:
            con.exec_driver_sql("INSERT INTO fixture_exact_cards(id, cliente, descripcion) "
                                "VALUES ('legacy', 'DEMO SAS', 'Obligación CM03 sin metadatos')")
        assert read(CUIT, REGIME, PERIOD) == {"estado": "ambigua"}
        with engine.begin() as con:
            con.exec_driver_sql("DELETE FROM fixture_exact_cards WHERE id = 'legacy'")
            con.exec_driver_sql("INSERT INTO fixture_exact_cards(id, cliente) VALUES ('synthetic-card', 'other')")
        assert read(CUIT, REGIME, PERIOD) == {"estado": "ambigua"}
        assert audited and set(audited) == {("on", "repeatable read")}
    finally:
        with engine.begin() as con:
            for table in specs:
                con.exec_driver_sql(f"DROP TABLE IF EXISTS {table}")
        engine.dispose()
