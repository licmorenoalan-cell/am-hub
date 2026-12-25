# Fiscal draft claim prerequisite — offline catalog review only

The currently deployed fiscal event ledger and temporary IVA export permission
are different from a durable draft claim. **No production draft registry has
been verified.** Never deploy the portable worker's synthetic DDL to AM Hub.

## What is known, and what is not

- `public.fiscal_worker_events` and its index were reported installed on
  22 Dec in production. Subsequent #76 containment protects that table. The
  event ID is an observation hash including observed time, not a unique claim
  per fiscal obligation. `am_hub_fiscal_status.publish` allows `read/download`
  only, no draft authorization/claim/pending/uncertain/message ID. Do not reuse
  the audit ledger as an outbox or relax RLS.
- `fiscal_operator_private.lease`/`transition` SQL is a production migration
  *candidate*, not evidence of installation. Its login-scoped 3-minute grant
  authorizes one exact export, not a permanent claim about an obligation or a
  mailing. `PostgresPermits._run` performs an ACL check **and** invokes a stateful
  function, so it is not a metadata-only health check. No state transitions are
  called here.
- The narrower private inventory reader is proposed by open, unmerged PR #77
  (`18d4bec`): explicit lookup by client ID, period, obligation and opaque
  revision, no list/read of whole fiscal profiles. Prior messages confirmed
  initial reader permission tests but unresolved temporary-table exception;
  neither successful installation nor current scoped runtime is established.
  Current main `am_hub_fiscal_scheduler.read_inventory` uses direct table
  SELECTs, which are incompatible with the lookup-only role. Do **not** grant
  those broader privileges or activate the scheduler to get past this mismatch.
- `draft_claim` and `fiscal_approval_fixture.claim/approval/current_card` DDL
  live in `deploy/portable_worker` fixture SQL and the separate manual-claim fixture.
  The new private DDL review artifact in `deploy/fiscal_claim_candidate` is
  not installed, not wired and has no runtime grants. The local private SQLite
  journal is a single filesystem spool; it is not proof of a shared persistent
  production store, and real independent readback/permission still needs
  review. A separate historical one-off Zoho test on the Mac proved draft save
  and readback for an explicitly approved synthetic attachment/own mailbox;
  it did not authorize a different recipient, client or new execution window.

## Proposed smallest authorized metadata diagnostic (not run live)

No existing UI health screen certifies the registry. `Liquidaciones → Estado
de automatización fiscal` is an admin-only aggregate of authorized read/download
observations when separately enabled; it cannot establish a claim table, PK,
roles or durable dispatch semantics. Leave it and all worker flags unchanged.

The unconnected helper `am_hub_fiscal_claim_catalog.inspect_claim_catalog` is a
prototype, not a new UI or connection. To use it later, first approve **one**
operator-only check, for a verified restricted PostgreSQL connection to the same
AM Hub primary database, catalog metadata only. Do not supply credentials to
this helper or expose DSN, role names or records. Reuse a verified permitted
existing role if it can read the necessary catalog metadata without widening
access; if this cannot be established, stop and have an authorized operator run
the bounded SELECT via their existing administrative process. No role creation,
permission grants, operational SQL, DDL, routine invocation, flag activation or
mailbox access is included. The host must independently verify the operator's
fresh admin_general identity and scope. `role`/`operator_reviewed` in the
prototype are integration guard inputs, NOT authentication or standing approval.

The proposed candidate name `amhub_fiscal_draft_private.draft_claim` is **only a
review target identity for a possible future private migration**. It is not an
assertion that such a registry exists. If an approved deploy uses a different
name, amend and re-review the fixed query rather than permitting arbitrary SQL.
The query also reports only booleans for the known event ledger, export-lease,
inventory lookup and fixture/public claim names, plus a bounded count of catalog
relations named `draft_claim` to detect unknown or ambiguous schemas. It never
queries rows or returns actual role, schema or record names. A public/fixture or
ambiguous claim is a blocker, not a shortcut.

Proposed transaction: repeatable-read, read-only; verify current role is not
superuser/BYPASSRLS/CREATEROLE/CREATEDB/REPLICATION. Require the trusted connection's bounded
connect and statement timeouts before use. Then the fixed catalog SELECT:
ordinary table, exact nine columns of the new review candidate: five nonnull
text pins/state (obligation, revision, mailbox_digest, approval_digest, state),
two nullable text values (message_id, readback_digest), two nonnull timestamps;
nondeferrable validated PK solely on obligation, exact mailbox/message unique,
at least ten validated checks, RLS and no PUBLIC claim grants, audit table
with RLS, no candidate data/owner permission for the inspection role. Fixed
catalog name lookup avoids requiring schema USAGE or invoking target routines. The helper's
shape check is intentionally conservative; missing or unexpected shape fails
closed. It does **not** validate the semantic contents of CHECK clauses,
role-specific grants on unrelated resources, production writer permissions,
primary endpoint/topology, or transactional dispatch semantics. Even a perfect
shape result is `metadata_shape_only_review_required` and explicitly
`writer_ready=false`/`writer_authorized=false`. Never infer a production writer
from a table name or from historical installation of a reader/ledger.

For a real durable claim migration, keep writer disabled until a separately
approved owner reviews exact private schema, constraints (one obligation across
versions, valid pending/uncertain/verified and message-ID consistency), narrow
security-definer functions/roles, all effective memberships/PUBLIC/API grants,
transactional fresh approval + claim on a single verified persistent store,
restart/concurrent crash/ambiguous POST readback tests in disposable PostgreSQL,
retention and operator recovery. No real mail or fiscal work is authorized by
this diagnostic. An actual approved single IVA account/period/review still must
be checked for duplicate/no-debt, recipient, draft/sent state and specific
consent. First supervised pilot can proceed to **documentary preparation** on a
clean exact card without a draft store; stop at the draft-ready/sharing boundary
until the actual claim store and bounded writer/readback path are separately
certified. Keep submission, payment, VEP generation and email send OFF.

The local test module uses a fake connector: validates role/backend guard,
transaction statement first, fixed catalog SQL, bounded booleans, fail-closed
states, no credential/row data or write path, and no authorization on success.
The grouped isolated PostgreSQL test also queries the exact metadata SELECT
under a synthetic role with no schema USAGE/table access, detects a column-only
grant, and confirms no writer authorization. It is not yet executed locally
without the existing disposable service. These checks do not prove production
schema, effective privileges or hosting.
