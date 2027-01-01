"""Targeted new-client access check, all records synthetic."""
import os
from concurrent.futures import ThreadPoolExecutor
import threading
import time

import pytest
from sqlalchemy import create_engine, text
from am_hub_onboarding_access import (
    QUERY, _patterns, diagnose_new_client_access, AccessCheckUnavailable,
)
from am_hub_onboarding_store import apply_plan, snapshot_onboarding, OnboardingConflict


def test_wrong_role_never_touches_engine():
    class NoEngine:
        def __getattribute__(self, name):
            pytest.fail("Unauthorized access attempted")
    for role in ("cliente", "equipo", "contador", "admin", ""):
        with pytest.raises(PermissionError):
            diagnose_new_client_access(NoEngine(), ["Ficticio"], role=role)


@pytest.mark.parametrize("aliases", [[], [" "], ["A"*129], ["x"]*6, [None], ["A\x00B"], ["s"*100]])
def test_unbounded_or_invalid_scope_fails_closed(aliases):
    with pytest.raises(AccessCheckUnavailable):
        _patterns(aliases)


def test_query_only_aggregate_identifier_columns():
    sql = str(QUERY).lower()
    assert "select *" not in sql
    for field in ("password", "idioma", "role", "activo"):
        assert field not in sql
    assert sql.count("select count(*)") == 3


@pytest.fixture
def db():
    """Dedicated fresh localhost PG fixture, not shared normal test DB."""
    port = os.getenv("AMHUB_TEST_ONBOARDING_ACCESS_PG_PORT", "")
    if not port:
        pytest.skip("isolated fresh onboarding access PG fixture only")
    assert port.isdecimal() and 1024 <= int(port) <= 65535
    engine = create_engine(f"postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/amhub_onboarding_access_fixture", hide_parameters=True)
    with engine.begin() as c:
        assert c.exec_driver_sql("SELECT current_database()='amhub_onboarding_access_fixture' AND current_user='fiscal_fixture' AND (SELECT rolsuper FROM pg_roles WHERE rolname=current_user)").scalar_one()
        assert c.exec_driver_sql("SELECT NOT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f','S'))").scalar_one()
        c.exec_driver_sql("CREATE TABLE public.clientes (cliente text primary key, servicio_contabilidad text, estado text)")
        c.exec_driver_sql("CREATE TABLE public.fiscal_clientes (id text primary key, cliente text, cuit text, razon_social text)")
        c.exec_driver_sql("CREATE TABLE public.tareas (id text primary key, cliente text, tarea text, fecha_limite text, id_externo text)")
        c.exec_driver_sql("CREATE TABLE public.usuarios (username text, name text, cliente text, role text, activo text, password text)")
        c.exec_driver_sql("CREATE TABLE public.asignaciones_equipo (username text, cliente text, activo text)")
    try:
        yield engine
    finally:
        with engine.begin() as c:
            c.exec_driver_sql("DROP TABLE public.asignaciones_equipo, public.usuarios, public.tareas, public.fiscal_clientes, public.clientes")
        engine.dispose()


def _plan(name):
    profile = dict(id="FICTICIO-PROFILE", cliente=name, cuit="27408847112")
    return dict(profile=profile, tasks=[], conflicts=[]), dict(cliente=name, servicio_contabilidad="Sí", estado="Activo")


def _record(engine, sql, params=None):
    with engine.begin() as c:
        c.execute(text(sql), params or {})


def _counts(engine, name):
    return diagnose_new_client_access(engine, [name], role="admin_general")


def _masters(engine):
    return snapshot_onboarding(engine)["clients"]


def _apply(engine, name, before=None):
    plan, master = _plan(name)
    return apply_plan(engine, plan, before or snapshot_onboarding(engine)["fingerprint"], client_insert=master)


def test_exact_fold_matches_python_on_pg(db):
    examples = [
        ("Straße", ["STRASSE", "Straße", "STRAẞE", "Stra sse", "straße!" ]),
        ("Café", ["CAFÉ", "café", "Cafe", "Cafe\u0301", "\u00a0Café\u2003"]),
        ("A[1].*", ["a[1].*", "a1x", "A[1].*", "A[1].*\n"]),
        ("Σίσυφος", ["ΣΊΣΥΦΟΣ", "σίσυφοσ", "Σίσυφος", "Σισυφος"]),
        ("İ", ["i\u0307", "İ", "I", "i"]),
        ("Kelvin K", ["Kelvin K", "KELVIN K", "kelvin  k", "Kelvin k!"]),
    ]
    with db.connect() as c:
        for name, values in examples:
            pat = _patterns([name])["actual"]
            for value in values:
                got = c.execute(text('SELECT :value COLLATE "C" ~ :pat'), {"value":value, "pat":pat}).scalar_one()
                assert got == (value.strip().casefold() == name.strip().casefold()), (name, value)


# A single test runs all mutation scenarios in the dedicated database, without
# sharing a live or ordinary fixture database. Per-test tables start empty.
def test_actual_pg_aggregates_and_atomic_creation_guard(db):
    name = "Straße Ficticio"
    _record(db, "INSERT INTO public.usuarios VALUES ('u_other','Otro','Distinto','cliente','Sí','never-return-this')")
    _record(db, "INSERT INTO public.asignaciones_equipo VALUES ('equipo','Distinto','Sí')")
    assert _counts(db, name) == {"usuarios_vinculados":0,"asignaciones":0,"coincidencias_nombre":0}
    before = snapshot_onboarding(db)["fingerprint"]
    _record(db, "INSERT INTO public.usuarios VALUES ('u_orphan','Otra Persona',:candidate,'cliente','Sí','secret-not-returned'), ('u_inactive','Persona inactiva',:candidate,'cliente','No','hidden')", {"candidate":" STRASSE FICTICIO "})
    got = _counts(db, name)
    assert got == {"usuarios_vinculados":2,"asignaciones":0,"coincidencias_nombre":0}
    with pytest.raises(OnboardingConflict, match="revisión de accesos"):
        _apply(db, name, before)
    assert not _masters(db) and not snapshot_onboarding(db)["profiles"]
    _record(db, "DELETE FROM public.usuarios WHERE username IN ('u_orphan','u_inactive')")
    # Include inactive assignment as a conservative risk; NFKC hint is not
    # a merge or inferred permission. Ordinary casefold and fullwidth match.
    _record(db, "INSERT INTO public.asignaciones_equipo VALUES ('u1','STRASSE FICTICIO','Sí'), ('u2','ＳＴＲＡＳＳＥ  FICTICIO','No')")
    assert _counts(db, name)["asignaciones"] == 2
    with pytest.raises(OnboardingConflict): _apply(db,name)
    _record(db, "DELETE FROM public.asignaciones_equipo WHERE username IN ('u1','u2')")
    _record(db, "INSERT INTO public.usuarios VALUES ('u_hint','STRASSE FICTICIO','Distinto','equipo','No','hidden')")
    assert _counts(db,name)["coincidencias_nombre"] == 1
    with pytest.raises(OnboardingConflict): _apply(db,name)
    _record(db, "DELETE FROM public.usuarios WHERE username='u_hint'")
    assert _apply(db,name)["changed"] is True
    assert len(_masters(db)) == 1
    _record(db, "INSERT INTO public.usuarios VALUES ('u_existing','Existing','STRASSE FICTICIO','cliente','Sí','hidden')")
    # Already existing client edits and exact replay retain current behavior;
    # guard is specifically for a new master, not access changes.
    plan, master = _plan(name)
    assert apply_plan(db, plan, "old-preview", client_insert=master)["changed"] is False
    plan["profile"]["razon_social"] = "Ficticia Legal"
    before = snapshot_onboarding(db)["fingerprint"]
    assert apply_plan(db, plan, before, client_insert=None)["changed"] is True
    assert len(_masters(db)) == 1


def test_concurrent_orphan_insert_is_seen_before_new_master(db):
    name = "Cuenta concurrente ficticia"
    before = snapshot_onboarding(db)["fingerprint"]
    started = threading.Event()
    def add():
        started.set()
        return _apply(db,name,before)
    with db.connect() as insertion:
        tx = insertion.begin()
        insertion.execute(text("INSERT INTO public.asignaciones_equipo VALUES ('u', :client, 'Sí')"), {"client":name})
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(add)
            assert started.wait(2)
            # Observe real PostgreSQL waiting for the table lock, not only sleep.
            deadline=time.monotonic()+3
            waiting=False
            with db.connect() as inspector:
                while time.monotonic()<deadline:
                    waiting=inspector.exec_driver_sql("SELECT EXISTS (SELECT FROM pg_locks WHERE relation='public.asignaciones_equipo'::regclass AND mode='ShareLock' AND NOT granted)").scalar_one()
                    if waiting: break
                    time.sleep(.05)
            assert waiting
            tx.commit()
            with pytest.raises(OnboardingConflict,match="revisión de accesos"):
                future.result(timeout=5)
    assert not _masters(db) and not snapshot_onboarding(db)["profiles"]


def test_unavailable_access_schema_blocks_new_but_not_existing_edit(db):
    name = "Sin acceso previo verificable"
    _record(db, "DROP TABLE public.asignaciones_equipo")
    with pytest.raises(AccessCheckUnavailable, match="No se pudo comprobar"):
        _counts(db, name)
    with pytest.raises(OnboardingConflict, match="No se pudo comprobar"):
        _apply(db,name)
    assert not _masters(db)
    _record(db, "CREATE TABLE public.asignaciones_equipo (username text, cliente text, activo text)")
    assert _apply(db,name)["changed"] is True
    _record(db, "DROP TABLE public.asignaciones_equipo")
    try:
        plan, master = _plan(name)
        assert apply_plan(db, plan, "replay", client_insert=master)["changed"] is False
        plan["profile"]["razon_social"] = "Existente"
        before = snapshot_onboarding(db)["fingerprint"]
        assert apply_plan(db, plan, before, client_insert=None)["changed"] is True
    finally:
        _record(db, "CREATE TABLE public.asignaciones_equipo (username text, cliente text, activo text)")


def test_rls_hidden_orphan_is_hold_and_setting_restored(db):
    from am_hub_onboarding_access import _counts
    name = "Oculto ficticio"
    with db.begin() as c:
        c.exec_driver_sql("CREATE ROLE onboarding_access_rls_fixture NOLOGIN NOBYPASSRLS")
        c.exec_driver_sql("GRANT SELECT (name,username,cliente) ON public.usuarios TO onboarding_access_rls_fixture")
        c.exec_driver_sql("GRANT SELECT (cliente) ON public.asignaciones_equipo TO onboarding_access_rls_fixture")
        c.exec_driver_sql("ALTER TABLE public.usuarios ENABLE ROW LEVEL SECURITY")
        c.exec_driver_sql("CREATE POLICY no_visible_rows ON public.usuarios FOR SELECT TO onboarding_access_rls_fixture USING (false)")
        c.execute(text("INSERT INTO public.usuarios VALUES ('u_hidden','Hidden',:name,'cliente','Sí','hidden')"), {"name":name})
    try:
        with db.begin() as c:
            assert c.exec_driver_sql("SHOW row_security").scalar_one()=="on"
            assert _counts(c,[name])["usuarios_vinculados"]==1
            assert c.exec_driver_sql("SHOW row_security").scalar_one()=="on"
            c.exec_driver_sql("SET LOCAL ROLE onboarding_access_rls_fixture")
            assert c.exec_driver_sql("SELECT count(cliente) FROM public.usuarios").scalar_one()==0
            with pytest.raises(AccessCheckUnavailable, match="No se pudo comprobar acceso"):
                _counts(c,[name])
            assert c.exec_driver_sql("SHOW row_security").scalar_one()=="on"
            assert c.exec_driver_sql("SELECT count(cliente) FROM public.usuarios").scalar_one()==0
    finally:
        with db.begin() as c:
            c.exec_driver_sql("DROP POLICY no_visible_rows ON public.usuarios")
            c.exec_driver_sql("ALTER TABLE public.usuarios DISABLE ROW LEVEL SECURITY")
            c.exec_driver_sql("REVOKE SELECT (name,username,cliente) ON public.usuarios FROM onboarding_access_rls_fixture")
            c.exec_driver_sql("REVOKE SELECT (cliente) ON public.asignaciones_equipo FROM onboarding_access_rls_fixture")
            c.exec_driver_sql("DROP ROLE onboarding_access_rls_fixture")
