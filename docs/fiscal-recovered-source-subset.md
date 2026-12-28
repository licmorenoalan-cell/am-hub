# Candidate rebuilt from independently recovered source modules

This branch is a new, narrower offline change based on merged #131
(dd94b4ebf274960f4246dfabe52bd92363e985e6). It is **not** the complete
previously tested frozen tree. Six code modules survived as exact blob
matches in a replay directory. No actual fiscal record, credential,
generated document or prior test suite was recovered into this checkout.
The new tests are independent and entirely synthetic.

## Read-only functions

- `review_current_source_inventory` / `review_current_source_packet` in
  `am_hub_fiscal_arba_deduction_replay`: native local ARBA deduction
  download for a closed period, exact observed P/R/B ZIP records with
  independent hash. The existing historical reader is unchanged. Separate
  raw sources, signed reversals, blank/repeated references and reported
  bank currencies; missing or unsupported sources remain unknown, not
  zero. No actual deduction eligibility, prior use, coverage or current
  availability is established. A private CLI reads a manifest on stdin:
  `python -m scripts.fiscal_review_arba_current --private-dir <private-dir>`.
  Manifest keys: format `AMHUB-ARBA-CURRENT-DEDUCTIONS-1`, route
  `["IIBB","BUENOS AIRES"]`, owner_cuit, period, observed_on, source
  (`{name,sha256}` or null). No portal access.
- `review_operator_transcript` in `am_hub_fiscal_cm05_legacy_review`:
  pinned original PDF plus pinned operator JSON array of four extracted
  strings. Only pages 1 and 3 are semantically reviewed. The observed
  pypdf native text and independent PyMuPDF sorted transcript must match
  exact jurisdictional rows, the historical summary coefficient and five
  money fields, and the new unified section's three coefficients and
  start date. Four sums must be exact. Other families fail closed; blank
  pypdf extraction remains external-transcript-only. No effective annual
  sequence, source authenticity, lawful coefficient applicability or
  storage/calculation is certified. The legacy extractor behavior is
  otherwise unchanged. The separate `review_legacy_pdf` and
  `review_saved_inventory` are structural diagnostics, not active
  coefficient evidence.
- `parse_native_vep` and `parse_native_paid_receipt` support the observed
  single-item IVA (30) and SIFERE CM GCBA (5825) schemas only. The same-day
  phrase must agree with the printed generation/expiration dates. A paid
  receipt is not current issuer imputation. The typing is importable
  under Python 3.9.
- New narrower `review_archived_iva_payment` in
  `am_hub_fiscal_recovered_iva_payment_review` takes exact, separately
  pinned PDF bytes (`files`, `pins`, owner, period, reference, observed_on),
  requires original accepted F2051/acuse layout and identity/integrity,
  and independently compares the native receipt to declared positive
  amount and exact filing reference. An earlier VEP of a different
  amount/reference can be kept as a separate observed conflict, not marked
  paid. Reported zero is not payment; absence of a VEP/receipt cannot
  justify generating a new one. This helper supports IVA only; no
  independent CM payment bridge, mail attachment/replay verification or
  full postfiling orchestrator is asserted recovered. It never accesses an
  account, writes state, issues a VEP, presents, pays, drafts, sends or
  closes a card.
- Recovered `verified_cm03_facts` exposes the exact existing paired
  jurisdiction amounts while retaining the established strict checks; the
  existing interface and aggregate remain unchanged. Recovered IVA compare
  labels reconciled final zero distinctly, not as paid.

All of these functions remain offline and are not connected to production
writer, scheduler, UI, secret, permission or service settings. No new
credential or endpoint is introduced. No historical proof is treated as
current authority. The lost iterations on typed preparation/technical
candidates, deduction triage, calendar monitoring, and full postfiling
review are **not** restored here. They require independent development
and proof; the earlier test count is not a claim about this new candidate.

### Additional observed archived IVA original layout

The retained older F2051 print has exactly twenty nonblank normalized rows:
original owner/period/sequence, presentation date and transaction, declared
MD5, complete positive payable determination/monthly tax panels and two
legal attestation lines. The corresponding separately accepted SETI V101
receipt has exactly twenty-three rows, a five-digit verifier and an extra
eleven-digit authenticated-presenter label. It is validated separately
with the same complete issuer/form/30/19/19, exact owner, period,
transaction, date, independent declared MD5 tokens and receipt inventory
controls. The printed operator and verifier are neither padded nor used as
authority. The existing twenty-two-row modern receipt and explicit
presented-original marker remain unchanged and cannot be interchanged with
the older pair. The exact older positive print additionally requires all
eight monetary labels and existing reconciled arithmetic; unknown or
missing/extra labels, conflicting identity, or non-original sequence stay
held. No inferred effective return, debt, imputation or payment authority.
