-- Disposable PostgreSQL only. No changes to any production schema or role.
CREATE TABLE fiscal_approval_fixture.current_card (
    id text PRIMARY KEY CHECK (id LIKE 'DEMO-%'),
    revision text NOT NULL CHECK (revision ~ '^[a-f0-9]{64}$'),
    obligation text NOT NULL UNIQUE CHECK (obligation ~ '^[a-f0-9]{64}$'),
    state text NOT NULL CHECK (state IN ('open','in_review','closed')),
    legal_due date NOT NULL
);
REVOKE ALL ON fiscal_approval_fixture.current_card FROM PUBLIC;

-- Card first, approval second: maintain this lock order in any writer that
-- updates both. A concurrent card change or revocation that wins the relevant
-- lock must be observed before the claim.
CREATE FUNCTION fiscal_approval_fixture.take_current(
    p_card text, p_card_revision text, p_obligation text, p_revision text, p_agenda integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    c fiscal_approval_fixture.current_card%ROWTYPE;
    a fiscal_approval_fixture.approval%ROWTYPE;
    t timestamptz;
BEGIN
    SELECT * INTO c FROM fiscal_approval_fixture.current_card WHERE id=p_card FOR UPDATE;
    IF NOT FOUND OR c.revision IS DISTINCT FROM p_card_revision
       OR c.obligation IS DISTINCT FROM p_obligation OR c.state NOT IN ('open','in_review') THEN
        RETURN NULL;
    END IF;
    SELECT * INTO a FROM fiscal_approval_fixture.approval WHERE obligation=p_obligation FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    t := clock_timestamp();
    IF a.revision IS DISTINCT FROM p_revision OR a.agenda IS DISTINCT FROM p_agenda
       OR a.revoked OR t < a.opens_at OR t >= a.ends_at
       OR (t AT TIME ZONE 'America/Argentina/Buenos_Aires')::date > c.legal_due
       OR a.manifest->>'card' IS DISTINCT FROM c.id
       OR a.manifest->>'card_revision' IS DISTINCT FROM c.revision
       OR a.manifest->>'due' IS DISTINCT FROM c.legal_due::text THEN
        RETURN NULL;
    END IF;
    INSERT INTO fiscal_approval_fixture.claim(obligation,revision,agenda,claimed_at)
    VALUES (p_obligation,p_revision,p_agenda,t) ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN RETURN NULL; END IF;
    RETURN jsonb_build_object('obligation',a.obligation,'revision',a.revision,'agenda',a.agenda,
                              'card',c.id,'card_revision',c.revision,'manifest',a.manifest);
END
$$;
REVOKE ALL ON FUNCTION fiscal_approval_fixture.take_current(text,text,text,text,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fiscal_approval_fixture.take_current(text,text,text,text,integer)
TO fixture_fiscal_dispatch;
