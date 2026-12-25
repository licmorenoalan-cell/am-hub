-- REVIEW ONLY; exact target project verified separately. No records.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY;
SET LOCAL search_path=pg_catalog, pg_temp;
SET LOCAL statement_timeout='5s';
WITH user_schemas AS (
  SELECT oid,nspname,nspowner,nspacl FROM pg_catalog.pg_namespace
  WHERE nspname NOT IN ('pg_catalog','information_schema')
    AND nspname NOT LIKE 'pg_toast%' AND nspname NOT LIKE 'pg_temp_%'
), user_relations AS (
  SELECT c.oid,c.relname,c.relkind,c.relowner,c.relacl,c.relnamespace
  FROM pg_catalog.pg_class c JOIN user_schemas n ON n.oid=c.relnamespace
), public_schema_acl AS (
  SELECT n.oid,a.privilege_type FROM user_schemas n,
    LATERAL pg_catalog.aclexplode(coalesce(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) a
  WHERE a.grantee=0
)
SELECT
  pg_catalog.current_setting('transaction_read_only')='on' AS transaction_read_only,
  current_database()='postgres' AS exact_database_name,
  NOT pg_catalog.pg_is_in_recovery() AS primary_not_replica,
  NOT EXISTS (SELECT 1 FROM pg_catalog.pg_event_trigger
    WHERE evtenabled<>'D' AND evtevent IN ('ddl_command_start','ddl_command_end','sql_drop','table_rewrite'))
    AS no_enabled_ddl_event_triggers,
  (SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname=current_user) AS operator_superuser,
  NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='amhub_fiscal_draft_owner') AS isolated_owner_absent,
  NOT EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname='amhub_fiscal_draft_private') AS candidate_schema_absent,
  NOT EXISTS (SELECT 1 FROM user_relations WHERE relname='draft_claim') AS no_other_claim_relation,
  (SELECT count(*)=4 FROM user_relations r JOIN user_schemas n ON n.oid=r.relnamespace
    WHERE n.nspname='public' AND r.relkind='r'
      AND r.relname IN ('clientes','fiscal_clientes','tareas','fiscal_worker_events')) AS expected_amhub_schema_markers,
  NOT EXISTS (
    SELECT 1 FROM user_relations r,
      LATERAL pg_catalog.aclexplode(coalesce(r.relacl,pg_catalog.acldefault('r',r.relowner))) a
    WHERE r.relkind IN ('r','p','v','m','f') AND a.grantee=0
    UNION ALL
    SELECT 1 FROM user_relations r JOIN pg_catalog.pg_attribute b ON b.attrelid=r.oid,
      LATERAL pg_catalog.aclexplode(b.attacl) a
    WHERE r.relkind IN ('r','p','v','m','f') AND a.grantee=0
      AND b.attnum>0 AND NOT b.attisdropped
  ) AS no_unrelated_public_table_or_column_grants,
  NOT EXISTS (
    SELECT 1 FROM user_relations r,
      LATERAL pg_catalog.aclexplode(coalesce(r.relacl,pg_catalog.acldefault('s',r.relowner))) a
    WHERE r.relkind='S' AND a.grantee=0
  ) AS no_unrelated_public_sequence_grants,
  NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_proc p JOIN user_schemas n ON n.oid=p.pronamespace,
      LATERAL pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
    WHERE p.prosecdef AND a.grantee=0 AND EXISTS
      (SELECT 1 FROM public_schema_acl s WHERE s.oid=n.oid AND s.privilege_type='USAGE')
  ) AS no_public_callable_unrelated_definer,
  NOT EXISTS (SELECT 1 FROM public_schema_acl WHERE privilege_type='CREATE') AS no_public_schema_create,
  NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_database d,
      LATERAL pg_catalog.aclexplode(coalesce(d.datacl,pg_catalog.acldefault('d',d.datdba))) a
    WHERE d.datname=current_database() AND a.grantee=0 AND a.privilege_type='CREATE'
  ) AS no_public_database_create;
ROLLBACK;
