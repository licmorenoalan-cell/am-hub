-- REVIEW ONLY. No automatic migration. Execute as exact existing trusted
-- AM Hub database owner only after independent ACL and ownership review.
-- No additional role, credentials, scope grants, or official fiscal ledger.
BEGIN;
CREATE SCHEMA amhub_admin_operational;
REVOKE ALL ON SCHEMA amhub_admin_operational FROM PUBLIC;
CREATE TABLE amhub_admin_operational.controls (
  event_id text PRIMARY KEY CHECK (event_id ~ '^[a-f0-9]{64}$'),
  scope_id text NOT NULL CHECK (scope_id ~ '^[a-f0-9]{64}$'),
  revision text NOT NULL CHECK (revision ~ '^[a-f0-9]{64}$'),
  actor_ref text NOT NULL CHECK (actor_ref ~ '^[a-f0-9]{64}$'),
  observed timestamptz NOT NULL,
  state text NOT NULL CHECK (state IN ('sesion_pausada','fuentes_pendientes','documentos_en_revision'))
);
REVOKE ALL ON TABLE amhub_admin_operational.controls FROM PUBLIC;
-- Reject default privilege drift, including managed platform grants.
DO $verify$
BEGIN
 IF NOT (EXISTS (
 SELECT 1 FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid
 WHERE n.nspname='amhub_admin_operational' AND c.relname='controls'
   AND c.relkind='r' AND n.nspowner=current_user::regrole
   AND c.relowner=current_user::regrole AND current_user=session_user
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(n.nspacl, acldefault('n',n.nspowner))) a WHERE a.grantee<>n.nspowner)
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(c.relacl, acldefault('r',c.relowner))) a WHERE a.grantee<>c.relowner)
   AND NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL)
   AND NOT EXISTS (
       SELECT 1 FROM pg_roles r JOIN pg_roles t ON
           (r.oid=t.oid OR pg_has_role(r.oid,t.oid,'MEMBER'))
        WHERE r.oid<>c.relowner AND NOT r.rolsuper
          AND (r.rolcanlogin OR left(r.rolname,3) <> 'pg_')
          AND has_schema_privilege(t.oid,n.oid,'USAGE')
          AND has_table_privilege(t.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
   )
   AND NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal)
   AND NOT EXISTS (SELECT 1 FROM pg_rewrite r WHERE r.ev_class=c.oid)
)) THEN
   RAISE EXCEPTION 'Private operational schema not verified; rollback';
 END IF;
END
$verify$;
COMMIT;
