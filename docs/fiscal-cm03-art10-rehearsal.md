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
