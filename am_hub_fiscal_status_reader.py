"""One-card status reader. No generic application DB fallback or publisher."""
import os
from sqlalchemy import text
from am_hub_fiscal_stage_key import HEX
from am_hub_fiscal_status import live_enabled

ROLE = 'amhub_fiscal_status_reader'
FIELDS = ('event_id','obligation','observed','operation','state','evidence','source')


def configured_key():
    key = os.getenv('AMHUB_FISCAL_STAGE_INGEST_KEY', '')
    return key if live_enabled() and HEX.fullmatch(key) else None


# Catalog-only effective privilege checks. The ordinary clean isolated role
# has no memberships or table/column rights apart from SELECT on the ledger.
# The exact managed PG17 bootstrap edge is inbound ADMIN-only; it does not
# grant membership in postgres, SET or inherited privileges to this reader.
# The two exact pg_stat_statements 1.11 extension views are the only relation
# exception, and only when their proven ACL still has no reader/schema access.
# All other relation, column, sequence, creation, security-definer, ownership,
# TLS and scoped policy checks remain unchanged. Unknown shapes fail closed.
PREFLIGHT = text("""
SELECT current_user = :role AND session_user = :role
 AND EXISTS (SELECT FROM pg_roles r WHERE r.rolname=current_user AND r.rolcanlogin
   AND NOT(r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication)
   AND NOT EXISTS(SELECT FROM pg_auth_members m WHERE (m.member=r.oid OR m.roleid=r.oid)
      AND (m.roleid=r.oid AND m.member<>r.oid AND m.grantor=10
        AND m.admin_option AND NOT m.inherit_option AND NOT m.set_option
        AND EXISTS(SELECT FROM pg_roles g JOIN pg_roles a ON a.oid=m.member
          WHERE g.oid=m.grantor AND g.rolname='supabase_admin' AND g.rolsuper
          AND a.rolname='postgres' AND a.rolcanlogin AND a.rolcreaterole
          AND a.rolbypassrls AND NOT a.rolsuper AND NOT pg_has_role(a.oid,g.oid,'MEMBER')
          AND NOT pg_has_role(r.oid,a.oid,'SET') AND NOT pg_has_role(r.oid,a.oid,'USAGE')
          AND NOT pg_has_role(a.oid,r.oid,'SET') AND NOT pg_has_role(a.oid,r.oid,'USAGE'))) IS NOT TRUE))
 AND NOT has_database_privilege(current_database(),'CREATE')
 AND EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public' AND c.relname='fiscal_worker_events' AND c.relrowsecurity
   AND c.relowner<>(SELECT oid FROM pg_roles WHERE rolname=current_user))
 AND NOT EXISTS (SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema')
   AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast%'
   AND has_schema_privilege(n.oid,'CREATE'))
 AND NOT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_temp_%'
   AND n.nspname NOT LIKE 'pg_toast%'
   AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN ((NOT(n.nspname='public' AND c.relname='fiscal_worker_events') AND
        (has_table_privilege(c.oid,'SELECT') OR has_any_column_privilege(c.oid,'SELECT')) AND (n.nspname='extensions' AND c.relname IN ('pg_stat_statements','pg_stat_statements_info') AND c.relkind='v'
       AND NOT has_schema_privilege(n.oid,'USAGE') AND n.nspowner=c.relowner
       AND EXISTS(SELECT FROM pg_roles a JOIN pg_roles g ON g.oid=10
         WHERE a.oid=c.relowner AND a.rolname='postgres' AND a.rolcanlogin AND a.rolcreaterole
         AND a.rolbypassrls AND NOT a.rolsuper AND g.rolname='supabase_admin' AND g.rolsuper
         AND NOT pg_has_role(a.oid,g.oid,'MEMBER'))
       AND EXISTS (SELECT FROM pg_depend d JOIN pg_extension e ON d.refclassid='pg_extension'::regclass AND e.oid=d.refobjid
         WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.objsubid=0 AND d.refobjsubid=0 AND d.deptype='e'
         AND e.extname='pg_stat_statements' AND e.extnamespace=n.oid AND e.extowner=c.relowner AND e.extversion='1.11' AND e.extrelocatable)
       AND NOT EXISTS(SELECT FROM aclexplode(n.nspacl) a WHERE a.grantee=0)
       AND EXISTS(SELECT FROM pg_roles d WHERE d.rolname='dashboard_user')
       AND cardinality(c.relacl)=3
       AND NOT EXISTS((SELECT grantor,grantee,privilege_type,is_grantable FROM aclexplode(c.relacl)) EXCEPT ALL (SELECT c.relowner,c.relowner,d.privilege_type,true FROM aclexplode(acldefault('r',c.relowner)) d
        UNION ALL SELECT c.relowner,0::oid,'SELECT'::text,false
        UNION ALL SELECT c.relowner,dash.oid,d.privilege_type,false
          FROM pg_roles dash CROSS JOIN LATERAL aclexplode(acldefault('r',c.relowner)) d
          WHERE dash.rolname='dashboard_user'))
       AND NOT EXISTS((SELECT c.relowner,c.relowner,d.privilege_type,true FROM aclexplode(acldefault('r',c.relowner)) d
        UNION ALL SELECT c.relowner,0::oid,'SELECT'::text,false
        UNION ALL SELECT c.relowner,dash.oid,d.privilege_type,false
          FROM pg_roles dash CROSS JOIN LATERAL aclexplode(acldefault('r',c.relowner)) d
          WHERE dash.rolname='dashboard_user') EXCEPT ALL (SELECT grantor,grantee,privilege_type,is_grantable FROM aclexplode(c.relacl)))
       AND NOT EXISTS(SELECT FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL)) IS NOT TRUE)
        OR has_table_privilege(c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
        OR has_any_column_privilege(c.oid,'INSERT,UPDATE,REFERENCES')) ELSE false END)
 AND NOT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_temp_%'
   AND n.nspname NOT LIKE 'pg_toast%' AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE') ELSE false END)
 AND NOT EXISTS (SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
   WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND p.prosecdef
   AND has_schema_privilege(n.oid,'USAGE') AND has_function_privilege(p.oid,'EXECUTE'))
 AS allowed
""")
TLS = text('SELECT EXISTS (SELECT FROM pg_stat_ssl WHERE pid=pg_backend_pid() AND ssl)')
POLICY = text("""SELECT policyname, permissive, roles::text, cmd, qual, with_check
 FROM pg_catalog.pg_policies WHERE schemaname='public' AND tablename='fiscal_worker_events'
 AND (roles @> ARRAY[CAST(:role AS name)] OR roles @> ARRAY['public'::name])""")
SELECT_HOLD = text("""SELECT event_id, obligation, observed, operation, state, evidence, source
 FROM public.fiscal_worker_events WHERE obligation=:key AND source='authorized_operator'
 AND operation='read' AND state IN ('revision_requerida','sesion_pausada') AND evidence=''""")


def safe_policy(conn, key):
    policies = conn.execute(POLICY, {'role': ROLE}).all()
    # Exact canonical PostgreSQL deparse of the proposed scoped policy; no
    # permissive extra policies or broad fallback. A different shape is HOLD.
    expected = "(((obligation)::text = '%s'::text) AND ((source)::text = 'authorized_operator'::text) AND ((operation)::text = 'read'::text) AND ((state)::text = ANY (ARRAY['revision_requerida'::text, 'sesion_pausada'::text])) AND ((evidence)::text = ''::text))" % key
    return policies == [('amhub_fiscal_status_reader_one_card','PERMISSIVE','{'+ROLE+'}','SELECT',expected,None)]


def read_scoped_hold(engine_factory, keys, *, role):
    key = configured_key()
    if role != 'admin_general' or key is None or not engine_factory:
        return None
    if any(not isinstance(k,str) or not HEX.fullmatch(k) for k in keys):
        return None
    if key not in keys:
        return []  # outside scoped pilot; no ledger query
    try:
        engine=engine_factory()
        if engine.dialect.name != 'postgresql': return None
        with engine.connect() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'))
            conn.execute(text('SET LOCAL statement_timeout = 3000'))
            if not conn.execute(TLS).scalar_one() or not conn.execute(PREFLIGHT, {'role': ROLE}).scalar_one() or not safe_policy(conn,key):
                return None
            rows=[dict(r) for r in conn.execute(SELECT_HOLD,{'key':key}).mappings()]
            if any(set(r)!=set(FIELDS) or r['obligation']!=key or r['source']!='authorized_operator'
                   or r['operation']!='read' or r['state'] not in {'revision_requerida','sesion_pausada'} or r['evidence']!='' for r in rows):
                return None
            return rows
    except Exception:
        return None
