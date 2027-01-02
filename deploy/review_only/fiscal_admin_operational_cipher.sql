-- REVIEW ONLY. Requires separate scope approval and dedicated key.
-- No changes to old schemas, privileges, roles or Data API.
BEGIN;
CREATE SCHEMA amhub_admin_operational_cipher;
REVOKE ALL ON SCHEMA amhub_admin_operational_cipher FROM PUBLIC;
CREATE TABLE amhub_admin_operational_cipher.controls (
  event_id bytea PRIMARY KEY CHECK (octet_length(event_id)=32),
  key_tag bytea NOT NULL CHECK (octet_length(key_tag)=32),
  lookup bytea NOT NULL CHECK (octet_length(lookup)=32),
  nonce bytea NOT NULL UNIQUE CHECK (octet_length(nonce)=12),
  ciphertext bytea NOT NULL CHECK (octet_length(ciphertext)=58)
);
CREATE INDEX controls_key_tag_idx ON amhub_admin_operational_cipher.controls (key_tag);
CREATE INDEX controls_lookup_idx ON amhub_admin_operational_cipher.controls (lookup);
ALTER TABLE amhub_admin_operational_cipher.controls ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE amhub_admin_operational_cipher.controls FROM PUBLIC;
DO $verify$
BEGIN
 IF NOT (EXISTS (
 SELECT 1 FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid
 WHERE n.nspname='amhub_admin_operational_cipher' AND c.relname='controls'
   AND c.relkind='r' AND c.relrowsecurity AND n.nspowner=current_user::regrole
   AND c.relowner=current_user::regrole AND current_user=session_user
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(n.nspacl, acldefault('n',n.nspowner))) a WHERE a.grantee<>n.nspowner)
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(c.relacl, acldefault('r',c.relowner))) a WHERE a.grantee<>c.relowner)
   AND NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL)
   AND NOT EXISTS (
       SELECT 1 FROM pg_roles r JOIN pg_roles t ON
           (r.oid=t.oid OR pg_has_role(r.oid,t.oid,'MEMBER'))
        WHERE r.oid<>c.relowner AND NOT r.rolsuper
          AND (r.rolcanlogin OR left(r.rolname,3)<>'pg_')
          AND (
             has_schema_privilege(t.oid,n.oid,'CREATE')
             OR (has_schema_privilege(t.oid,n.oid,'USAGE') AND
                (has_table_privilege(t.oid,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                 OR CASE WHEN current_setting('server_version_num')::int>=170000
                         THEN has_table_privilege(t.oid,c.oid,'MAINTAIN') ELSE false END
                 OR (has_table_privilege(t.oid,c.oid,'SELECT') AND NOT (
                     r.rolname IN ('supabase_etl_admin','supabase_read_only_user')
                     AND r.rolcanlogin AND r.rolinherit AND r.rolbypassrls
                     AND pg_has_role(r.oid,'pg_read_all_data'::regrole,'USAGE')
                     AND pg_has_role(r.oid,'pg_read_all_data'::regrole,'SET')
                     AND NOT pg_has_role(r.oid,c.relowner,'MEMBER')
                 ))
                ))
          )
   )
   AND NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal)
   AND NOT EXISTS (SELECT 1 FROM pg_rewrite r WHERE r.ev_class=c.oid)
   AND NOT EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid)
   AND NOT EXISTS (SELECT 1 FROM pg_proc p WHERE p.pronamespace=n.oid)
)) THEN
   RAISE EXCEPTION 'Ciphertext storage not verified; rollback';
 END IF;
END
$verify$;
COMMIT;
