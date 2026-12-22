import os
from pathlib import Path

import psycopg
import pytest


def test_scoped_inventory_reader_in_postgres():
    port = os.environ.get("AMHUB_TEST_FISCAL_POSTGRES_PORT")
    if not port:
        pytest.skip("Requiere PostgreSQL aislado de CI.")
    assert port.isdecimal() and 1 <= int(port) <= 65535
    ddl = (Path(__file__).resolve().parents[1] / "deploy/fiscal_inventory_reader.sql").read_text()
    rev = "77359762-d098-46c0-801e-ee15375f26b1"
    other = "bbf7ba6b-98e0-4ed1-b37e-14a4e2779df9"
    with psycopg.connect(host="127.0.0.1", port=int(port), user="fiscal_fixture",
                         password="fiscal_fixture", dbname="fiscal_fixture") as conn:
        try:
            conn.execute(ddl.removeprefix(ddl.split("BEGIN;")[0]).removeprefix("BEGIN;").rsplit("COMMIT;", 1)[0],
                         prepare=False)
            conn.execute("CREATE TABLE public.fiscal_fixture_profiles (private_value text)")
            conn.execute("CREATE ROLE fiscal_test_inventory_peer NOLOGIN")
            conn.execute("""
                INSERT INTO amhub_fiscal_private.approved_inventory VALUES
                 ('A','2026-11','IVA', %s,'2026-12-21','infinity',NULL),
                 ('B','2026-11','IVA', %s,'2026-12-21','infinity',NULL),
                 ('A','2026-10','IVA','cc92c284-82d2-458f-b009-6bfa53bb57b3','2026-11-21','-infinity',NULL),
                 ('A','2026-11','IIBB','00a3b727-76b5-405a-a67a-d38df5dd343c','2026-12-21','infinity',now())
                """, (rev, other))
            query = "SELECT revision::text FROM amhub_fiscal_private.lookup_inventory(%s,%s,%s,%s::uuid)"
            with conn.transaction():
                conn.execute("SET LOCAL ROLE fiscal_test_inventory_peer")
                with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                    conn.execute(query, ("A","2026-11","IVA",rev))
                conn.execute("RESET ROLE")
                conn.execute("SET LOCAL ROLE amhub_fiscal_inventory_reader")
                assert conn.execute(query, ("A","2026-11","IVA",rev)).fetchall() == [(rev,)]
                for args in (("B","2026-11","IVA",rev), ("A","2026-11","IVA",other),
                             ("A","2026-10","IVA",rev), ("A","2026-11","OTHER",rev),
                             ("A","2026-10","IVA","cc92c284-82d2-458f-b009-6bfa53bb57b3"),
                             ("A","2026-11","IIBB","00a3b727-76b5-405a-a67a-d38df5dd343c")):
                    assert not conn.execute(query,args).fetchall()
                for forbidden in ("SELECT * FROM public.fiscal_fixture_profiles",
                                  "SELECT * FROM amhub_fiscal_private.approved_inventory",
                                  "DELETE FROM amhub_fiscal_private.approved_inventory",
                                  "INSERT INTO public.fiscal_fixture_profiles VALUES ('write')"):
                    with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                        conn.execute(forbidden)
        finally:
            conn.rollback()
