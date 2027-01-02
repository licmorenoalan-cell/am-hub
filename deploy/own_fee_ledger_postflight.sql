-- REVIEW-ONLY catalog check. Run only in separately approved installer/test
-- after removing any temporary owner SET membership. No business rows read.
DO $check$
DECLARE n int; r record; x record; expected text; signature text; grants int;
BEGIN
 SELECT count(*) INTO n FROM pg_roles WHERE rolname IN ('amhub_fee_owner','amhub_fee_authorizer','amhub_fee_agreement_runtime','amhub_fee_batch_runtime','amhub_fee_status_reader')
   AND NOT (rolcanlogin OR rolinherit OR rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication);
 IF n<>5 THEN RAISE EXCEPTION 'Fee role attributes not verified';END IF;
 IF EXISTS (
    SELECT 1 FROM pg_auth_members m JOIN pg_roles target ON target.oid=m.roleid
      JOIN pg_roles member ON member.oid=m.member JOIN pg_roles grantor ON grantor.oid=m.grantor
    WHERE member.rolname IN ('amhub_fee_owner','amhub_fee_authorizer','amhub_fee_agreement_runtime','amhub_fee_batch_runtime','amhub_fee_status_reader')
       OR (target.rolname IN ('amhub_fee_owner','amhub_fee_authorizer','amhub_fee_agreement_runtime','amhub_fee_batch_runtime','amhub_fee_status_reader') AND NOT (
          member.rolname='postgres' AND grantor.oid=10 AND grantor.rolname='supabase_admin' AND grantor.rolsuper
          AND member.rolcreaterole AND NOT member.rolsuper AND member.rolbypassrls AND member.rolcanlogin AND member.rolinherit AND member.rolcreatedb AND member.rolreplication
          AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option
          AND NOT pg_has_role(member.oid,target.oid,'SET') AND NOT pg_has_role(member.oid,target.oid,'USAGE')
       ))) THEN RAISE EXCEPTION 'Fee role membership not verified';END IF;
 FOR r IN SELECT oid,rolname FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role','dashboard_user') LOOP
   IF has_schema_privilege(r.oid,'fee_private','USAGE') OR has_schema_privilege(r.oid,'fee_private','CREATE')
      OR EXISTS (SELECT 1 FROM pg_roles u WHERE u.rolname IN ('amhub_fee_owner','amhub_fee_authorizer','amhub_fee_agreement_runtime','amhub_fee_batch_runtime','amhub_fee_status_reader') AND pg_has_role(r.oid,u.oid,'MEMBER'))
   THEN RAISE EXCEPTION 'Fee API role has access';END IF;
 END LOOP;
 IF NOT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='fee_private' AND nspowner='amhub_fee_owner'::regrole)
    OR EXISTS(SELECT 1 FROM pg_namespace s CROSS JOIN LATERAL aclexplode(coalesce(s.nspacl,acldefault('n',s.nspowner))) a
      WHERE s.nspname='fee_private' AND a.grantee<>s.nspowner AND (a.grantee NOT IN ('amhub_fee_authorizer'::regrole,'amhub_fee_agreement_runtime'::regrole,'amhub_fee_batch_runtime'::regrole,'amhub_fee_status_reader'::regrole) OR a.privilege_type<>'USAGE' OR a.is_grantable OR a.grantor<>s.nspowner))
 THEN RAISE EXCEPTION 'Fee schema ownership/ACL not verified';END IF;
 FOR r IN SELECT oid,rolname FROM pg_roles WHERE rolname IN ('amhub_fee_authorizer','amhub_fee_agreement_runtime','amhub_fee_batch_runtime','amhub_fee_status_reader') LOOP
   IF NOT has_schema_privilege(r.oid,'fee_private','USAGE') OR has_schema_privilege(r.oid,'fee_private','CREATE')
   THEN RAISE EXCEPTION 'Fee runtime schema ACL not verified';END IF;
 END LOOP;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='postgres' AND NOT rolsuper AND
      (has_schema_privilege(oid,'fee_private','USAGE') OR has_schema_privilege(oid,'fee_private','CREATE')))
 THEN RAISE EXCEPTION 'Fee managed creator has effective schema access';END IF;
 SELECT count(*) INTO n FROM pg_class c JOIN pg_namespace s ON s.oid=c.relnamespace
   WHERE s.nspname='fee_private' AND c.relkind='r' AND c.relowner='amhub_fee_owner'::regrole AND c.relrowsecurity AND c.relforcerowsecurity;
 IF n<>6 OR (SELECT count(*) FROM pg_class c JOIN pg_namespace s ON s.oid=c.relnamespace WHERE s.nspname='fee_private' AND c.relkind='r' AND c.relname IN ('intents','identities','agreements','agreement_revisions','periods','events'))<>6
    OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace s ON s.oid=c.relnamespace WHERE s.nspname='fee_private' AND c.relkind NOT IN ('r','i'))
    OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace s ON s.oid=c.relnamespace CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
      WHERE s.nspname='fee_private' AND c.relkind='r' AND a.grantee<>c.relowner)
    OR EXISTS(SELECT 1 FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace s ON s.oid=c.relnamespace WHERE s.nspname='fee_private' AND a.attacl IS NOT NULL)
    OR (SELECT count(*) FROM pg_policies WHERE schemaname='fee_private' AND policyname='owner_only' AND roles=ARRAY['amhub_fee_owner']::name[])<>6
    OR (SELECT count(*) FROM pg_policies WHERE schemaname='fee_private')<>6
 THEN RAISE EXCEPTION 'Fee table RLS/ACL not verified';END IF;
 FOR x IN SELECT p.oid,p.proname,p.proowner,p.prosecdef,p.proacl,p.proconfig,oidvectortypes(p.proargtypes) AS args
          FROM pg_proc p JOIN pg_namespace s ON s.oid=p.pronamespace WHERE s.nspname='fee_private' LOOP
   expected:=CASE x.proname WHEN 'issue_intent' THEN 'amhub_fee_authorizer' WHEN 'redact_expired' THEN 'amhub_fee_authorizer'
    WHEN 'revise_agreement' THEN 'amhub_fee_agreement_runtime' WHEN 'reserve_period' THEN 'amhub_fee_batch_runtime'
    WHEN 'revalidate_period' THEN 'amhub_fee_batch_runtime' WHEN 'approve_period' THEN 'amhub_fee_batch_runtime' WHEN 'hold_period' THEN 'amhub_fee_batch_runtime'
    WHEN 'read_agreement' THEN 'amhub_fee_status_reader' WHEN 'read_period' THEN 'amhub_fee_status_reader' ELSE NULL END;
   signature:=CASE x.proname WHEN 'keys_are' THEN 'jsonb, text[]' WHEN 'month_date' THEN 'text'
     WHEN 'cuit_ok' THEN 'text' WHEN 'hex64' THEN 'text' WHEN 'scope_key' THEN 'text, text, text, text'
     WHEN 'period_key' THEN 'text, date' WHEN 'amount_value' THEN 'text' WHEN 'consume' THEN 'text, text'
     WHEN 'issue_intent' THEN 'text, text, text, jsonb' WHEN 'redact_expired' THEN '' ELSE 'text' END;
   IF x.proowner<>'amhub_fee_owner'::regrole OR x.args IS DISTINCT FROM signature OR
      x.prosecdef IS DISTINCT FROM (expected IS NOT NULL OR x.proname IN ('consume','assert_live')) OR
      (expected IS NULL AND x.proname NOT IN ('keys_are','month_date','cuit_ok','hex64','scope_key','period_key','amount_value','consume','assert_live'))
      OR x.proconfig IS DISTINCT FROM (CASE WHEN expected IS NOT NULL OR x.proname IN ('consume','assert_live') THEN ARRAY['search_path=pg_catalog, fee_private'] ELSE ARRAY['search_path=pg_catalog'] END)
   THEN RAISE EXCEPTION 'Fee function ownership/signature not verified';END IF;
   SELECT count(*) INTO grants FROM aclexplode(coalesce(x.proacl,acldefault('f',x.proowner))) a WHERE a.grantee<>x.proowner;
   IF grants<>(CASE WHEN expected IS NULL THEN 0 ELSE 1 END) OR EXISTS (
       SELECT 1 FROM aclexplode(coalesce(x.proacl,acldefault('f',x.proowner))) a
       WHERE a.grantee<>x.proowner AND (expected IS NULL OR a.grantee<>expected::regrole OR a.privilege_type<>'EXECUTE' OR a.is_grantable OR a.grantor<>x.proowner))
   THEN RAISE EXCEPTION 'Fee function ACL not verified';END IF;
 END LOOP;
 SELECT count(*) INTO n FROM pg_proc p JOIN pg_namespace s ON s.oid=p.pronamespace WHERE s.nspname='fee_private';
 IF n<>18 THEN RAISE EXCEPTION 'Fee function inventory not verified';END IF;
END $check$;
