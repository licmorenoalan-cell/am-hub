# Operational IVA acquisition: private one-card preparation plan

## What exists, and what does not

The existing Mac restricted sender/reader in this repository is for Zoho,
not a live ARCA acquisition connector. `OfflineAcquisition` accepts only
`fixture:` sources; `FixtureBrowserDocuments` uses intercepted localhost
fixtures with synthetic taxpayer scope. `PortalRead` is a post-filing
protocol, not an authenticated portal client. Do not repurpose those fixtures,
reuse browser session material, or call presentation services for reads.
The existing live Drive read acquisition is separately scoped and uses
only an explicitly provided short-lived read-only grant; it does not grant
ARCA access.

An authorized operator with a delegated live session is the only currently
verified operational path for ARCA originals. This change prepares the
private scope and enumerates the required read-only capture steps; it
does not enter the portal, create a permission or validate a session.
No live source authorization follows merely from a previously approved
safe AM Hub deployment.

## Generate a current prefiling scope

1. On the **exact** closed IVA card in **Tareas internas → Centro de tareas →
   Tablero**, as an authenticated general administrator, use the already
   configured **Permiso temporal de exportación IVA**. A fresh password
   login, active authorized account, single exact card and profile,
   unchanged revision, same existing one-download three-minute permit,
   and its atomic consumption are still required. Nothing here installs
   permission infrastructure or turns on the feature flag.
2. Choose **Preparación de período cerrado**. It appears only for a
   **Pendiente** card for a closed month (Argentina time). Confirm. The
   same private noncached download mechanism outputs
   `alcance-preliquidacion.json` instead of the historical `alcance.json`.
   It contains the same minimum card, taxpayer and profile fields, the
   derived card and agenda revisions, **no invented transaction/sequence**.
   This does not prove the declaration is unfiled. The duplicate/exact
   scope and state checks run again before consumption. Legacy historical
   export is unchanged; the newer protected scope exporter is required.
3. Preserve the exact downloaded file in a private case directory
   (0700, file 0600) outside the repository. Do not recreate an approved
   projection from guesses or use an earlier card. On December 26 there
   is intentionally no prefiling scope for December; after the month
   closes, use the actual pending December card and reviewed legal date.

## Produce the read-only acquisition plan

The folder with the already approved stable Drive purchase-source policy
must remain separate and private. The request only binds the exact
previously reviewed files, not a password, new grant or permission:

```json
{"format":"AMHUB-IVA-ACQUISITION-PLAN-1","scope_sha256":"<reviewed scope SHA256>","policy_sha256":"<reviewed policy SHA256>"}
```

```sh
python -m scripts.fiscal_plan_iva_acquisition --private-case-dir /private/case \
   --drive-policy-dir /private/policies < /private/plan-request.json
```

No output contains taxpayer, client, profile, card ID, paths, hashes,
secrets or invoice amounts. The only successful plan status is
`operator_plan_only` with HOLD, all authority/session/action flags false.
Missing or changed scope, open period, unknown/pending purchase-source
policy and an unsafe private file are held. It never constructs a new
case or creates an authorization.

For the simplest genuine case, after January 1 and *only* if its reviewed
policy is explicitly official-only, use the following order with the
restricted existing Mac workflow. For an approved Drive client, use the
same sequence **plus** its existing separate scoped Drive capture. Never
default unknown policies to official-only; a Drive case is not switched
to the simpler branch automatically.

- **First gate:** on the delegated Portal IVA session, consult the one
  exact owner/period in DDJJ presentadas. If already filed, ambiguous,
  session expired, or no exact row/status, stop the prefiling path:
  use the separately authorized historical consultation if appropriate.
  Preserve the actual scoped observation privately. A request for that
  check is not permission to create a new return.
- **Then, after the verified unfiled observation and explicit scope
  approval for each operation:** capture current registration/profile;
  Mis Comprobantes Emitidos and Recibidos original supported CSV ZIPs
  **or native XLSX** for the exact closed month; Mis Retenciones
  current-period IVA retenciones and percepciones original exports for
  the reviewed regimes. Record owner/period, source view, exact capture time,
  coverage, and immutable source/review hashes privately. Query and
  download permissions are distinct. The typed V2 one-card path
  admits the already reviewed native XLSX layout with its exact
  separately reviewed query and immutable source bytes; never rename or
  repackage it as an official ZIP. A genuine zero-result native export
  may have the one observed cell-free physical trailing row; only an
  explicit reviewed row count of zero admits that exact layout. A
  missing export, an incomplete cutoff, or other unsupported XLSX
  layouts still HOLD. With a Drive-required policy, the existing
  independent cross-check currently requires the exact official ZIP;
  XLSX alone cannot satisfy that additional comparison.
- Independently capture the previous filed F2051/accepted receipt,
  prior deduction-use evidence over the applicable five previous
  months, and current Sistema de Cuentas Tributarias balance/use/
  adjustment/payment evidence. The previous filing is not proof of
  independent current availability; a no-rows query is not automatically
  proof of zero or complete deduction coverage. For native invoice
  facts, acquire originals only from an exact authorized source if
  present; a raw ledger export is not the invoice original or proof of
  business treatment. When no native source can be verified, do not
  invent item descriptions or tax eligibility.
- For a Drive-required case, run the *existing* separate private,
  scope/allowlist-bound Drive acquisition, with its own approved read
  grant and exact folder; then its purchase comparison. Do not acquire
  a Drive token in this plan or use a general credential.
- Reuse `fiscal_supervised_intake --iva-prefiling-readiness` for the
  supported legacy ZIP/classification review, or the existing
  [typed V2 one-card CLI](fiscal-iva-one-card-pilot.md) for exact
  native XLSX or ZIP source review and recurring facts. Reuse the
  prior-history reviewer for item-level application, and
  `fiscal_prepare_iva` as appropriate to its native document
  facts/recurrence/purchase-source gate. See the
  [zero-sales operational closeout checklist](fiscal-iva-zero-sales-closeout.md)
  for the distinction between preclose files, fresh scope, documentary
  candidates and actual preliquidation readiness. Preserve the source/review
  packets; these tools cannot infer a missing independent current
  balance or a valid prior use. No production current-scope ARCA reader
  or calculation provider is newly installed. The synthetic preview
  and notice rehearsal do not change that barrier.

Stop on a stale/mismatched scope, unsupported layout, review exception,
MFA/CAPTCHA or session loss; do not request reauthentication beyond the
separately authorized workflow. Do not use new DDJJ, rectify, import,
VEP, pay, post/modify any record, or send mail using this acquisition
plan. A later production executor needs its own reviewed session/source
binding and separately authorized operations.
