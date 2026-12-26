# Public fiscal calendar review

A recurring public-source review must not infer dates from last month’s deadlines,
weekday patterns, holidays or a universal extension. Only independently verified
calendar dates can enter the catalog. The dated baseline has 140 entries, including
23 due January 2027 and the published 48 CM03 rows for periods 2027-01 through
2027-12, from COMARB RG 14/2026. That annual annex is already represented; there
is no need to enter separate client deadlines by hand.

## Source refresh contract

`watch_publication_coverage` enumerates missing official month/digit slots for
ordinary obligations through the next 12 months, and flags special obligations
(annual CM05, recategorization and anticipos) as explicit enrollment only. It
lists the official ARCA Agenda, ARCA Biblioteca, COMARB, ARBA and AGIP sources
and requests revision checks even where all dates are covered. Review monthly
publication and exceptions, including yearly publications when issued. A weekly
public-site monitoring job can use this plan, but this code does not install
or run a network job. Unpublished slots remain unknown. Optional regimes must
not be substituted for the ordinary regime; an unsupported regime is HOLD.

## Reviewed publication format

The offline compiler consumes the existing official catalog plus ordered pairs
of captured JSON manifest bytes and the original public source document bytes.
The manifest format is `AMHUB-FISCAL-CALENDAR-PUBLICATION-1`, with source ID,
publication ID, kind (`annual`, `monthly`, `revision`), official HTTPS URL, norm,
publication/review dates, evidence SHA-256 and exact rows. See synthetic tests
for the complete schema. Capture the precise published source and independently
verify dates, route and coverage before producing a manifest. Hashes and host
allowlist are consistency checks, not authentication of official source text.

New slots append; existing identical dates retain prior provenance. Both earlier
and later official corrections require `revision` and a map of exact previous
per-digit revision hashes calculated with `entry_revision`. An older correction,
ambiguous/conflicting row, reused evidence, wrong route, invalid date, missing
prior version, or changed publication identity holds the entire candidate.
Exact replay from the same baseline or against the exact still-active revision is
idempotent; partial/stale replay is held. Save original evidence and
revision manifests for audit. Missing publication cannot delete a known date.

`preview_pending_calendar_changes` is an offline comparison for cards that
already have exact fiscal route, period, uniquely verified client profile and
state `Pendiente`. Completed and in-progress cards are untouched; duplicates,
manual date policies and ambiguous profiles are held. A prior known date cannot
vanish. Unknown future dates remain blank and explicitly labeled. Default output
is aggregate only; private candidate patches require explicit opt-in and have
no persistence method. No fiscal or database writes, credentials, new access,
new outbound communication, or live activation are included.

Operationally remaining: scheduled source capture/parser by issuer, independently
reviewed publication manifest before applying it, persistent append-only version
history, and a guarded pending-card update with pre-write revision/state checks.
Until then, this is the tested review/compilation and preview contract, not a
live self-updating production calendar.
