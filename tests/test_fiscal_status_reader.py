import os
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from am_hub_fiscal_status_reader import (PREFLIGHT, ROLE, SELECT_HOLD, TLS, safe_policy, read_scoped_hold)

KEY='a'*64
OTHER='b'*64
# Only the ephemeral test database's synthetic reader login. Hosted PG
# enforces password auth; this never configures or changes production credentials.
READER_FIXTURE_PASSWORD='fiscal_reader_fixture'


def test_gates_without_connection(monkeypatch):
    def forbidden(): pytest.fail('Must not connect')
    monkeypatch.delenv('AMHUB_FISCAL_STATUS_LEDGER',raising=False)
    assert read_scoped_hold(forbidden,[KEY],role='admin_general') is None
    monkeypatch.setenv('AMHUB_FISCAL_STATUS_LEDGER','1')
    monkeypatch.setenv('AMHUB_FISCAL_STAGE_INGEST_KEY',KEY)
    assert read_scoped_hold(forbidden,[KEY],role='contador') is None
    assert read_scoped_hold(forbidden,[OTHER],role='admin_general')==[]
    assert read_scoped_hold(forbidden,['bad'],role='admin_general') is None
    assert read_scoped_hold(None,[KEY],role='admin_general') is None


def test_postgres_exact_scope_readonly_acl_and_policy(monkeypatch):
    port=os.getenv('AMHUB_TEST_FISCAL_POSTGRES_PORT','')
    if not port: pytest.skip('isolated PG fixture only')
    assert port.isdecimal() and 1<=int(port)<=65535
    engine=create_engine(f'postgresql+psycopg://fiscal_fixture:fiscal_fixture@127.0.0.1:{port}/fiscal_fixture')
    with engine.begin() as db:
        assert db.execute(text('SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname=:r)'),{'r':ROLE}).scalar_one()
        db.exec_driver_sql('CREATE ROLE '+ROLE+" LOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS PASSWORD '"+READER_FIXTURE_PASSWORD+"'")
        db.exec_driver_sql('CREATE TABLE IF NOT EXISTS public.fiscal_worker_events (event_id varchar(64) PRIMARY KEY, obligation varchar(64) NOT NULL, observed varchar(32) NOT NULL, operation varchar(16) NOT NULL, state varchar(32) NOT NULL, evidence varchar(64) NOT NULL, source varchar(24) NOT NULL)')
        db.exec_driver_sql('ALTER TABLE public.fiscal_worker_events ENABLE ROW LEVEL SECURITY')
        db.exec_driver_sql('GRANT USAGE ON SCHEMA public TO '+ROLE)
        db.exec_driver_sql('GRANT SELECT (event_id,obligation,observed,operation,state,evidence,source) ON public.fiscal_worker_events TO '+ROLE)
        db.exec_driver_sql(f"CREATE POLICY amhub_fiscal_status_reader_one_card ON public.fiscal_worker_events FOR SELECT TO {ROLE} USING (obligation::text = '{KEY}'::text AND source::text = 'authorized_operator'::text AND operation::text = 'read'::text AND state::text = ANY (ARRAY['revision_requerida'::text, 'sesion_pausada'::text]) AND evidence::text = ''::text)")
        for i,key,source,state in [(1,KEY,'authorized_operator','revision_requerida'),(2,OTHER,'authorized_operator','revision_requerida'),(3,KEY,'authorized_reader','revision_requerida')]:
            db.execute(text("INSERT INTO public.fiscal_worker_events VALUES (:id,:key,'2027-01-01T10:00:00.000000+00:00','read',:state,'',:source)"),dict(id=f'{i:064x}',key=key,state=state,source=source))
    try:
        with engine.begin() as db:
            db.exec_driver_sql('SET LOCAL SESSION AUTHORIZATION '+ROLE)
            assert db.execute(PREFLIGHT,{'role':ROLE}).scalar_one()
            assert safe_policy(db,KEY)
            assert not safe_policy(db,OTHER)
            rows=db.execute(SELECT_HOLD,{'key':KEY}).all(); assert len(rows)==1
            assert db.execute(SELECT_HOLD,{'key':OTHER}).all()==[]
            assert db.exec_driver_sql('SELECT count(*) FROM public.fiscal_worker_events').scalar_one()==1
        with pytest.raises(DBAPIError),engine.begin() as db:
            db.exec_driver_sql('SET LOCAL SESSION AUTHORIZATION '+ROLE)
            db.exec_driver_sql('DELETE FROM public.fiscal_worker_events')
        monkeypatch.setenv('AMHUB_FISCAL_STATUS_LEDGER','1');monkeypatch.setenv('AMHUB_FISCAL_STAGE_INGEST_KEY',KEY)
        no_tls=create_engine(f'postgresql+psycopg://{ROLE}:{READER_FIXTURE_PASSWORD}@127.0.0.1:{port}/fiscal_fixture',connect_args={'sslmode':'disable'})
        try:
            with no_tls.connect() as db: assert not db.execute(TLS).scalar_one()
            assert read_scoped_hold(lambda:no_tls,[KEY],role='admin_general') is None
        finally: no_tls.dispose()
        root=os.getenv('AMHUB_TEST_FISCAL_PG_SSL_ROOT','')
        if root:
            reader=create_engine(f'postgresql+psycopg://{ROLE}:{READER_FIXTURE_PASSWORD}@127.0.0.1:{port}/fiscal_fixture',
                                 connect_args={'sslmode':'verify-full','sslrootcert':root},hide_parameters=True)
            try:
                with reader.connect() as db: assert db.execute(TLS).scalar_one()
                result=read_scoped_hold(lambda:reader,[KEY,OTHER],role='admin_general')
                assert len(result)==1 and result[0]['obligation']==KEY
                assert read_scoped_hold(lambda:reader,[OTHER],role='admin_general')==[]
            finally: reader.dispose()
        with engine.begin() as db:
            db.exec_driver_sql('CREATE POLICY extra_reader_policy ON public.fiscal_worker_events FOR SELECT TO '+ROLE+' USING (true)')
        with engine.begin() as db:
            db.exec_driver_sql('SET LOCAL SESSION AUTHORIZATION '+ROLE)
            assert not safe_policy(db,KEY)
        monkeypatch.setenv('AMHUB_FISCAL_STATUS_LEDGER','1');monkeypatch.setenv('AMHUB_FISCAL_STAGE_INGEST_KEY',KEY)
        # Generic fixture superuser cannot be accepted even if an SSL link exists.
        assert read_scoped_hold(lambda:engine,[KEY],role='admin_general') is None
    finally:
        with engine.begin() as db:
            db.exec_driver_sql('DROP POLICY IF EXISTS extra_reader_policy ON public.fiscal_worker_events')
            db.exec_driver_sql('DROP POLICY IF EXISTS amhub_fiscal_status_reader_one_card ON public.fiscal_worker_events')
            db.exec_driver_sql('DELETE FROM public.fiscal_worker_events WHERE event_id IN ('+','.join("'%064x'"%i for i in (1,2,3))+')')
            db.exec_driver_sql('REVOKE SELECT (event_id,obligation,observed,operation,state,evidence,source) ON public.fiscal_worker_events FROM '+ROLE)
            db.exec_driver_sql('REVOKE USAGE ON SCHEMA public FROM '+ROLE)
            db.exec_driver_sql('DROP ROLE '+ROLE)


def test_ui_factory_separate_from_inventory(monkeypatch):
    from types import SimpleNamespace
    import am_hub_fiscal_progress_ui as ui
    import am_hub_fiscal_upcoming_store as store
    inv=object(); ledger=lambda: object(); called=[]
    monkeypatch.setattr(store,'snapshot_upcoming',lambda engine: (called.append(engine) or {'clients':[]}))
    def build(snapshot,*,role,allowed,event_reader):
        assert event_reader((KEY,)) is None
        return [],[]
    def read(factory,keys,*,role):
        assert factory is ledger and keys==(KEY,) and role=='admin_general'
        called.append(factory); return None
    monkeypatch.setattr(ui,'build_board',build)
    monkeypatch.setattr(ui,'read_scoped_hold',read)
    st=SimpleNamespace(session_state={'role':'admin_general'},subheader=lambda *_:None,caption=lambda *_:None,
        warning=lambda *_:None,info=lambda *_:None,markdown=lambda *_:None,selectbox=lambda label,choices,**kw:choices[0])
    ui.render(st,inv,ledger_engine_factory=ledger)
    assert called==[inv,ledger]
