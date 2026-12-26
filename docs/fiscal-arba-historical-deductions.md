# ARBA local DDJJ Web historical deductions — private reconciliation

This reader compares original official download records with the exact
closed-original deduction-detail SpreadsheetML export, plus the independent
modern R606M + accepted acuse pair. It uses only local bytes and external
reviewed scope/pins; no upload, authorisation, calculation, payment or
document creation. None of these documentary results grants future eligibility.

Official reference:
- [ARBA consulta/descarga](https://www.arba.gov.ar/GuiaTramites/TramiteSeleccionado.asp?tramite=604)
- [ARBA import record layout](https://www.arba.gov.ar/archivos/Publicaciones/DISENIODEREGISTROiibbddjjweb.pdf)
- The observed official *download* contains P/R/B TXT records **without** the
  final A/B/M field in the import design (52/50/61 characters). The reader
  accepts only exact three-member monthly ZIPs with owner and period in
  their names, no additional members or unknown variants.
- Observed closed detail is SpreadsheetML XML (.xls) with six exact sheets,
  fixed physical columns/cell types, header-only D/A/SIRTAC sheets. Those
  empty sheets are explicit observations, not proof that external deductions
  in other schemes do not exist. Other layouts require separate evidence.
- P/R signed comparisons include exact dates, agent, document category,
  branch/serial where present and amount. Explicit blank document references
  can match as documentary rows, not as identified legal documents.
- B follows published currency/account positions, checks full 22-digit CBU
  and check digits. If actual XML drops leading zeros, left-padding is only a
  candidate comparison, with separate counts (no claim of literal identity).
  Reversed currency/account codes are diagnostic candidates **only** for
  unmatched rows, not matches or inferred conversion. No exchange conversion.
- Amount and identity mismatch, duplicate rows, different agent/contributor
  dates or amounts, non-Alta statuses, unknown fields and unsupported XML,
  missing source kinds, stale/foreign scope and extra files remain held.
  XML does not embed owner/period/transaction; bind it externally via the
  actual operator-selected closed return and pinned captured bytes.

The private operator calls
`review_historical_packet(source_zip, applied_xml, ddjj, acuse, owner=...,
period=..., expected_reference=..., expected_due=..., observed_on=..., pins=...)`.
All four inputs are the **unchanged** bytes of separately captured official
files, `pins` holds each SHA256 (`source, applied, ddjj, acuse`). Use the
existing secure `read_private` from IVA historical replay for local files,
0700 folders/0600 regular files. Identity, reference, period, due and date
are from the reviewed actual case, not invented. The established strict
ARBA pair parser must validate the full modern layout before per-role
Deducciones rows are read. Legacy layouts and additions/removals or
nonzero aduana are unsupported by this specific replay. Results contain
aggregate documentary counts/sums only; all operation flags remain false.

For modern R606M, the existing two-page annex control is unchanged in
semantics; a separately observed **single-page three-activity** complete
layout is now admitted only with exact header sequence, no annex notice,
three unique full activity rows, identical deduction/scalar rubric and
all existing tax/base/carry/rounding guards. This is not a silent missing
annex fallback or broad support for other page layouts. No future current
liquidation is computed.
