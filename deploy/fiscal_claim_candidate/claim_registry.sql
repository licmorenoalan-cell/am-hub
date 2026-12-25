-- DESIGN CANDIDATE ONLY. Not an installed migration and never auto-applied.
-- No grant to any runtime role. Owner/procedure and approval binding require review.
BEGIN;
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
COMMIT;
