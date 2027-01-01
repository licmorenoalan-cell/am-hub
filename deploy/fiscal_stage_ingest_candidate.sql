-- PROPOSED ONLY. Requires approved ledger/lockdown/registry and distinct runtime
-- role. Apply as an explicitly dedicated NOLOGIN migration/function owner with
-- only the underlying transition and ledger rights; never app owner/API role.
BEGIN;
CREATE SCHEMA IF NOT EXISTS fiscal_stage_private;
REVOKE ALL ON SCHEMA fiscal_stage_private FROM PUBLIC;
CREATE OR REPLACE FUNCTION fiscal_stage_private.append_hold(
 a text, s text, p text, b text, k text, o text, st text, e text, r text, ac text
) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE t timestamptz; observed_at timestamptz; expected text; expected_event text;
BEGIN
 IF a IS NULL OR s IS NULL OR p IS NULL OR b IS NULL OR k IS NULL OR o IS NULL
    OR st IS NULL OR e IS NULL OR r IS NULL OR ac IS NULL
    OR a !~ '^[a-f0-9]{64}$' OR s !~ '^[a-f0-9]{64}$' OR p !~ '^[a-f0-9]{64}$'
    OR b !~ '^[a-f0-9]{64}$' OR k !~ '^[a-f0-9]{64}$' OR e !~ '^[a-f0-9]{64}$'
    OR r !~ '^[a-f0-9]{64}$' OR ac !~ '^[a-f0-9]{64}$'
    OR o !~ '^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}\+00:00$'
    OR st NOT IN ('revision_requerida','sesion_pausada') THEN RETURN false; END IF;
 BEGIN observed_at := o::timestamptz; EXCEPTION WHEN others THEN RETURN false; END;
 t := clock_timestamp();
 IF observed_at > t OR observed_at <= t-interval '3 minutes' THEN RETURN false; END IF;
 -- Exact canonical Python JSON (ASCII-only bounded fields, alphabetical keys).
 expected_event := encode(sha256(convert_to(format(
    '{"evidence": "", "obligation": "%s", "observed": "%s", "operation": "read", "source": "authorized_operator", "state": "%s"}',
    k,o,st),'UTF8')),'hex');
 IF expected_event <> e THEN RETURN false; END IF;
 expected := encode(sha256(convert_to(
   'stage-ingest-v1|'||s||'|'||k||'|'||o||'|'||st||'|'||e||'|'||r||'|'||ac,'UTF8')),'hex');
 IF expected <> b THEN RETURN false; END IF;
 -- Registry itself locks actor, checks expiry and consumes existing permit.
 -- Same transaction: failed append rolls back the consumption, but app closes
 -- the authenticated session regardless; uncertainty is not retried.
 IF NOT EXISTS (SELECT FROM fiscal_operator_private.transition('consume',a,s,p,b))
    THEN RETURN false; END IF;
 INSERT INTO public.fiscal_worker_events(event_id,obligation,observed,operation,state,evidence,source)
   VALUES(e,k,o,'read',st,'','authorized_operator') ON CONFLICT(event_id) DO NOTHING;
 RETURN true;
END
$$;
REVOKE ALL ON FUNCTION fiscal_stage_private.append_hold(text,text,text,text,text,text,text,text,text,text) FROM PUBLIC;
DO $$
DECLARE api_role text;
BEGIN
 FOREACH api_role IN ARRAY ARRAY['anon','authenticated','service_role','authenticator'] LOOP
  IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname=api_role) THEN
   EXECUTE format('REVOKE ALL ON SCHEMA fiscal_stage_private FROM %I',api_role);
   EXECUTE format('REVOKE ALL ON FUNCTION fiscal_stage_private.append_hold(text,text,text,text,text,text,text,text,text,text) FROM %I',api_role);
  END IF;
 END LOOP;
END
$$;
-- NO GRANT HERE. Provision the dedicated runtime function EXECUTE and schema
-- USAGE only, with separate trusted deploy approval; no ledger/table privileges.
COMMIT;
