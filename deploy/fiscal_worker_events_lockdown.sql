-- Proposed containment only. No policies, login roles or grants are added.
BEGIN;
ALTER TABLE public.fiscal_worker_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON TABLE public.fiscal_worker_events
  FROM PUBLIC, anon, authenticated, service_role, authenticator;
REVOKE ALL PRIVILEGES (event_id, obligation, observed, operation, state, evidence, source)
  ON TABLE public.fiscal_worker_events
  FROM PUBLIC, anon, authenticated, service_role, authenticator;
COMMIT;
