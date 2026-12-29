# CM03 Art. 10 — contextual historical visible-UI comparison

Separate from the strictly synthetic original-PDF rehearsal, this offline
adapter accepts the bounded UTF-8 JSON bytes of a manually structured
transcription of authenticated **SIFERE WEB – Módulo Consultas** visible
screens. The attempted native download returned
`ERR_BLOCKED_BY_CLIENT`. The adapter neither makes a browser/API call nor
tries to work around that block. It does not accept a manufactured PDF,
claim an acuse exists, or substitute UI transcription for original issuer
evidence. All source-authentication, current-treatment, balance, authority,
calculation and fiscal action flags remain false/HOLD.

Entry point:
`review_historical_art10_visible(raw, VisibleScope(...))`, from
`am_hub_fiscal_cm03_art10_visible.py`.

The caller supplies an exact reviewed selector context and SHA-256 of the
private capture: holder, CUIT, historical period, filed date, separately
observed ARCA and SIFERE reference, activity code, observation timestamp
with Argentina offset, sede. It is critical that this context be reviewed
before accepting any untrusted bytes; the parser never derives the trusted
scope itself. The prior private capture was separately reviewed by the
operator who opened the live service; replaying against that pinned
observation is contextual comparison, **not independent authentication**
of those references, holder or session. The exact digest, selector,
references, raw transcription and all outputs with real reported amounts
remain private. The report excludes holder, CUIT, transactions, raw
activity code/description, and document paths.

The narrow observed transcription schema requires the exact source label
and blocked-native-PDF status, explicit caveats, bounded original filing
listing (5866 version 600, sequence 0, valid closed month and filing date),
two details (901 and 902), seven transcribed values per jurisdiction and
total row, full monthly and two identically reported general-total
inventories, and the country panel with exact activity, declared Article
10, sede and two reported coefficient entries. The original listing's
transaction labels must agree with the reviewed scope. The jurisdictional
details have no transcribed transaction reference and the country panel
has no independently transcribed transaction/filing date: compare the
identifiers actually present, but never claim that those panels have
embedded transaction linkage. Summary column labels aren't transcribed,
so their exact count and aggregate consistency are checked without
assigning invented semantics.

The supported narrow case has zero monetary monthly/summary amounts,
while 901 reports a positive base/rate zero and 902 reports zero
base/nonzero rate. Both display one consistent Art. 10 activity; no
registry-active status is implied by its presence. Reported country
amounts under Article 2 and Article 14 are zero, while reported Article
6–13 amount reconciles with the general base and sum of the two reported
jurisdictional net amounts. Country and detail coefficients agree with
the displayed coefficient total; no Article 2 sum-to-one or allocation
rule is applied. The visible general amounts labelled total income,
combined non-taxed-and-exempt and base are all the same positive amount
in this particular capture. This is only a faithfully retained reporting
comparison. **Do not subtract those amounts, split the combined label,
interpret a zero rate as exemption, or apply the historical values to a
current month.** TF/Principal indicator, actual rate classification and
current activity allocation stay unknown.

All missing/extra fields and roles, contradictory owner/period/date/ref
or jurisdiction, altered pin, duplicate JSON keys, unsupported layout,
malformed money, wrong Article, mismatched detail and country activity,
contradictory monthly/summary or nationally reported totals, and
unreviewed mixes of regimes are held. The adapter is deliberately narrow:
nonzero monthly amounts, additional jurisdictions or activity rows and
alternative layout variants need real reviewed evidence, not speculative
generalization. A changed capture accompanied by a separately reviewed
new pin may demonstrate a different internally consistent historical
report; neither a hash nor mathematical consistency authenticates it.

No DDJJ/PDF/receipt is downloaded or fabricated. The real original/acuse,
fresh current-month source coverage, independent AGIP/ARBA evidence,
retention/perception eligibility and prior use, activity treatment,
official domicile/regime, deadline and balances remain separate
prerequisites. Consultas' possible seven-day lag remains a caveat. The
original PDF fixture gate, all existing Art. 2/14 paths and execution
permissions are unchanged.

Focused tests use only explicitly synthetic identifiers and amounts:
```
python -m pytest -q tests/test_fiscal_cm03_art10_visible.py tests/test_fiscal_cm03_art10_rehearsal.py tests/test_fiscal_cm03_art14_replay.py tests/test_cm03_notice.py
```

A private replay of the exact owner-only reviewed capture passed the
contextual comparison, with only a redacted success/HOLD indicator
printed. No copy or fixture derived from the real private values is in
the repository.
