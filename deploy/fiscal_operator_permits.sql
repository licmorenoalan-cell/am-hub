-- Manually apply as a trusted migration owner, never as the runtime role.
BEGIN;
CREATE SCHEMA IF NOT EXISTS fiscal_operator_private;
REVOKE ALL ON SCHEMA fiscal_operator_private FROM PUBLIC;
CREATE TABLE IF NOT EXISTS fiscal_operator_private.lease (
 actor text NOT NULL CHECK (actor ~ '^[a-f0-9]{64}$'),
 login text PRIMARY KEY CHECK (login ~ '^[a-f0-9]{64}$'),
 opened_at timestamptz NOT NULL,
 fresh_until timestamptz NOT NULL,
 permit text UNIQUE CHECK (permit ~ '^[a-f0-9]{64}$'),
 binding text CHECK (binding ~ '^[a-f0-9]{64}$'),
 issued_at timestamptz,
 expires_at timestamptz,
 closed_at timestamptz,
 outcome text CHECK (outcome IN ('revoked','superseded','expired','consumed','rejected'))
);
ALTER TABLE fiscal_operator_private.lease ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE fiscal_operator_private.lease FROM PUBLIC;
CREATE UNIQUE INDEX IF NOT EXISTS lease_one_open_actor
 ON fiscal_operator_private.lease(actor) WHERE closed_at IS NULL;

CREATE OR REPLACE FUNCTION fiscal_operator_private.transition(
 op text, a text, s text, p text, b text
) RETURNS TABLE (permit_id text, scope_binding text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE t timestamptz;
BEGIN
 IF op IS NULL OR op NOT IN ('start','get','issue','consume','revoke','reject')
    OR a IS NULL OR a !~ '^[a-f0-9]{64}$' OR s IS NULL OR s !~ '^[a-f0-9]{64}$'
    OR (op IN ('issue','consume') AND
        (p IS NULL OR p !~ '^[a-f0-9]{64}$' OR b IS NULL OR b !~ '^[a-f0-9]{64}$')) THEN
   RETURN;
 END IF;
 -- Serialize transitions (including new login and logout) across processes.
 PERFORM pg_advisory_xact_lock(hashtext('amhub-fiscal-operator-v1'), hashtext(a));
 t := clock_timestamp();
 UPDATE fiscal_operator_private.lease l SET closed_at=t, outcome='expired'
  WHERE l.actor=a AND l.closed_at IS NULL AND t >= coalesce(l.expires_at,l.fresh_until);
 IF op='start' THEN
   -- Replaying a previous login must never renew it or supersede a fresh login.
   IF EXISTS (SELECT FROM fiscal_operator_private.lease l WHERE l.login=s) THEN RETURN; END IF;
   UPDATE fiscal_operator_private.lease l SET closed_at=t, outcome='superseded'
    WHERE l.actor=a AND l.closed_at IS NULL;
   INSERT INTO fiscal_operator_private.lease(actor,login,opened_at,fresh_until)
    VALUES (a,s,t,t+interval '5 minutes');
   RETURN QUERY SELECT s, NULL::text;
 ELSIF op IN ('revoke','reject') THEN
   RETURN QUERY UPDATE fiscal_operator_private.lease l SET closed_at=t,
    outcome=CASE WHEN op='reject' THEN 'rejected' ELSE 'revoked' END
    WHERE l.actor=a AND l.login=s AND l.closed_at IS NULL RETURNING l.login,NULL::text;
 ELSIF op='issue' THEN
   RETURN QUERY UPDATE fiscal_operator_private.lease l SET permit=p,binding=b,issued_at=t,
    expires_at=least(l.fresh_until,t+interval '3 minutes')
    WHERE l.actor=a AND l.login=s AND l.closed_at IS NULL AND l.permit IS NULL
    RETURNING l.permit,l.binding;
 ELSIF op='consume' THEN
   RETURN QUERY UPDATE fiscal_operator_private.lease l SET closed_at=t,outcome='consumed'
    WHERE l.actor=a AND l.login=s AND l.closed_at IS NULL AND l.permit=p AND l.binding=b
    RETURNING l.permit,l.binding;
 ELSE
   RETURN QUERY SELECT l.permit,l.binding FROM fiscal_operator_private.lease l
    WHERE l.actor=a AND l.login=s AND l.closed_at IS NULL;
 END IF;
END
$$;
REVOKE ALL ON FUNCTION fiscal_operator_private.transition(text,text,text,text,text) FROM PUBLIC;
DO $$
DECLARE api_role text;
BEGIN
 FOREACH api_role IN ARRAY ARRAY['anon','authenticated','service_role','authenticator'] LOOP
  IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname=api_role) THEN
   EXECUTE format('REVOKE ALL ON SCHEMA fiscal_operator_private FROM %I', api_role);
   EXECUTE format('REVOKE ALL ON TABLE fiscal_operator_private.lease FROM %I', api_role);
   EXECUTE format('REVOKE ALL ON FUNCTION fiscal_operator_private.transition(text,text,text,text,text) FROM %I', api_role);
  END IF;
 END LOOP;
END
$$;
-- Do not expose this schema in PostgREST. The runtime role is provisioned
-- separately after checking effective grants; no grants to API roles here.
COMMIT;
