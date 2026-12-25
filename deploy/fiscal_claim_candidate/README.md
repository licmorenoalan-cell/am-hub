# Private persistent fiscal draft claim — undeployed candidate

This is a DDL review artifact, not a runnable deployment path. It has no app
integration, role grants, configuration, credential, feature activation, real
data, mailbox connector or production approval. Do not apply it to AM Hub.
The portable journal currently uses synthetic `draft_claim` plus fixture-only
approval and current-card contracts; neither the installed fiscal status event
ledger nor the single-use export lease proves a shared production claim.
Existing local SQLite journals are not evidence of cross-worker durability.

## Contract for first supervised single-obligation IVA draft

- Preserve `am_hub_fiscal_draft_pipeline.obligation_id(scope)`: the immutable
  existing fiscal profile + exact obligation period/tax (IVA/NACIONAL). Do
  not generate a random key per attempt, a new key for changed attachments,
  use a name/alias, or put mailbox/date of execution in that obligation key.
  First certify that the production profile identity is canonical and durable.
- Immutable exact packet revision, mailbox digest and approval digest. Scope
  must bind approved current card/revision, route/CUIT/period, documentary
  hash set, reviewed balance/payment, recipient, authorized mailbox, prior
  Drafts and Sent absence, approval clock and expiry; hashes are not proof of
  authorization. Canonicalize digests in one trusted producer; do not log any
  keys, message IDs or raw digest input. Keep opaque hashes private.
- Atomically reserve the obligation and add an audit event; only a newly
  committed reservation yields `create_once_after_commit`. Never call the
  mailbox on a statement result before commit succeeds. Unknown commit result,
  timeout, crash, ID collision, or any previous claim means no new POST; do not
  delete/reopen a claim, even after expiration or a changed revision/approval.
- Mark `uncertain` on a failed or ambiguous response, or on a successful POST
  before independently verified readback. Pin the first canonical positive
  message ID if known; never replace or clear it. A crash while pending is
  an unresolved attempt, not proof of absence. A separate authorized exact
  mailbox search may recover an existing ID; if it cannot, hold indefinitely
  and reconcile manually, never re-create through this registry.
- Only an independently authenticated exact mailbox draft readback (unique
  matching ID, fields, attachments bytes and unsent state, same approval +
  scope) can advance uncertain to verified. A claimed digest from a caller is
  insufficient. The candidate CAS pins one registered ID; even a correct
  replay never yields creation. No send, payment, tax presentation, new VEP or
  broader mailbox permission. An explicit verified state is not permission
  to delete or send.
- The row and bounded append events are committed together. Event 3 is optional
  (ID known on transition 2). Unique (mailbox digest, message ID) blocks one
  draft from certifying two obligations in the same mailbox. Conflicts abort
  safely, and no automatic retry follows uncertain commits. Owner/superuser
  can override any SQL constraints/ACL; operational policy must prohibit
  such manual edits.

## Preflight and actual authorization not yet satisfied

1. Authorize an exact fixed metadata-only inspection of the primary used by
   AM Hub and the fiscal pilot. Verify existing schema, types, primary key,
   validated uniqueness/check definitions, RLS, all effective memberships
   and ACLs (including default ACLs), no overlapping/outstanding claims in
   another registry. Do not read client rows. The earlier catalog check is
   a shape diagnostic, not a writer-readiness result. No secure production
   connection for this currently verified.
2. Review the migration in an ephemeral PostgreSQL instance, including
   default ACL injection, concurrent separate connections, transaction
   rollback, role switching and deny tests (see below). Confirm one stable
   persistent primary and backup/disaster recovery, no fallback private
   SQLite or second registry; if uncertain, hold.
3. Separately authorize installation and an isolated NOLOGIN owner with no
   unrelated table privileges, no superuser/BYPASSRLS, no role membership
   available to runtime identities; no app/worker owner privileges. This
   candidate intentionally does NOT create that role. A qualified operator
   must create and verify the exact `amhub_fiscal_draft_owner` before any
   install and execute the DDL under that role. The transactional guard rejects
   LOGIN, superuser, BYPASSRLS, CREATEDB/CREATEROLE/REPLICATION, any membership
   edge in either direction, and effective access to unrelated non-system
   relations, including column-only grants. This is not an exhaustive
   privilege certification: separately audit effective sequence privileges,
   unrelated SECURITY DEFINER functions (including PUBLIC execute), database
   and schema DDL/CREATE/USAGE rights and object ownership before grant or
   activation. A separately approved qualified operator may temporarily give
   it database CREATE privilege for installation and revoke it afterward; no
   runtime role can assume the owner. Default ACLs beyond owner
   cause the DDL transaction to abort; public schema/table/function ACLs
   are explicitly revoked. No grant for reading any unrelated table.
4. Bind authorization on the server before granting a runtime function:
   the exact scope/packet, independent approval and current-card revision
   must be checked, time/revocation locked on the primary in the same
   reservation transaction, with no lost/reused approval. Current candidate
   functions **do not authenticate** those facts; they accept pinned hashes
   solely as a state-machine contract. Do not grant reserve to general
   app or arbitrary operator. A separate, independent exact reader proof
   and restricted recovery approval are prerequisites to verify/pin
   on uncertain replay. The proposed dispatch/recovery identities should only
   receive execute on their respective narrow approved wrappers, not on
   these raw functions and never direct table access. Read-only metadata
   operator sees catalog checks/aggregates only, no stored rows or IDs.
5. Verify after grants with separate test roles: public, ordinary app, dispatch,
   recovery, inspector cannot SELECT/INSERT/UPDATE/DELETE/TRUNCATE underlying
   tables directly; no other customer/system table access; no create role,
   schema, bypass or inheritance from owner. Test default EXECUTE on functions
   and exact wrapper scope. These grants and wrapper decisions require separate
   explicit review/approval and are absent here. Keep all production flags off.
6. Pick one exact clean enrolled IVA card for the pilot once the above and the
   documentary/recipient/mailbox gates pass. Independent explicit authorization
   of one genuine draft only; no automatic email or payment.

## Rollback without loss of evidence

Before activation: no runtime grants and no app integration; leave the registry
unreachable rather than dropping it. A failed initial DDL transaction rolls
back all objects together. After any claim exists: quarantine external
dispatch, revoke the narrow runtime entry points (under operator approval),
leave tables and append audit intact, reconcile pending/uncertain manually,
and preserve secure backups and retention. Never truncate/drop, delete
claims, revert verified state, or restore an old snapshot and resume dispatch
without reconciling every unresolved attempt with the actual mailbox. A
deployment rollback must not revert durable claim state. No migration to
another registry until exactly reconciled and independently approved.

## Test evidence / limitations

`tests/test_fiscal_claim_registry_candidate.py` uses an isolated temp SQLite
file with the candidate table constraints translated to SQLite regex checks,
synthetic IDs/hashes and a transaction-model replay of the narrow procedures.
It verifies single reserve across concurrent connections, crash/unknown no
second creation, pin and verification immutability, scope drift, collision,
transactional audit rollback. It also statically checks DDL boundaries.
It does **not execute PL/pgSQL, prove real ACL enforcement, validate
PostgreSQL concurrency/locking, or certify the production connection**. A
PostgreSQL binary/container runtime was not available on this machine.
`tests/test_fiscal_claim_registry_candidate_pg.py` executes the exact candidate
DDL against the repository's existing disposable PostgreSQL 16 fixture, only
when its explicit `AMHUB_TEST_FISCAL_POSTGRES_PORT` is supplied. It uses fixed
127.0.0.1 fiscal_fixture credentials and asserts the expected fixture DB/user
and superuser, exact candidate schema/owner absent before changes, rejects
ambient libpq configuration, and cleans only its created objects. Role and
temporary database CREATE grants are strictly within that disposable fixture.
It tests rejected wrong/LOGIN/membership/unrelated-access owner including column-only grants, and injected
default ACLs, exact owners/RLS/definer path, denied outsider access, two
concurrent reservations and pins, restarted connection, immutable scope and
message ID, duplicate-ID and audit rollback. It intentionally skips without
the established service; no new CI workflow or production grant is introduced.
The review must run this exact test before proposing a real install; it has
not yet run against PostgreSQL here. In particular,
test transaction failure + ACLs + unique collision and two concurrent commits
at READ COMMITTED; retry serialization only if no commit and no external POST
can have happened, otherwise hold. No production readiness claim.
