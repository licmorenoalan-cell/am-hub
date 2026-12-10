"""Optional explicit synthetic PostgreSQL socket, never app/environment DB config."""
import os
import stat
from pathlib import Path
from uuid import uuid4
from sqlalchemy import create_engine, text


def isolated_engine(tmp_path):
    socket = os.environ.get('AMHUB_REVIEW_TEST_SOCKET')
    if not socket:
        return create_engine('sqlite:///'+str(tmp_path/'test.db'))
    path=Path(socket)
    if (not path.is_absolute() or ',' in socket or path.resolve()!=path or
        path.parent != Path('/tmp').resolve() or not path.name.startswith('amhub-review-pg-') or
        path.stat().st_uid != os.getuid() or stat.S_IMODE(path.stat().st_mode)!=0o700):
        raise RuntimeError('Private synthetic socket required')
    if any(k.startswith('PG') and v for k,v in os.environ.items()):
        raise RuntimeError('Ambient libpq configuration forbidden')
    engine=create_engine('postgresql+psycopg://',connect_args={'host':socket,'port':5432,
        'dbname':'review_test','user':__import__('getpass').getuser(),'connect_timeout':5})
    schema='review_'+uuid4().hex
    with engine.begin() as conn:
        if conn.execute(text('SELECT current_database()')).scalar_one()!='review_test':
            raise RuntimeError('Unexpected database')
        if conn.execute(text('SHOW listen_addresses')).scalar_one()!='':
            raise RuntimeError('TCP must be disabled')
        conn.execute(text('CREATE SCHEMA '+schema))
    return engine.execution_options(schema_translate_map={None:schema})
