# Operator-acquired current IVA originals: private intake and audit

This is the next read-only step after the **existing** protected
`alcance-preliquidacion.json` export and `fiscal_plan_iva_acquisition`.
It consumes real-format supported original exports already acquired by a
separately authorized supervised operator. It is not a synthetic-only
preview or a portal connector. It creates no new permissions, credentials,
portal session, DB records, fiscal declaration, VEP, email or files. The
production calculation/writer paths remain closed.

After the period closes, preserve the approved scope and plan, the source
originals and explicit observed reviews in owner-only directories outside
the repository (0700/0600). Do not rename, fabricate, manually type invoice
rows, or repackage an incompatible export. The intake binds the exact
plan/scope/current month/observation day and stable purchase-source policy.
The first gate is a reviewed, present-day operator observation of the
unfiled status; `already_filed` or `uncertain` stops before subsequent
captures are read. A pinned observation is not an authentication or
authoritative statement from the portal itself.

## Capture index

One small private JSON index contains the exact fields below. All file
references are exclusively `{"name":"<unchanged local basename>",
"sha256":"<reviewed exact bytes>"}`. The plan and unfiled review are in
the case folder; current sources/profile/reviews/preparation request in
the source folder. The optional prior-history manifest is in the separate
history folder. Use explicit null for unavailable roles; no implicit zero.

- `format: AMHUB-IVA-ACQUIRED-INTAKE-1`, `plan` (reference to the original
  reviewed acquisition-plan request JSON), `scope_sha256`, `period`
  (YYYY-MM), `observed_on` (current Argentina date after closing).
- `unfiled`: `status` = `unfiled_observed`, `already_filed` or `uncertain`;
  `review` = exact retained operator observation proof reference.
- `profile`: existing reviewed current-profile JSON reference (including
  actual registration and normative evidence references for the current
  scope), or null. No inferred standing treatment.
- `sources`: exact keys `ventas_raw`, `compras_raw`. Each may be null or
  `{"coverage":"complete","file":<ref>,"review":<ref>}` for the supported
  original CSV ZIP and separate operator capture review. A `partial`
  capture is retained as incomplete. A `no_rows_observed` observation
  supplies the reviewed observation with `file:null` and **is not zero**.
- `deductions`: exact keys `source_ret`, `source_perc`, same capture
  structure but observed Mis Retenciones IVA source XLSX. Existing strict
  source reader checks supported layout, date, regime, certificate and
  multiplicity. It does not prove owner (not in source rows), completeness,
  prior usage or current deductibility. No rows observed is not zero.
  Current typed V2 only: an original, physically header-only workbook
  matching the exact ordinary R/P schema may report zero *documentary rows*
  with a separately pinned exact reviewed query, using the explicit
  `complete_exact_filter_empty_export_reviewed` coverage and integer count
  zero (see [current triage](fiscal-iva-current-triage.md)). No currency
  amount, eligibility or available balance is inferred. The legacy and
  historical parsers continue to reject empty files. A no-row observation
  without an actual original export remains not-zero/HOLD.
- `prior_history`: exact reference to the existing reviewed five-month
  prior-history manifest, or null. Preserve that manifest in the separate
  history directory and each period's files in its private YYYY-MM
  subdirectory. Previously verified archived originals can be reused by
  exact reviewed pins, without a redundant download. Existing
  `review_prior_history` validates target owner/period, original
  F2051/acuse and the source/applied histories independently.
- `current_balances`: separately retained exact current SCT balance/use/
  adjustment/payment review document reference, or null. The present
  reader only validates the source pin of this role: current independent
  availability is still unverified. No invented balance or inferred
  prior-period credit use from the most recent return.
- `prepare_request`: exact reference to the existing native
  `AMHUB-IVA-PREPARE-1` request, or null. The already supported packet
  format and its independent native invoice facts, policy, reviewed
  treatment rules and historical items remain the only preparation inputs.
  The intake never constructs a synthetic business criterion.

A single captured role cannot reuse another role's exact metadata/file
hash or local filename in the same folder. Top-level pins are rechecked
before returning an audit. Nested readers still verify their own exact
evidence.

## Run in one step after acquisition

```sh
python -m scripts.fiscal_review_iva_acquired \
  --private-case-dir /private/case --source-dir /private/captured \
  --drive-policy-dir /private/policies \
  --history-dir /private/historical-evidence < /private/capture-index.json
```

For a Drive-required case, pass the existing confirmed private capture
with `--drive-capture-dir /private/drive-capture` (or the existing manifest
in the case directory with `--drive-manifest`); missing capture is held
rather than silently switching policy to official-only. This argument
does not acquire Drive files or obtain an OAuth token.

The command builds the existing `AMHUB-IVA-PREFILING-READINESS-1` manifest
**in memory** only after the first gate, profile, both supported original
ZIPs and separate reviewed bytes match. It invokes existing prefiling
validation, then (when supplied) the existing native preparation runner:
the operator does not manually retype source refs/classifications into a
second manifest. Initial classifications are empty, not guessed. Missing
or incompatible input is held; the current strict readers decide whether
the original formats or proposed classifications are supported.

Default output is aggregate states, counts and HOLD action-readiness only.
A source present in the audit is not authority, independent availability,
eligibility, prior usage, or payment. To retain the private prepared
manifest and lineage, use `--emit-private-audit` and redirect only into a
**new** owner-only file outside the repository (for example, set
`umask 077; set -C` before redirection). The private audit includes the
capture-index refs, generated prefiling manifest and preparation lineage
when available, independently reviewed prior-history report and readiness
gates. Do not display, email or publish it; the default has no identities,
filenames, hashes, invoice values or raw exceptions.

## Remaining operational gates

For an actual IVA December pilot, the month must first close. The operator
still needs the exact live delegated consultation/download permission and
session, actual unfiled observation, current original source bytes,
reviewed profile and treatment coverage (including native goods/services
evidence and standing criteria), current source deductions and prior use,
and independently verified current balance/use/adjustment data. This
intake materially removes repeat manifest composition and classification
handoffs, but does not supply those facts or a live connector. Even a
complete documentary preparation remains HOLD for computation eligibility.
Separate authorization and verified original filing/receipt must precede
VEP and notice/draft handling; payment and current debt are independent
evidence. Existing writer flags remain untouched.
