# Art. 10 CM03 historical comparison (offline synthetic rehearsal)

This is a **rehearsal only**, not an official portal parser, a tax
determination, a current-period classification or a filing path.
`review_historical_art10_fixture(files, pins, owner=..., period=...,
expected_reference=..., observed_on=...)` stops before extraction for a
non-00 fixture owner. Nothing is sent, written to AM Hub, imported, filed,
queued or paid. It does not change the Art. 2 or Art. 14 paths.

Why distinguish this case? A historical activity can display a positive
jurisdictional base with reported zero rate and another jurisdiction can
have zero base at a different reported rate, even when the printed
six-column CM03 monetary summary and monthly liquidation show zeros.
The former base must not be discarded; neither is a current legal
classification, deduction, exemption, tax amount, credit or available
provincial balance. Article 2 coefficient allocation is not applied to
this historical Art. 10 exercise.

The synthetic inputs are four privately pinned byte roles: original
5866 summary, separate accepted ARCA acuse, and two jurisdiction detail
prints (901, 902). The synthetic layout is intentionally discriminating:
one matching activity, positive base at reported 0% in one jurisdiction,
zero base at a nonzero reported rate in the other, no adjustments and
explicit zero historical reported tax/summary monetary fields. The generic
verified original/receipt pair checker is reused; original status,
sequence, owner, filing date/time, expected transaction, verifier,
inventory and amount totals agree. Each detail has an explicit synthetic
marker, exact owner and matching operator context, jurisdiction, period,
original sequence, filing date, reported Article 10, reported (not
interpreted) coefficient, complete visible single-activity and monthly
row inventory, and exact printed row/base/net totals. Unknown text,
foreign/swap identifiers, different activities, conflicting dates, absent
pages, ambiguous amounts, nonzero historical summary amounts and changed
hashes stop the rehearsal. These are sample-layout controls, not
assertions that actual Art. 10 declarations always have this structure.

The actual archive remains unsupported until all four exact files are
obtained privately on the authorized **SIFERE WEB — Módulo Consultas**
read-only path: DDJJ → Mensuales → exact historical closed month → exact
accepted original; download the native original 5866 and separate acuse,
then capture each original jurisdiction detail through its read-only
view. Record the selected owner, accepted sequence, exact transaction
and filing timestamp in the private approved scope; do not open a
filing-module draft, re-open a return or modify anything. If the national
panel is separate, capture it with the same selector context as a separate
role rather than reconstructing it. Do not assert TF/Principal indicators
or tax-treatment details from PDF extraction if they are not visibly
preserved; do not fabricate a transaction link where the print does not
contain it. Preserve raw originals and their separate SHA-256 fingerprints
using the established protected local archive/helper; no taxpayer
identifier, document, raw text, private path or hash in a repository.
Once captured, review the extracted actual layout and exact cross-role
invariants first; a later narrowly reviewed adapter can compare genuine
bytes without broadening the fixture gate. Unknown or nonextractable
layouts stay HOLD.

Separate provincial issuer evidence, current applicable Art. 10
classification/rates, actual period sales/attribution, other applicable
source deductions/previous use, balance and independent jurisdictional
coverage are not addressed here. A pinned historical document is not
evidence of the current period, authority to submit, or proof that a
payment occurred.

Existing source documentation:
- [SIFERE monthly instructions](https://webpreprod.comarb.gob.ar/descargas/faqs/sifere/76_sifere_web_pasos_ddjj.pdf)
- [SIFERE Consultas queries](https://ed.comarb.gob.ar/legacy/faqs/sifere/evento_85.pdf)

These links describe the consultation workflow; this rehearsal intentionally
does not rely on them to guess unobserved Art. 10 PDF fields.

Focused tests:
```text
python -m pytest -q tests/test_fiscal_cm03_art10_rehearsal.py tests/test_fiscal_cm03_art14_replay.py tests/test_cm03_notice.py
```

## Current Art.10 preparation and calculation rehearsal (separate fixture)

The current-period fixture in `am_hub_fiscal_iibb_preflight_fixture.py`
extends the **existing** jurisdictional calculation and deduction controls,
not the historical Art.10 reader, Art.2 allocation or XML writer.
`prepare_art10_fixture(manifest,evidence,observed_on=...)` returns HOLD
and the missing evidence roles or the fixed failed stage. Only when the
seven independent reviewed fictional source roles are all complete and
exactly match a single closed month does it return a **synthetic** proposal
for review by jurisdiction and activity (base, separately reviewed
treatment/rate, determined tax, deductions, prior balance, payer/favor).
It is not an actual statement, legal treatment decision, import file, or
authorization. The existing ordinary Art.2/ARBA modes retain their
original contracts unchanged.

This route uses `CM_ART10`, `SOLO_FIXTURES`, an explicit DEMO profile
and 00-prefixed synthetic identity, and distinct current coverage
`original_art10_explicit_assignment_reviewed_no_minimum_adjustments_fixture`.
All evidence shares the exact owner, route, fiscal month and observation
date and is pinned independently in the manifest. The roles are:

1. **registration**: explicit current reviewed original Art.10 activity,
   unchanged registered jurisdiction/activity inventory, explicitly no
   minimum effect for the fictional case. Not a current Padrón lookup.
2. **bases**: independent devengado income, documented exclusions and
   taxable base by activity and **each** synthetic current-month document,
   with totals that reconcile. No IVA aggregate or historical balance is
   reused. A zero-activity inventory and zero amounts must be explicit.
3. **assignment**: a separately reviewed direct assignment of each exact
   document to the entire current jurisdiction roster, explicit zero
   rows where applicable, with exact sum of allocated cents equal to the
   document's reviewed base. Duplicate aliases, dates, documents, missing
   jurisdictions and residual cents fail closed. No CM05/unified
   coefficient, nor generic legal attribution percentage, is calculated
   or reused. The fictional direct assignment is itself a reviewed input;
   it does not establish that a given real location/domicile qualifies.
4. **rates**: independently reviewed exact current month, jurisdiction and
   activity treatment and rate. A positive taxable base with an explicit
   reviewed zero rate is preserved separately; a zero number alone is not
   accepted and is never interpreted as exempt/not taxed. An actual
   exemption, special benefit, changed treatment, minimum, or adjustment
   requires a separately reviewed contract. No historical rate is carried
   forward.
5. **deductions** and **carry**: the existing independent R/P/bank
   allocation and prior declaration/current use controls, including
   duplicate/alias and cross-jurisdiction safeguards. A reported previous
   balance does not establish current availability. No cross-jurisdiction
   offset or SIRCREB redistributing.
6. **control**: distinct independently stipulated fixture totals per
   jurisdiction, per activity/jurisdiction and **per document assignment**,
   plus the deduction inventory and banking group totals. Matching an
   aggregate cannot conceal a swapped document attribution, even if
   per-jurisdiction totals stay the same. No missing value implies zero.

The example uses independent fictional base and rates, with a positive
allocated taxable base at an explicitly reviewed zero rate in one
jurisdiction and a taxable amount in the other; the resulting synthetic
credit and debt stay separate. It does not reproduce the values, activity
identifier or classification of the earlier private visible capture.
No generated XML, official preliminary declaration, values usable for
actual filing, or writer added.

Before a real current-period Art.10 pilot after close: obtain the exact
authorized scope/card, verify the current Padrón and applicable legal
activity/regime, current month official originals and accounting devengado/
exclusion evidence per document. Independently review the actual activity,
location, professional establishment and other facts justifying each
jurisdictional attribution; obtain binding applicable rate/treatment
evidence for each activity/jurisdiction, eligible deduction and use
history and current provincial balances. Then compare the real official
preliminary SIFERE view by row and jurisdiction. Obtain and validate the
observed current Art.10 form/import layout if available; do not repurpose
Art.2 XML or invent it. Only a separately authorized real provider and
submission operation may follow. A previous period's report, including
the reviewed visible historical comparison, supplies no current values or
authorization.

Focused regression:

```sh
python -m pytest -q tests/test_fiscal_cm_art10_preparation.py tests/test_fiscal_iibb_preflight_fixture.py \
  tests/test_fiscal_cm03_art10_visible.py tests/test_fiscal_cm03_art10_rehearsal.py \
  tests/test_fiscal_cm03_art14_replay.py tests/test_fiscal_iibb_chain_fixture.py
```

### Current Art.10 multi-office case: independent 80/20 arithmetic fixture

Official COMARB sources consulted on 29/12/2026:

- [Convenio Multilateral, regímenes especiales, art. 10](https://www.ca.gob.ar/ordenamiento-juridico/convenio-multilateral-comarb/regimen-de-distribucion-de-ingresos-regimenes-especiales).
- [Texto actualizado, atribución del 20% de arts. 7 y 10](https://www.ca.gob.ar/resoluciones-comarb/download/446-ta/8680-texto-actualizado-atribucion-20-del-art-7-y-art-10-del-cm), arts. 1–3 (RG 1/2021 y RG 13/2021).

Art. 10 apportions 80% of qualifying professional fees to the jurisdiction
of performance and 20% to the office jurisdiction. For qualifying offices
in several jurisdictions the latter part is allocated in proportion to
actual office expenditures in those jurisdictions (both computable and
noncomputable). The source is the most recent balance closed in the
previous calendar year, or expenditures from that year where no balance
is prepared. In the first activity year or first multi-office year,
the office share splits equally. A jurisdiction can receive both the
performance share and part of the office share. Office qualification
requires the applicable facts and the referenced guidance; registration,
a mailing address, or a historical SIFERE row does not by itself show a
qualifying office or where the service was actually performed.

The distinct fictional coverage
`original_art10_multi_office_80_20_current_review_fixture` adds two
separate evidence roles to the existing seven-role current Art.10 fixture:

- **offices**: independently reviewed situation and year (explicit first
  activity year or first multi-office year), inventory of qualifying
  physical offices in at least two registered jurisdictions, applicable
  month, and distinct evidence fingerprints. For a first year, no
  alternative expense weights are accepted. Otherwise, require complete
  reviewed actual office costs in **every** qualifying jurisdiction,
  each with explicit computable and noncomputable amounts, correct prior
  calendar year and a separately reviewed basis (latest balance closure
  in that year, or the full preceding year for the no-balance case).
  Total office cost must be positive in this latter branch; unverified
  or missing costs, or a zero total, never trigger equal weights by
  default. Evidence fingerprints in this fixture distinguish fictional
  proof roles; they cannot establish real authenticity.
- **service_locations**: exact document/date and independently reviewed
  location of actual performance, a single registered jurisdiction per
  document for this narrow fixture. Do not derive it from the invoice
  recipient, registration or an office address. A multi-location service
  needs its own reviewed extension.

The arithmetic subset is limited to reviewed qualifying fees without
nonzero exclusions, because the official rule attributes income and
a rule for the allocation of exclusions has not been established in this
fixture. Any nontrivial exclusion stays HOLD for independent treatment
and allocation review, not a new inferred net-base percentage.

Only after these facts does the fixture compare each independently
provided current assignment against the 80/20 arithmetic, and then
against the separate per-document and per-activity control. It uses exact
rational arithmetic (no unified coefficients), keeps the two portions
additive in the same jurisdiction, and requires exact cent allocation.
It **holds** when cents cannot be allocated exactly; no rounding or
residual-allocation policy is inferred from these sources. Rates,
deduction and carry controls remain unchanged, with explicit zeroes,
no inference of exención, and separate jurisdictional outcomes.

Two independently stipulated **synthetic** examples with an eligible
base of 1,000 in CABA and separately reviewed qualifying CABA/PBA offices:

- first activity or first multi-office year, equal office shares:
  CABA 800 + 100 = 900; PBA 100;
- later year with reviewed prior-year office costs in ratio 60:40
  (including both computable and noncomputable costs):
  CABA 800 + 120 = 920; PBA 80.

These examples do not say that the actual taxpayer has two offices,
performs the activity in CABA, qualifies for Art.10, or has these bases,
expenses, rates or balances. They prove calculation consistency in
the synthetic route only. The generic direct-assignment fixture retains
its separate narrower contract and does not assert this multi-office
rule. For a real December pilot, confirm qualifying offices, inception
of activity and of multi-office status, actual performance by document,
prior-year office cost inventory and basis where applicable, current
period treatment and deductions before deriving attribution. Keep a
current independent SIFERE preliminary and separate authority review;
no XML, filing, VEP, payment, or writer is introduced.

Run: `python -m pytest -q tests/test_fiscal_cm_art10_multi_office.py tests/test_fiscal_cm_art10_preparation.py tests/test_fiscal_iibb_preflight_fixture.py`.
