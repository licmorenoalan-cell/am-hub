-- Isolated fixture only. No application of this file to AM Hub production.
CREATE SCHEMA fiscal_approval_fixture;
REVOKE ALL ON SCHEMA fiscal_approval_fixture FROM PUBLIC;
CREATE ROLE fixture_fiscal_operator NOLOGIN;
CREATE ROLE fixture_fiscal_dispatch NOLOGIN;

CREATE TABLE fiscal_approval_fixture.approval (
    obligation text PRIMARY KEY CHECK (obligation ~ '^[a-f0-9]{64}$'),
    revision text NOT NULL CHECK (revision ~ '^[a-f0-9]{64}$'),
    agenda integer NOT NULL CHECK (agenda > 0),
    opens_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL CHECK (ends_at > opens_at),
    revoked boolean NOT NULL DEFAULT false,
    manifest jsonb NOT NULL CHECK (jsonb_typeof(manifest) = 'object')
);
CREATE TABLE fiscal_approval_fixture.claim (
    obligation text PRIMARY KEY REFERENCES fiscal_approval_fixture.approval(obligation),
    revision text NOT NULL,
    agenda integer NOT NULL,
    claimed_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'reconcile_only' CHECK (state = 'reconcile_only')
);
REVOKE ALL ON ALL TABLES IN SCHEMA fiscal_approval_fixture FROM PUBLIC;

CREATE FUNCTION fiscal_approval_fixture.approve(
    p_obligation text, p_revision text, p_agenda integer,
    p_opens_at timestamptz, p_ends_at timestamptz, p_manifest jsonb)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    INSERT INTO fiscal_approval_fixture.approval
        (obligation,revision,agenda,opens_at,ends_at,manifest)
    VALUES (p_obligation,p_revision,p_agenda,p_opens_at,p_ends_at,p_manifest)
$$;

CREATE FUNCTION fiscal_approval_fixture.revoke(p_obligation text,p_revision text,p_agenda integer)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    WITH revoked AS (
        UPDATE fiscal_approval_fixture.approval SET revoked=true
        WHERE obligation=p_obligation AND revision=p_revision AND agenda=p_agenda AND NOT revoked
        RETURNING 1
    )
    SELECT EXISTS (SELECT 1 FROM revoked)
$$;

CREATE FUNCTION fiscal_approval_fixture.take(p_obligation text,p_revision text,p_agenda integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    a fiscal_approval_fixture.approval%ROWTYPE;
    t timestamptz;
BEGIN
    SELECT * INTO a FROM fiscal_approval_fixture.approval WHERE obligation=p_obligation FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    t := clock_timestamp(); -- Never accept a caller-supplied clock; check after acquiring the lock.
    IF a.revision IS DISTINCT FROM p_revision OR a.agenda IS DISTINCT FROM p_agenda
       OR a.revoked OR t < a.opens_at OR t >= a.ends_at THEN
        RETURN NULL;
    END IF;
    INSERT INTO fiscal_approval_fixture.claim(obligation,revision,agenda,claimed_at)
    VALUES (p_obligation,p_revision,p_agenda,t) ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN RETURN NULL; END IF;
    RETURN jsonb_build_object('obligation',a.obligation,'revision',a.revision,'agenda',a.agenda,
                              'ends_at',a.ends_at,'manifest',a.manifest);
END
$$;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA fiscal_approval_fixture FROM PUBLIC;
GRANT USAGE ON SCHEMA fiscal_approval_fixture TO fixture_fiscal_operator, fixture_fiscal_dispatch;
GRANT EXECUTE ON FUNCTION fiscal_approval_fixture.approve(text,text,integer,timestamptz,timestamptz,jsonb),
   fiscal_approval_fixture.revoke(text,text,integer) TO fixture_fiscal_operator;
GRANT EXECUTE ON FUNCTION fiscal_approval_fixture.take(text,text,integer) TO fixture_fiscal_dispatch;
