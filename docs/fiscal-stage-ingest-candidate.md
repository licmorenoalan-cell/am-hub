# Candidate: one-card supervised operator observation

Default OFF. No production migration, grant, login or flag was changed.
This increment **does not register downloaded evidence**. It accepts only an
explicitly observed operational blockage (`revision_requerida`, `sesion_pausada`)
as `authorized_operator`, read operation, blank evidence, server observation
time. The board displays it separately; acquisition, DDJJ, VEP, payment and
draft remain unverified. A local MC receipt or a typed digest is not a trusted
assertion and is never accepted here.

- Independently approve the exact existing active client/profile/card and closed
  IVA / MENSUAL / NACIONAL period. Configure the derived V1 key privately; no
  wildcard or identifier fields on the browser. Revalidate full inventory
  before issuing and immediately before consuming, including account/card
  snapshot digest. The inventory read and event append use distinct scoped
  connections, so this is revalidation rather than an atomic inventory lock;
  do not reuse stable profile/card IDs for a different taxpayer. No fiscal or
  card mutations occur.
- Admin enters password again (existing registry: 5-minute fresh login), confirms
  an actual current blockage, receives one 3-minute lease bound to purpose,
  exact stage key, timestamp, event digest and current revisions, and confirms
  registration. No portal or unattended execution. The server authorizes this
  action solely through the existing private registry. A prior export or
  read-card permit is invalid. Revoke on logout/rejection; an uncertain append
  closes the session and requires explicit review, not automatic retry.
- Proposed SQL `deploy/fiscal_stage_ingest_candidate.sql` atomically consumes
  the existing registry lease and appends an exact constrained operator event.
  No free text, CUIT, names, IDs, paths, file bytes, or credential in ledger.
  Server computes deterministic event ID, SQL rechecks state, freshness,
  canonical ID and purpose binding. Only private function EXECUTE, no table
  access, for the stage runtime; ledger reader and registry runtime remain
  separate. Owner should be a dedicated no-login role, not a generic DB/API
  owner, with only underlying necessary rights and RLS policy. SQL is a
  proposal; role provisioning and live catalog/ACL audit are separate approved
  operations. Do not expose either private schema through PostgREST.
- Existing `AMHUB_FISCAL_STATUS_LEDGER` and new
  `AMHUB_FISCAL_STAGE_INGEST` must both be 1; set exact
  `AMHUB_FISCAL_STAGE_INGEST_KEY` and separate TLS verify-full function-only
  `AMHUB_FISCAL_STAGE_INGEST_DATABASE_URL`. No fallback to application or
  registry credentials. No production reader/publisher/timer is enabled by the
  candidate. Existing verified reader events remain independent.
- Before any live operation verify ledger/registry presence, RLS, explicit
  required grants & effective roles through authorized catalog-only queries;
  confirm API/generic roles have no effective stage function/schema access
  nor ledger table/column rights, and the stage runtime has no direct table
  access or registry transition. Test with the isolated PG fixture first.
  Roll back by disabling stage ingest (retaining audit entries) and revoking
  just the function privilege when specifically authorized.

A subsequent acquisition publisher requires a trusted local worker identity and
signature or comparable attestation on exact scope, original source query and
observation digest, with independent valid read/download permissions. That
trust path is deliberately not fabricated here. Matías's existing exports
remain private observation material until exact scope and provenance are
verified; no historic timestamp or grant is invented.
