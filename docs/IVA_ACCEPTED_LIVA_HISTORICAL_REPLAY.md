# Accepted LIVA and fresh Mis Comprobantes: historical read-only adapter candidate

This module is intentionally separate from the strict existing F2083 + Mis
Comprobantes CSV-ZIP replay and from live ingestion. Do not rename/repackage
official exports to satisfy a different parser. The function takes original
immutable bytes and separate SHA-256 pins for an already reviewed archival
context: accepted original LIVA ZIP, fresh original Mis Comprobantes purchases
and sales XLSX, source perceptions XLSX, original F2051 PDF, accepted receipt
PDF. The independent reviewed owner, period, original transaction and
observation date are mandatory. It does not authenticate provenance, authorize
a source or filing, nor attest payment. In particular the XML inside the
accepted export has no owner field; the externally reviewed portal context
must bind those exact bytes to that taxpayer. Never publish real inputs,
claims, or results in the repository.

The accepted archive is the exact four-member observed layout; XML period,
sequence, transaction-type marker and fiscal subtotals are checked. The
Latin-1 CSV rate components are expressed in ARS, including foreign-currency
documents: do not multiply them again or use the rounded display IVA summary.
The fresh XLSX rates are in original currency and convert per component at
the recorded FX. Their official UI export has a distinct shape. Missing CAE
is allowed only for the observed ticket-invoice type, and internal unescaped
quotes are allowed only in the irrelevant CSV party-name column with exact
width, never by shifting columns or guessing identifiers. Both inventories
are unique by document date/type/point/number/party CUIT. Unmatched
identities stay separate, and a DNI receptor is a hold rather than a verified
owner. The source-only perception inventory is compared by rounded-exact
aggregate with F2051; it does not establish individual prior application.

The adapter is documentary only. Credit treatment counts characterize the
historically accepted book, not future deductibility. It never claims an
unmatched record, reconstructs a missing source, changes DB, or permits
calculation, submission, import, VEP, mail, or payment. Further integration
must be independently reviewed with a pinned approved private scope and
verified source authorization. No production wiring is supplied here.

## Isolated supervised CLI

From a validated checkout, run:

```sh
PYTHONDONTWRITEBYTECODE=1 python -B -m scripts.fiscal_supervised_intake \
   --private-dir /absolute/private/archived-case \
   --iva-accepted-historical-replay \
   --replay-source-dir /absolute/private/archived-exports < private-manifest.json
```

This mode is distinct and mutually exclusive with other fiscal modes. It
requires the existing approved `alcance.json` in the private case directory,
with original IVA reference and exact period. A separate manifest contains
exactly `format: AMHUB-IVA-ACCEPTED-HISTORICAL-1`, `scope_sha256`, `period`
(YYYY-MM), `observed_on` (YYYY-MM-DD), and `files`. The six roles are
`accepted_book` (ZIP), `fresh_purchases`, `fresh_sales`, `perceptions`
(XLSX), `ddjj`, `acuse` (PDF). Each contains only `name` (basename)
and `sha256` of the previously reviewed exact original.
The approved scope and PDFs are read only from the case directory; other
files from the export directory. Both directories and all files must satisfy
the existing private filesystem controls: owner-only, no symlinks or hard
links, exact immutable bytes. Results contain aggregate values and statuses,
never file paths, hashes, document IDs, owner CUIT, or transaction references.

### Different export shape diagnostics (not acceptance)

After all byte pins and the exact filed pair have passed, an accepted-book,
purchase or sales reader failure may include a fixed `source_format_hint`.
This recognizes only a bounded candidate layout: accepted LIVA ZIP, Mis
Comprobantes UI XLSX, the separately observed F2083 book XLSX, or the old
Mis Comprobantes single-member CSV ZIP. Unknown, ambiguous, wrong-scope and
unsafe layouts remain unrecognized. Unsupported invoice types and absent
document-range fields may be called out without emitting invoice data.
These hints never change HOLD, reveal source records, authorize any other
reader automatically, or substitute one source for another. Retain original
bytes and obtain the correct scoped source, or independently review the other
complete replay mode. The F2083 layout with blank final number must never be
relabelled as a fresh UI XLSX.

Both file and hash mappings are captured once before exact-byte validation.
Later parsing and diagnostics use only that immutable-byte snapshot, even
when a caller mutates its own dictionaries. A diagnostic failure gives only
a generic hint and never masks the original HOLD or exposes exception text.
