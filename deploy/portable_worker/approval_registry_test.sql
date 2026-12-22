\set ON_ERROR_STOP on
SET ROLE fixture_fiscal_operator;
SELECT fiscal_approval_fixture.approve(repeat('a',64),repeat('b',64),1,
    now()-interval '1 hour',now()+interval '1 hour','{"purpose":"fixture-read"}');
SELECT fiscal_approval_fixture.approve(repeat('c',64),repeat('b',64),1,
    now()-interval '1 hour',now()+interval '1 hour','{"purpose":"fixture-revoked"}');
SELECT fiscal_approval_fixture.approve(repeat('d',64),repeat('b',64),1,
    now()-interval '2 hours',now()-interval '1 hour','{"purpose":"fixture-expired"}');
SELECT fiscal_approval_fixture.revoke(repeat('c',64),repeat('b',64),1);
RESET ROLE;
SET ROLE fixture_fiscal_dispatch;
DO $$
BEGIN
    IF has_table_privilege(current_user,'fiscal_approval_fixture.approval','SELECT')
       OR has_table_privilege(current_user,'fiscal_approval_fixture.claim','INSERT')
       OR has_function_privilege(current_user,'fiscal_approval_fixture.revoke(text,text,integer)','EXECUTE')
       OR has_function_privilege(current_user,'fiscal_approval_fixture.approve(text,text,integer,timestamptz,timestamptz,jsonb)','EXECUTE')
    THEN RAISE EXCEPTION 'fixture privilege boundary failed'; END IF;
    IF fiscal_approval_fixture.take(repeat('a',64),repeat('b',64),2) IS NOT NULL
       OR fiscal_approval_fixture.take(repeat('a',64),repeat('f',64),1) IS NOT NULL
       OR fiscal_approval_fixture.take(repeat('c',64),repeat('b',64),1) IS NOT NULL
       OR fiscal_approval_fixture.take(repeat('d',64),repeat('b',64),1) IS NOT NULL
    THEN RAISE EXCEPTION 'fixture authorization failed'; END IF;
END $$;
BEGIN;
DO $$
BEGIN
    IF fiscal_approval_fixture.take(repeat('a',64),repeat('b',64),1) IS NULL
    THEN RAISE EXCEPTION 'first fixture claim did not start'; END IF;
END $$;
ROLLBACK;
DO $$
DECLARE claimed jsonb;
BEGIN
    claimed := fiscal_approval_fixture.take(repeat('a',64),repeat('b',64),1);
    IF claimed IS NULL OR claimed->'manifest'->>'purpose' IS DISTINCT FROM 'fixture-read'
       OR fiscal_approval_fixture.take(repeat('a',64),repeat('b',64),1) IS NOT NULL
    THEN RAISE EXCEPTION 'fixture rollback/replay boundary failed'; END IF;
END $$;
RESET ROLE;
SELECT 'Approval registry: separated roles, scope, revocation, expiry, rollback and one claim verified.';
