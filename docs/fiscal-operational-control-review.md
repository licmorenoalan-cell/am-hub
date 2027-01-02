# Operative administrative observation (review only)
This is a real durable declaration channel, **not** source acquisition, an
independent receipt, the fiscal event ledger, actual calculation, VEP, filing
or payment. It does not bypass the existing scoped operator/reader guards.
An already authenticated AM Hub administrator may register an observed pause,
missing sources or documents locally under review for one exact current plan.
The official/fiscal stages and existing task remain untouched. Views are
separate and no client/team can see the control. It is not an autonomous
scheduler; a supported authenticated operator (e.g. scheduled normal browser
control) can perform the documented step after actual source verification.
No Worker, new API key, DSN or credential is required by this channel.

The ordinary AM Hub server connection must itself own the isolated schema and
table, with current_user=session_user. No creation in the app. No fallback to
a generic table. No plaintext client metadata, tax ID, amounts, filenames,
notes, raw evidence or passwords are stored. Only opaque current plan and full
identity/revision digests, scoped actor correlation, bounded reason, UTC date.
An observation loses currency when exact plan/profile identity changes.
A fresh admin/role check, serializable transaction, exact current scoped
inventory and explicit preview/confirmation are required. Confirmed retries
for the same intent are idempotent, not repeated operations. No official
positive states accepted; no scheduler, API, read/download permission given
by the observation. No state changes to cards.

Deployment prerequisite: separate informed review of the exact proposed
DDL in deploy/review_only/fiscal_admin_operational_control.sql; confirm the
existing trusted app role identity by catalog/owner metadata, not credentials.
The script creates a unique private schema/table, excludes PUBLIC, checks
effective ACL (including inherited access) and aborts transaction on drift;
does not grant any role or change existing schema/roles. Managed platform
default grants may cause rollback (HOLD; do not edit existing privileges).
Data API remains OFF. Only the verified app owner and already trusted
database superusers can read; no claim of isolation from platform operators.
No UI appears before exact storage is verified; no environment secret or flag
needed. Do not install until approved; do not perform DDL automatically on
deploy. If app role cannot be exact owner without new rights, stop. Ordinary
app release may be batched with #187 refresh after CI and authorization.
Then confirm one synthetic observation in isolated fixture only, check live
read-only view and ACL, and separately authorize actual operator's first
exact case. Do not claim end-to-end autonomous tax work or file/submit/pay.
