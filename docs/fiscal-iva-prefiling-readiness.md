# IVA pre-filing: preparation only

This local, read-only mode does not require an already-filed F2083. It does not
create an unfiled projection, verify an external operator's authority, determine
tax, write records, issue a F2051/VEP, or prepare/send mail. All execution and
eligibility remain HOLD. It is not a substitute for official source/portal
review and an accountant's per-document clearance.

Use only an independently reviewed private one-card projection for the genuinely
closed period, with actual profile/card/agenda and separately observed unfiled
status. No transaction reference or sequence is invented before filing:

- `alcance-preliquidacion.json` in the private case folder: exact
  `client, profile, cuit, card, period, route, clients, profiles, cards,
  reviewed_agenda_revision, reviewed_card_revision`. Route is
  `["IVA","NACIONAL"]`; known pending administrative card is required, but
  never proves absence of a filed declaration. No reference/sequence fields.
- Two distinct original official ZIPs in the private source folder, same closed
  period and capture day. Secure local read requires private directories and
  owner-only regular files; the embedded filename timestamp is a consistency
  check, not a signature.
- Private JSON on stdin: `format=AMHUB-IVA-PREFILING-READINESS-1`, asserted
  `role=admin_general`, `scope_sha256`, `period`, `observed_on`,
  `reviewed_on`, `profile_review_sha256`, `unfiled_review` containing
  `status=unfiled_observed, observed_on, sha256`, `files` mapping
  `ventas_raw, compras_raw` to each `name, sha256, review_sha256`, and
  `classifications` array. The review references are externally reviewed
  evidence references, not an authentication grant. Current date is Argentina
  time; captured and reviewed dates must be that date.

```sh
python -m scripts.fiscal_supervised_intake --private-dir /private/case \
  --iva-prefiling-readiness --replay-source-dir /private/source < /private/review.json
```

An empty classification array returns inventory/exceptions/missing review count,
not an assumed zero. A local private operator may obtain exact row pins with
`inspect_inventory`; each decision must explicitly include row pin and role,
treatment and reason, exact reported native VAT/candidate ARS as cent strings,
and evidence references (FX and credit note linkage when required). The
`ReviewedEntry` contract uses null for absent references. Unknown classifications,
aliases, residuals and rate discrepancies hold; no reason is inferred from
historic return membership. Partial review never emits a partial calculation.

Prior applied history and current independent deductions, balances and other
eligibility checks remain separate. Output is aggregate, contains no raw
records or source identities, and cannot trigger any fiscal action. No new
source exporter or production permission is installed by this mode.
