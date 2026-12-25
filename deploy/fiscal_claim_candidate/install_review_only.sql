-- REVIEW ONLY: DO NOT EXECUTE until exact code merge and operator confirmation.
-- No runtime role grants, no credentials, no existing table changes, no app integration.
BEGIN;
SET LOCAL search_path=pg_catalog, pg_temp;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='15s';
DO $guard$
DECLARE metadata record;
BEGIN
  SELECT * INTO metadata FROM (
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
  ) AS no_public_database_create
  ) q;
  IF metadata.exact_database_name IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_exact_database_name'; END IF;
  IF metadata.primary_not_replica IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_primary_not_replica'; END IF;
  IF metadata.no_enabled_ddl_event_triggers IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_no_enabled_ddl_event_triggers'; END IF;
  IF metadata.operator_superuser IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_operator_superuser'; END IF;
  IF metadata.isolated_owner_absent IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_isolated_owner_absent'; END IF;
  IF metadata.candidate_schema_absent IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_candidate_schema_absent'; END IF;
  IF metadata.no_other_claim_relation IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_no_other_claim_relation'; END IF;
  IF metadata.expected_amhub_schema_markers IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_expected_amhub_schema_markers'; END IF;
  IF metadata.no_unrelated_public_table_or_column_grants IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_no_unrelated_public_table_or_column_grants'; END IF;
  IF metadata.no_unrelated_public_sequence_grants IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_no_unrelated_public_sequence_grants'; END IF;
  IF metadata.no_public_callable_unrelated_definer IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_no_public_callable_unrelated_definer'; END IF;
  IF metadata.no_public_schema_create IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_no_public_schema_create'; END IF;
  IF metadata.no_public_database_create IS DISTINCT FROM true THEN RAISE EXCEPTION 'draft_install_preflight_no_public_database_create'; END IF;
END
$guard$;
CREATE ROLE amhub_fiscal_draft_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
GRANT CREATE ON DATABASE postgres TO amhub_fiscal_draft_owner;
SET LOCAL ROLE amhub_fiscal_draft_owner;
SET LOCAL search_path = pg_catalog, pg_temp;
-- Fail before creating objects unless installed under the exact isolated
-- NOLOGIN owner. No membership edges (in either direction), hence no
-- transitive path to or from any other role. The separately authorized
-- qualified operator can SET ROLE as appropriate; never leave membership.
DO $$
DECLARE owner_oid oid;
BEGIN
    SELECT oid INTO owner_oid FROM pg_catalog.pg_roles
        WHERE rolname='amhub_fiscal_draft_owner' AND rolname=current_user
        AND NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
        AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication;
    IF owner_oid IS NULL OR EXISTS (
        SELECT 1 FROM pg_catalog.pg_auth_members
        WHERE roleid=owner_oid OR member=owner_oid
    ) THEN
        RAISE EXCEPTION 'draft_claim_owner_not_isolated';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname NOT IN ('pg_catalog','information_schema')
          AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp_%'
          AND c.relkind IN ('r','p','v','m','f')
          AND (pg_catalog.has_table_privilege(owner_oid,c.oid,
            'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
            OR pg_catalog.has_any_column_privilege(owner_oid,c.oid,
            'SELECT,INSERT,UPDATE,REFERENCES'))
    ) THEN
        RAISE EXCEPTION 'draft_claim_owner_unrelated_table_access';
    END IF;
END
$$;
CREATE SCHEMA amhub_fiscal_draft_private AUTHORIZATION amhub_fiscal_draft_owner;
REVOKE ALL ON SCHEMA amhub_fiscal_draft_private FROM PUBLIC;
CREATE TABLE amhub_fiscal_draft_private.draft_claim (
    obligation text PRIMARY KEY CHECK (obligation ~ '^[a-f0-9]{64}$'),
    revision text NOT NULL CHECK (revision ~ '^[a-f0-9]{64}$'),
    mailbox_digest text NOT NULL CHECK (mailbox_digest ~ '^[a-f0-9]{64}$'),
    approval_digest text NOT NULL CHECK (approval_digest ~ '^[a-f0-9]{64}$'),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','uncertain','verified')),
    message_id text CHECK (message_id ~ '^[1-9][0-9]{0,23}$'),
    readback_digest text CHECK (readback_digest ~ '^[a-f0-9]{64}$'),
    created_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    CHECK (state <> 'pending' OR message_id IS NULL),
    CHECK ((state = 'verified') = (readback_digest IS NOT NULL)),
    CHECK (state <> 'verified' OR message_id IS NOT NULL),
    UNIQUE (mailbox_digest, message_id)
);
CREATE TABLE amhub_fiscal_draft_private.draft_event (
    obligation text NOT NULL REFERENCES amhub_fiscal_draft_private.draft_claim(obligation),
    event_no smallint NOT NULL CHECK (event_no BETWEEN 1 AND 4),
    event text NOT NULL CHECK (event IN ('reserved','uncertain','identifier_pinned','verified')),
    recorded_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    PRIMARY KEY (obligation,event_no)
);
REVOKE ALL ON ALL TABLES IN SCHEMA amhub_fiscal_draft_private FROM PUBLIC;
ALTER TABLE amhub_fiscal_draft_private.draft_claim ENABLE ROW LEVEL SECURITY;
ALTER TABLE amhub_fiscal_draft_private.draft_event ENABLE ROW LEVEL SECURITY;

-- Requires a trusted, independently reviewed upstream approval, not a caller-
-- asserted digest. This binding is NOT implemented. The function stays inaccessible.
CREATE FUNCTION amhub_fiscal_draft_private.reserve(
    p_obligation text, p_revision text, p_mailbox text, p_approval text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    current_claim amhub_fiscal_draft_private.draft_claim%ROWTYPE;
BEGIN
    IF p_obligation IS NULL OR p_obligation !~ '^[a-f0-9]{64}$'
       OR p_revision IS NULL OR p_revision !~ '^[a-f0-9]{64}$'
       OR p_mailbox IS NULL OR p_mailbox !~ '^[a-f0-9]{64}$'
       OR p_approval IS NULL OR p_approval !~ '^[a-f0-9]{64}$' THEN
        RETURN 'conflict';
    END IF;
    INSERT INTO amhub_fiscal_draft_private.draft_claim
        (obligation,revision,mailbox_digest,approval_digest)
    VALUES (p_obligation,p_revision,p_mailbox,p_approval)
    ON CONFLICT (obligation) DO NOTHING;
    IF FOUND THEN
        INSERT INTO amhub_fiscal_draft_private.draft_event (obligation,event_no,event)
        VALUES (p_obligation,1,'reserved');
        RETURN 'create_once_after_commit';
    END IF;
    SELECT * INTO current_claim FROM amhub_fiscal_draft_private.draft_claim
        WHERE obligation=p_obligation FOR UPDATE;
    IF NOT FOUND OR current_claim.revision IS DISTINCT FROM p_revision
       OR current_claim.mailbox_digest IS DISTINCT FROM p_mailbox
       OR current_claim.approval_digest IS DISTINCT FROM p_approval THEN
        RETURN 'conflict';
    END IF;
    RETURN 'reconcile_only';
END
$$;

-- Pin the first observed ID, even BEFORE exact readback succeeds. A caller
-- cannot clear it; a later independently verified recovery may pin it if absent.
-- Unknown/colliding IDs do not create another obligation or authorize another POST.
CREATE FUNCTION amhub_fiscal_draft_private.mark_uncertain(
    p_obligation text, p_revision text, p_mailbox text, p_approval text, p_message text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    current_claim amhub_fiscal_draft_private.draft_claim%ROWTYPE;
BEGIN
    IF p_message IS NOT NULL AND p_message !~ '^[1-9][0-9]{0,23}$' THEN
        RETURN false;
    END IF;
    SELECT * INTO current_claim FROM amhub_fiscal_draft_private.draft_claim
        WHERE obligation=p_obligation FOR UPDATE;
    IF NOT FOUND OR current_claim.revision IS DISTINCT FROM p_revision
       OR current_claim.mailbox_digest IS DISTINCT FROM p_mailbox
       OR current_claim.approval_digest IS DISTINCT FROM p_approval
       OR current_claim.state = 'verified'
       OR (p_message IS NOT NULL AND current_claim.message_id IS NOT NULL
           AND current_claim.message_id IS DISTINCT FROM p_message) THEN
        RETURN false;
    END IF;
    IF current_claim.state = 'pending' THEN
        UPDATE amhub_fiscal_draft_private.draft_claim SET state='uncertain', message_id=p_message,
            updated_at=clock_timestamp() WHERE obligation=p_obligation AND state='pending';
        IF NOT FOUND THEN RETURN false; END IF;
        INSERT INTO amhub_fiscal_draft_private.draft_event (obligation,event_no,event)
        VALUES (p_obligation,2,'uncertain');
    ELSIF p_message IS NOT NULL AND current_claim.message_id IS NULL THEN
        UPDATE amhub_fiscal_draft_private.draft_claim SET message_id=p_message,
            updated_at=clock_timestamp() WHERE obligation=p_obligation AND state='uncertain'
            AND message_id IS NULL;
        IF NOT FOUND THEN RETURN false; END IF;
        INSERT INTO amhub_fiscal_draft_private.draft_event (obligation,event_no,event)
        VALUES (p_obligation,3,'identifier_pinned');
    END IF;
    RETURN true;
END
$$;

-- Recovery/verification is distinct from writer. Do not execute on a text
-- assertion of readback; require authenticated exact draft reader evidence.
CREATE FUNCTION amhub_fiscal_draft_private.verify_exact(
    p_obligation text, p_revision text, p_mailbox text, p_approval text,
    p_message text, p_readback text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF p_message IS NULL OR p_message !~ '^[1-9][0-9]{0,23}$'
       OR p_readback IS NULL OR p_readback !~ '^[a-f0-9]{64}$' THEN
        RETURN false;
    END IF;
    UPDATE amhub_fiscal_draft_private.draft_claim
        SET state='verified', readback_digest=p_readback, updated_at=clock_timestamp()
        WHERE obligation=p_obligation AND revision=p_revision AND mailbox_digest=p_mailbox
        AND approval_digest=p_approval AND state='uncertain' AND message_id=p_message;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO amhub_fiscal_draft_private.draft_event (obligation,event_no,event)
    VALUES (p_obligation,4,'verified');
    RETURN true;
END
$$;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA amhub_fiscal_draft_private FROM PUBLIC;
-- Custom default ACLs may silently grant other roles. Refuse the whole
-- transaction if any created object has access beyond its owner.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_namespace n
        CROSS JOIN LATERAL pg_catalog.aclexplode(
            coalesce(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) a
        WHERE n.nspname='amhub_fiscal_draft_private'
          AND (a.grantee<>n.nspowner OR n.nspowner<>(SELECT oid FROM pg_catalog.pg_roles WHERE rolname='amhub_fiscal_draft_owner'))
        UNION ALL
        SELECT 1 FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN LATERAL pg_catalog.aclexplode(
            coalesce(c.relacl,pg_catalog.acldefault('r',c.relowner))) a
        WHERE n.nspname='amhub_fiscal_draft_private' AND c.relkind='r'
          AND (a.grantee<>c.relowner OR c.relowner<>(SELECT oid FROM pg_catalog.pg_roles WHERE rolname='amhub_fiscal_draft_owner'))
        UNION ALL
        SELECT 1 FROM pg_catalog.pg_proc p
        JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
        CROSS JOIN LATERAL pg_catalog.aclexplode(
            coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
        WHERE n.nspname='amhub_fiscal_draft_private'
          AND (a.grantee<>p.proowner OR p.proowner<>(SELECT oid FROM pg_catalog.pg_roles WHERE rolname='amhub_fiscal_draft_owner'))
    ) THEN
        RAISE EXCEPTION 'draft_claim_unexpected_acl';
    END IF;
END
$$;
-- No roles, GRANT, connection configuration, feature activation, or app wiring.

RESET ROLE;
REVOKE CREATE ON DATABASE postgres FROM amhub_fiscal_draft_owner;
-- Verify new objects only, abort atomically if anything is unexpected.
DO $verify$
DECLARE owner_oid oid;
BEGIN
  SELECT oid INTO STRICT owner_oid FROM pg_catalog.pg_roles
    WHERE rolname='amhub_fiscal_draft_owner' AND NOT rolcanlogin AND NOT rolsuper
      AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication;
  IF EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members WHERE roleid=owner_oid OR member=owner_oid)
     OR pg_catalog.has_database_privilege(owner_oid,current_database(),'CREATE') THEN
    RAISE EXCEPTION 'draft_install_owner_not_isolated';
  END IF;
  IF (SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspname='amhub_fiscal_draft_private'
        AND nspowner=owner_oid)<>1
     OR (SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='amhub_fiscal_draft_private' AND c.relkind='r')<>2
     OR (SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='amhub_fiscal_draft_private' AND c.relkind='r'
           AND c.relname IN ('draft_claim','draft_event') AND c.relowner=owner_oid AND c.relrowsecurity)<>2
     OR (SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='amhub_fiscal_draft_private')<>3
     OR (SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='amhub_fiscal_draft_private' AND p.proname IN ('reserve','mark_uncertain','verify_exact')
           AND p.proowner=owner_oid AND p.prosecdef AND p.proconfig=ARRAY['search_path=pg_catalog'])<>3
     OR (SELECT count(*) FROM pg_catalog.pg_constraint k
         WHERE k.conrelid='amhub_fiscal_draft_private.draft_claim'::pg_catalog.regclass
           AND k.contype='c' AND k.convalidated)<>10
     OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint k
         JOIN pg_catalog.pg_attribute a ON a.attrelid=k.conrelid AND a.attname='obligation'
         WHERE k.conrelid='amhub_fiscal_draft_private.draft_claim'::pg_catalog.regclass
           AND k.contype='p' AND k.convalidated AND NOT k.condeferrable
           AND k.conkey=ARRAY[a.attnum]::smallint[])
     OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint k
         JOIN pg_catalog.pg_attribute a ON a.attrelid=k.conrelid AND a.attname='mailbox_digest'
         JOIN pg_catalog.pg_attribute b ON b.attrelid=k.conrelid AND b.attname='message_id'
         WHERE k.conrelid='amhub_fiscal_draft_private.draft_claim'::pg_catalog.regclass
           AND k.contype='u' AND k.convalidated AND NOT k.condeferrable
           AND k.conkey=ARRAY[a.attnum,b.attnum]::smallint[])
     OR (SELECT count(*) FROM amhub_fiscal_draft_private.draft_claim)<>0
     OR (SELECT count(*) FROM amhub_fiscal_draft_private.draft_event)<>0 THEN
    RAISE EXCEPTION 'draft_install_shape_or_empty_unverified';
  END IF;
END
$verify$;
COMMIT;
