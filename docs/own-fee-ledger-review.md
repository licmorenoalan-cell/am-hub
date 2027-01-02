# Durable own-fee ledger: review-only migration, inactive

This is the next layer after the existing Cuenta corriente fee preview.
It is **not automatically applied by AM Hub or CI**. No app route invokes
a writer. No production flag, database role, credential, schema, contract,
invoice, email, payment or scheduled job is provisioned by this change.
The AMHUB_OWN_FEE_LEDGER flag alone cannot enable anything; the trusted
scope/intent module deliberately has no commissioned connector. The
existing session-only fee preview remains unchanged.

## Boundary and exact data contract

Use the app's already authenticated, active admin_general authority
only. Resolve the exact issuer and receiver in current master/fiscal
profiles, including unique profile IDs and independently verified CUITs;
look up exact active accounts with duplicate/Unicode-alias checks and
a minimal repeatable-read transaction. Missing issuer or receiver master
identity, inaccessible/RLS-filtered source or alias = HOLD. No auto alta,
owner assumption, profile changes, broader connection or client-view
exposure. Issuer must be explicitly selected and approved as the consultora's
own billing identity before commissioning; this implementation does not
assert that any existing master profile is that issuer.

Scope/Intent are internal data contracts, not signed permission or
proof. A future trusted host must freshly resolve both parties, check the
current reviewed contract/evidence and exact preview, then use **its own
separately authorized authorizer** to issue the exact short-lived permit.
Never accept user/browser-supplied roles, DSNs, scopes, forged preview
objects or arbitrary payloads. Raw documents remain in the already
approved private evidence archive; only hashes bind their review.
No evidence hash by itself authenticates an original.

The six private tables hold:
- stable profile-to-CUIT identities (unique both directions) and one
  fee agreement scope per issuer/receiver; no name-based rekey;
- immutable revisions with first/last billable month, effective base
  rate, active/first-partial-month policy, currency, supported adjustment
  and rounding, reviewed source digest and CAS revision. Updating terms
  appends an immutable revision; previous reservations keep their bound
  revision. A new rate is not permission to overwrite a previous invoice.
- one reservation per exact issuer/receiver tax identity and service
  month, independent from issue date. Same payload returns same key,
  changed revision/rate/check/stale scope = HOLD, never second reservation.
  No automatic rewrite of a held or previously approved reservation.
  A separately confirmed exact same-key revalidation is possible for a
  planned/review-approved reservation only, using a genuinely new current-day
  NO_EMITIDA check, freshly reconciled account and recomputed preview. It CAS
  checks the old version and keeps the stable scope, current agreement revision,
  amount, currency and IPC digest unchanged; old HOLD/uncertainty and changed
  agreement remain blocked. It appends a revalidated event, resets plan_state
  to planned, preserves prior approval history and still needs a new approval.
  External issue/send/payment domains must all remain unverified.
- review approval and immutable event history, separate from official
  issue/uncertainty, sending and payment. The latter fields remain
  unverified: there is **no positive issuance/send/payment function**.
  An operator-declared original/NC/uncertain check can hold review and
  preserve prior approval history, never assert a CAE, cancellation or pay.
- one-use purpose/payload permits, created by the separately trusted
  authorizer; TTL 3 minutes, exact function consumes in same transaction,
  failed mutation rolls back consumption. Payload redacted on success,
  digest/time/purpose/actor hash retained for replay/audit. Expired
  unconsumed payload may be redacted only by authorizer's bounded exact
  technical cleanup, no business row deletion. No automatic cleanup yet.

Reservation accepts only a current declared no-issued check and explicit
reconciled Cuenta corriente absence from the trusted preview, exact
agreement revision and exact service month already closed. Reference
period and publication-verified INDEC evidence, compounding and explicit
rounding are computed by the existing preview; SQL holds missing IPC
digest, invalid rounding/fixed amount or unsupported contract. SQL does
not re-authenticate official source data. Re-read current account/contract
and official own invoice evidence before human review approval. Approval now
requires the same exact current-day check hash and explicit reconciled account
clearance as the reviewed reservation. A changed evidence reference requires
fresh preview and CAS revalidation before approval; stale or ambiguous evidence
does not reopen a HOLD. This remains a declared trusted-host check, not an
independent official source verifier; a stale
snapshot must never be used for issuance. The two separate internal
identity/revision digests are not an issuance permit. The reviewed
reservation/approval does not calculate a tax invoice total, tax rate,
net-versus-gross policy or official invoice type.

The future issuer must be independently commissioned, revalidate exact
official own issuer/receiver, service period, amount and type, claim
single durable dispatch before any external action (not present here),
and treat ambiguous response/timeout after issue as uncertain: query ARCA
before any retry. Verify official CAE/original/NC before a separate
evidence transition and exactly one Cuenta corriente linkage; never infer
issue/payment from a manual account entry. Email and payment evidence are
separate later operations. No actual writer for these exists now.

## Review-only PostgreSQL deployment design

deploy/own_fee_ledger_candidate.sql is a candidate, **not** an automatic
migration. Requires PostgreSQL 16+ syntax and tested actual isolated PG17.
Before any production installation recheck exact database/tenant/role
catalog, Data API explicitly OFF in provider settings, no existing schema
or objects and no role/name collisions, owner-authorized backup/maintenance.
Do not reuse broad app DSN or publish any credentials. Five distinct
technical roles must be NOLOGIN, NOINHERIT, NOSUPERUSER, NOBYPASSRLS,
NOCREATEROLE, NOCREATEDB, NOREPLICATION:
- amhub_fee_owner: private schema/objects, no runtime login;
- amhub_fee_authorizer: only issue exact purpose intent and redact expired;
- amhub_fee_agreement_runtime: only revise agreement through permit;
- amhub_fee_batch_runtime: only reserve, revalidate, review-approve, hold through permit;
- amhub_fee_status_reader: only exact single-use read of agreement or period.

A separately approved installer creates these roles and fee_private
schema AUTHORIZATION owner inside one transaction, sets local owner role,
runs the candidate body (without its outer BEGIN/COMMIT), resets role,
removes any temporary owner SET edge, runs catalog-only
deploy/own_fee_ledger_postflight.sql, commits only if all exact checks
pass. On any anomaly rollback the entire transaction, including role/schema
creation. Never create/overwrite existing objects or global grants. No
automatic role creation command is shipped. RLS FORCE owner-only and
explicit exact function-only EXECUTE; PUBLIC/API/other roles have no
schema/table/column/function grants. SECURITY DEFINER functions fixed
search paths, bounded payload and exact permit purpose, no arbitrary SQL.

Actual managed Supabase project creator is a trusted non-superuser
CREATEROLE postgres (BYPASSRLS); PG17 may create a sole bootstrap ADMIN
edge from supabase_admin OID10 to creator. Candidate permits only exact
verified managed metadata, no SET/INHERIT/USAGE, aside from temporary
owner SET-only from creator to install, which postflight must reject if
still present. Synthetic managed-shape PG17 test demonstrates the
transaction path; **does not claim actual production install feasibility**.
If role grant/creator attributes, existing managed ACL, Data API state or
ownership differ, stop. Existing project administrator retains inherent
role administration; do not call that a service isolation boundary.
Postflight reads catalogs only, not business rows. Runtime roles stay
NOLOGIN and no passwords/DSNs. Existing credential log protection
constraint in managed host remains a real blocker: no new LOGIN, secret,
password, shared admin DSN or permission grant in this increment.
A secure separately authorized service connection/authority must be
commissioned later; no generic fallback. No client or team access.

Rollback before first business record: separate owner-approved exact
empty-schema/role teardown, never automatic. After any actual business
record, preserve history and design a reviewed data migration; no
automatic DROP or destructive rollback. Installation failure is atomic
rollback within original transaction. All tests use synthetic localhost
PG, no actual customer evidence or production SQL.
