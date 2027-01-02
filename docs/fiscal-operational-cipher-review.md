# Encrypted administrative control — review only

**No deployment, migration, live key, secret inspection, role change or fiscal
action.** The earlier plaintext candidate was reversed by its guard because
managed database roles have implicit read access. Do not enable that schema.
This is a separate alternative for **declared administrative operational
controls only**, not the fiscal ledger, original documents, acquisition,
liquidation, filing, VEP, payment, mail, or autonomous execution.

## Trust boundary
Two independently identified provider-managed database roles,
`supabase_etl_admin` and `supabase_read_only_user`, have existing LOGIN,
INHERIT, BYPASSRLS and implicit `pg_read_all_data` access. No grant to either
is made; explicit schema/table ACLs remain owner-only. DDL/each read/write
permit only their exact known role shape and existing read-only access to
ciphertext. Any other ordinary role effective readership, CREATE or write
privilege (including membership/SET paths, PG17 MAINTAIN), role shape drift,
explicit grant, trigger, rule, policy or owner mismatch fails closed.
RLS enabled without policies adds defense in depth, but does not conceal
from BYPASSRLS. Data API must remain OFF. Existing roles and schemas unchanged.

The dedicated high-entropy 32-byte key is held only by the trusted app
server, never Supabase, browser state/wire, Git, logs, or this fixture.
Separate HKDF domains derive AES-256-GCM and HMAC-SHA256 keys. HMAC lookup
is bound to exact verified plan, revision and full owning profile; actor
reference is keyed and encrypted with fixed-length UTC timestamp and
one of three bounded non-positive states. Database contains only opaque
key-epoch, lookup/event tags, unique 12-byte nonce and fixed-size
authenticated ciphertext. No CUIT, title, client, amount, date, actor,
note, raw evidence or positive tax stages in plaintext.
AAD binds ciphertext to exact opaque scope/event; event HMAC authenticates
canonical payload/deduplicates. Wrong key on an existing history, tampering,
future timestamp, stale/spoofed scope, unknown state, excess history or ACL
failure holds. Existing key epoch must match; no silent parallel history.
Expired (>45d) observations are not represented as current. Physical row
count, linkage by same opaque lookup/key epoch and database traffic timing
remain visible to provider; access to ciphertext is not network privacy.
Privileged DB owner/platform superuser can delete/rollback rows; no claim of
protection against that threat or a compromised app host/key. Provider read
roles must have no write/create privileges. An external monotonic trust
anchor would be required to detect malicious privileged rollback, and is
out of this narrow candidate. No plaintext fallback, no raw upload.

## One owner action, after review/tests
Only if the owner approves the new threat boundary (provider sees ciphertext)
and actual code/security review and normal CI succeeds: owner generates one
cryptographically random 32-byte (64 lowercase hex) key in their private
password manager/local trusted generator and enters **only**
`AMHUB_OPERATIONAL_CIPHER_KEY = "<private value>"` in authorized app server
Secrets or a protected server environment. No chat, clipboard inspection,
terminal arguments, or reading other secrets. Do not reuse AUTH_SESSION_SECRET,
database URL, demo credential or any token. The key must be stable across
reboot, with owner-side secure backup; no unreviewed rotation. Missing,
conflicting or malformed configuration disables the route before DB access.
Empty fixture uses only deterministic public synthetic values; no real key
has been generated. Do not enter a key until this exact path is reviewed.

After separately approved release, check admin-only preflight and existing
server owner match without showing credentials. Confirm new schema absent,
Data API OFF and exact provider role shape/write denial through catalog. Only
then require independently approved exact SQL DDL in
`deploy/review_only/fiscal_admin_operational_cipher.sql`, in the existing
owner console. The SQL creates only the new schema/table, enables RLS, leaves
old schema/roles unchanged, and rolls back on unexpected ACL. No automatic
migration/deploy. Confirm actual empty storage and normal authenticated admin
view without writing tax controls. Subsequent approved operator uses
exact selected plan and preview/confirm; no credential entry by operator.
Uncertain write must be manually verified, not retried blindly.
