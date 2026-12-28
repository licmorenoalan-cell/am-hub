# Current IVA documentary triage (offline, no determination)

A read-only companion to `review_typed_technical`, using its exact scoped,
closed-period capture and recurrence packet. Does not alter existing preparation
or import code. The bridge must rerun the technical reader and its original
evidence validation; caller-provided results are not accepted.

* Request format `AMHUB-IVA-CURRENT-TRIAGE-1` binds exact SHA256 of the
  technical request, acquisition capture and recurrence packet.
* Each current retention/perception item in that capture must be complete,
  with the original XLSX accepted by the **existing observed layout** parser.
  Its review JSON (`AMHUB-IVA-CURRENT-DEDUCTION-QUERY-1`) binds the selected
  owner, period, observation date and scope hash, role, file digest,
  exact-filter coverage, count and separately pinned query evidence. These
  are operator-reviewed claims: the XLSX omits the owner; the query evidence
  is not automatically authenticated or parsed.
* Five consecutive prior accepted original pairs, signed applied exports
  and independent perception exports must satisfy the existing prior-history
  gate. A current candidate is flagged for canonical certificate/document
  collisions and signed payload similarities (including undated). Canonical
  numeric-shaped aliases only identify possible collisions; do not merge,
  drop or adjudicate. Different certificates on one document are not assumed
  to be duplicates. Historical perception certificate/tax fields are absent
  in the applied CSV; an independent source is not substitution proof. No
  no-hit row is automatically cleared: earlier/outside history, legal use
  window, reversal linkage, and all other source coverage remain unresolved.
* Current balance and uses evidence must be independently pinned in a
  `AMHUB-IVA-CURRENT-SCT-QUERY-1` scope manifest, with IVA 30 and est. 0,
  exact dates, origin through previous period and uses query through the
  observation date. The origin query must at least span all five prior months;
  this **does not prove complete historical origins**. Coverage values are
  complete_reviewed, partial or no_rows_observed. They describe the reported
  query, not monetary availability or zero. The documents are not parsed as
  an unobserved official layout and user-entered balances are rejected.
* A missing or partial R/P source, no-row observation, unsupported layout, or
  missing current SCT query holds the packet. This reader deliberately does
  not infer zero from a blank export; a future genuine verified empty source
  layout requires separate support. ARCA ordinary observed R/P layouts only;
  customs and other regimes, delayed deduction windows or prior-use beyond
  this inventory are not handled.
* Output reports aggregate signed **observed documentary amounts** only, not
  eligible deductions. Reported prior filing technical/free are separate from
  current availability, which remains null. No adjusted/remaining balance,
  deduction eligibility, tax determination, payable, VEP, import, draft,
  payment, writer permission, storage, live query or filing is produced.

This is a new private in-memory API; no production wiring, schema, flag or
credentials. December 2026 is not closed at development time. Tests are
synthetic; historic accepted files are not an unfiled current source.
