# Fiscal portable fixture: no execution in production

This is an OCI image for a disabled smoke check and an isolated synthetic
race test, not a real portal or Zoho worker deployment. It has no production
connector, URLs, credentials, browser, IAM grants, schedule or deploy command.
The only opt-in exercise requires both a specific CLI argument and a fixture
flag. It reaches just fixed names on the internal container network.

```sh
bash deploy/portable_worker/test-containers.sh
```

The test builds from an allowlisted Docker context, runs as UID 10001
with a read-only root and no Linux capabilities, and creates a dedicated
internal network without published ports. A fresh synthetic PostgreSQL
database is shared by two concurrently started worker containers and a
third, fresh replay container after deleting the first workers and restarting
PostgreSQL with its original volume. The Mail fixture increments its accepted
POST counter and closes the connection without replying. The invariant is
one POST and one durable `uncertain` claim with no message ID. Only the
runner's synthetic containers/network/database are cleaned up. Test fixtures
never share a journal with prod.

The approved order and claim are now checked within the same PostgreSQL
transaction and row lock; the approved payload is returned only after
commit. The isolated runner also exercises rollback before transport
and revocation blocking a later attempt. A POST already attempted cannot
be undone by revocation; it remains pending reconciliation. This is
fixture wiring, not a production database permission or migration.

`test-containers.sh` also runs an independent simulated Monotributo
period: an early event does nothing; at the catalog date it takes the
approved order, downloads an existing one-page synthetic VEP over GET,
reconciles identity/status/deadline and pinned PDF hash, prepares a
private temporary attachment, creates one mock draft, then verifies
its bytes on two separate processes. It never emits or pays a VEP.
`created` in the journal denotes a draft ID; readback is the separate
verification and does not imply delivery or payment.

The default command prints `worker_disabled` without network access.
`cloud-run-job.yaml.example` is a review-only manifest with missing
project/identity/image, one task, parallelism one, zero task retries, 120 s
timeout, and no Scheduler trigger. It would only run the disabled check;
the three-container test remains in CI. Both Cloud Run and Cloudflare
Containers can use the same Linux OCI build once tested on their platform;
the latter requires a separately reviewed Worker controller. Do not
assume that an ephemeral filesystem preserves SQLite or that a bucket
is a transactional replacement for PostgreSQL.

## Approval and rollout steps

1. Before resources: confirm provider, project, region and allowed spend.
   Google Cloud enrollment and terms are still pending. Candidates for
   a synthetic test: `us-central1` (Iowa), `southamerica-east1` (São Paulo),
   `southamerica-west1` (Santiago). Confirm region/data policy for real
   work and colocate database, image registry and logs as appropriate.
2. Once explicitly authorized: use one staging Artifact Registry and
   a dedicated task identity, no access to AM Hub or Zoho. Push only the
   reviewed `linux/amd64` image and pin its digest. Use the template for
   a single **manual** job run; verify `worker_disabled`, no external
   calls and no public endpoint. Do not enable Cloud Scheduler.
3. A separately approved active fixture test can use a staging-only
   PostgreSQL journal, isolated identity and simulated transport. The
   schema in this folder is the race test schema, not a production
   migration. Before any real job, integrate the journal with the approved
   obligation/revision gate and an isolated DB role. State, IDs and
   uniqueness must survive a restart or concurrent execution. Stop
   on unknown results; never recreate from missing evidence.
4. Before real Zoho: authorize a new OAuth grant for that host, use a
   secret manager and exact runtime identity, no transfer from Mac.
   Confirm exact destination and approval, binary/image and journal, then
   approve a single test separately. Scheduler is a later decision:
   delivery is at least once, and Cloud Run tasks retry three times by
   default. Keep retries zero for the first manual test. The durable
   claim is needed even with retries disabled. Do not attach fiscal
   portals, present, generate VEP, or enable sending as part of this work.

## Cost reference (not a quote)

At the displayed `us-central1` Jobs rates, 1 billed hour at 1 vCPU /
512 MiB = 3,600 vCPU-seconds and 1,800 GiB-seconds, about **USD 0.0684**
before free allowance: 3,600 × $0.000018 + 1,800 × $0.000002.
Jobs bill at least one minute per started instance. The monthly allowance
shown is 240,000 vCPU-s and 450,000 GiB-s, measured at Tier 1 rates and
shared per billing account. Check region and remaining allowance. Forecast
also registry storage (first 0.5 GiB-month/account free), network/logs,
and the DB/storage, which may be the real recurring cost. Secret Manager
is unused in this fixture; its published allowance is 6 active versions
and 10,000 access operations monthly per billing account. Document/object
storage is unnecessary for the smoke test; future Cloud Storage storage
allowances depend on region (the 5 GB-month allowance is in eligible US
regions), plus operations/network. None of those quotas justify assuming
the price is zero. Set a project-scoped budget **alert**, not a hard cap;
retain the one-task and timeout restrictions and leave the timer off.

Official: [Jobs pricing](https://cloud.google.com/run/pricing),
[regions](https://docs.cloud.google.com/run/docs/locations),
[retry defaults](https://docs.cloud.google.com/run/docs/configuring/max-retries),
[Scheduler delivery](https://docs.cloud.google.com/scheduler/docs/overview),
[Secret Manager](https://cloud.google.com/secret-manager/pricing),
[Artifact Registry](https://cloud.google.com/artifact-registry/pricing),
[Cloud Storage](https://cloud.google.com/storage/pricing),
[budget alerts](https://docs.cloud.google.com/billing/docs/how-to/budgets).
