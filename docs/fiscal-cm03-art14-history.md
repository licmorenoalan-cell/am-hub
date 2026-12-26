# Historical Art. 14 CM03 documentary corroboration (private)

The actual captured source layout differs from the existing synthetic
CM Art. 2 preflight. This module does not loosen the synthetic Art. 2
coefficient, rate or base controls, and computes no new tax.

- Official Consultas documentation: [monthly declarations and payments](https://ed.comarb.gob.ar/legacy/faqs/sifere/evento_85.pdf).
  It distinguishes declaration/payment queries from debt determination in
  each jurisdiction.
- [SIFERE monthly manual](https://webpreprod.comarb.gob.ar/descargas/faqs/sifere/76_sifere_web_pasos_ddjj.pdf),
  pp. 7–8, distinguishes start-of-activity Art. 14 from Art. 2 with zero
  coefficient. A historical zero coefficient must not be reinterpreted
  as an Art. 2 or current-period allocation.
- [SIRCREB official query description](https://www.comarb.gob.ar/descargas/sifere/resoluciones/2015-8.pdf)
  describes monthly retention/distribution lookup, not independent local
  debt or all-source deduction completeness.

`review_historical_art14(files,pins,owner=...,period=...,
expected_reference=...,observed_on=...)` consumes only exact private pinned
PDF bytes. Four roles required: `ddjj`, `acuse`, `jur901`, `jur921`.
The first pair is the exact original accepted one-page 5866 CM03 + ticket,
reusing current strict checker plus observed positive full text inventories,
explicit zero six-column jurisdiction and total rows, verifier and exact
filing scope. This narrow layout only supports the two observed jurisdictions
and explicit all-zero monetary values. Additional layouts require actual
evidence; no inferred eligibility, no current debt or payment.

The jurisdiction detail files are browser-printed official Consultas
views, not native issuer bytes. Exactly three observed wrapped activity
rows in each, Art. 14 explicitly, original sequence shown as -0, owner,
period, jurisdiction, filing date and zero coefficient; exact visible
base/adjustment/net/tax and all reported monthly monetary rows zero.
Activity codes and descriptions must be identical and unique across the
two prints; only the observed manufacturing/wholesale/retail description
family with exact wrapped grammar is admitted. Status, denial, observation
and other control text in description fields is held. The normalized
representative name and identity must also match across print context
(no legal authority inferred). Rates are historical reported values only,
not legal or current applicability. TF/Ppal marks and national totals are not in the extracted
text of these prints, so no values are inferred. The detail lacks exact
declaration transaction reference: context match only, not exact linked
transaction/authenticated source. Capture/selector evidence is external
and must be preserved. No new return, filing, VEP, payment or email.

Optional pair of independently captured read-only SIRCAR query prints
`sircar_ret_921`, `sircar_perc_921`: exact observed one-page layout, owner,
same representative context, jurisdiction 921, same start/end period,
correct type and explicit no rows + query total zero. No agent-filter
value embedded in text; an operator must separately evidence all-agent
selection. This is only one source's scoped no-row observation, not
deductions zero or exhaustive coverage. Missing other jurisdictions,
SIRCREB/SIRCUPA or SIRTAC inclusion and SIRPEI padron-only observations
are not deduction-zero proofs and are not ingested. A supplied invalid
query remains a separate HOLD and cannot change documentary detail status
or enable any action. All execution/eligibility/independent balances
flags remain false.

Use the existing strict `read_private` helper for the owner-only
local directory and unchanged bytes; pins are archive fingerprints,
not issuer authentication. Output aggregates only, no account/agent
identifiers, paths or raw records. Do not persist into AM Hub or send.
