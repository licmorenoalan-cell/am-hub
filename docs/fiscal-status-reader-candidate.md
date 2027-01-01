# Private scoped status reader (pilot only)

Code-only proposal. No production configuration or grants change. `AMHUB_FISCAL_STATUS_READ_DATABASE_URL` is separate from app, registry and ingest connections. TLS verify-full *and* actual SSL session, exact `session_user=current_user=amhub_fiscal_status_reader`, no role memberships or privileged attributes, no broad relation/schema/sequence/definer permissions, and ledger RLS required. Catalog drift, missing role/connection, absent or additional policy, and failed read are unavailable, not proof of missing events. `AMHUB_FISCAL_STATUS_LEDGER` plus exact configured `AMHUB_FISCAL_STAGE_INGEST_KEY` are required; no generic fallback. Only operator-attested HOLD for that key, not positive evidence; all other cards remain unverified. Existing general status summary remains an entry point to the scoped board when enabled; it must not query through the app connection.

Proposed exact policy shape to rehearse in PostgreSQL, not production DDL:

```
CREATE POLICY amhub_fiscal_status_reader_one_card ON public.fiscal_worker_events
 FOR SELECT TO amhub_fiscal_status_reader USING (
 obligation::text = '<EXACT APPROVED V1 KEY>'::text AND
 source::text = 'authorized_operator'::text AND operation::text = 'read'::text AND
 state::text = ANY (ARRAY['revision_requerida'::text,'sesion_pausada'::text]) AND evidence::text = ''::text);
```

Dedicated role has USAGE on public, SELECT on seven columns of ledger, no ownership/MEMBERSHIP, neither registry nor ingest schema or function access, no unrelated grants. Existing implicit PUBLIC access must be audited; do not revoke unrelated application grants without separate approval. If catalog checks cannot be satisfied, remain OFF. Provisioning role and the server-only DSN require explicit user approval. Keep all writer/scheduler/filing/payment flags disabled. Rollback disables ledger and stage access, removes exact reader permissions (retain events). No raw documents, credentials or client identities in this reader. The candidate does not provision the required role or verify actual production access.
