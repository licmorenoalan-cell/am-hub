# Public source discovery and refresh review (no writes)

Run one public review from an exact reviewed checkout:

    python -m scripts.fiscal_discover_public_calendar --horizon-months 12

Uses the existing official dated catalog and coverage plan. Gets the COMARB
official consolidated due-date index, extracts unique annual SIFERE download
links with matching resolution number/year and target year, validates the
linked official PDF via the existing strict parser, and compares it with the
catalog. The official index uses /download/ links; the same document identity
is fetched via the existing exact /send/ route. No redirect is followed.
Separately downloads ARBA ordinary local IIBB annual-page monthly table and
compares the 60 group rows. Annual CM05 is separated in the COMARB source
capture, and never automatically enrolled or written. ARBA annual DDJJ is
not taken as an ordinary monthly filing date.

Candidate prórroga/modification/ratification links from the COMARB index are
listed for independent legal review only, not fetched or turned into dates.
The index may be incomplete or changed; a date in a URL is not a fiscal
period or effective date. Conflicts, invalid shape and unavailable sources
need explicit review. Do not assume no revisions merely because the candidate
list is empty. The compiler in fiscal-calendar-publications.md remains the
only proposed offline publication version/previous-pin review pathway.

ARCA Agenda exact regime/month/CUIT group selection, ARCA normative
prórroga review and AGIP exact ordinary local calendar are manual until verified
machine-readable layouts exist. The publicly observed ARBA page on 28/12/2026
still identified fiscal year 2026; its December 2026 row explicitly rolls
into January 2027. It gives no authority for subsequent 2027 periods.
COMARB RG 14/2026 annual 2027 annex and CM05 2026 are already published.
COMARB's consolidated index includes prórrogas/dispositions, which are not
automatically applied. No forecast from weekdays, prior months, holidays,
general extensions or missing source rows.

Exit 0 means both automated public-source observations returned comparison
results (not legal readiness); exit 2 means a partial or held source observation.
Manual regimes and candidate revisions remain unverified in either case.

This one-shot CLI does not write any file, client card/calendar, database or
production flag, does not install a scheduler, and has no auth/credentials.
A repeated run is a new public observation; differing bytes are not legal proof.

The same one-shot discovery now returns `monthly_readiness`: a matrix from
the prior fiscal month through the requested horizon, grouped by ordinary
route and exact CUIT ending. The previous month is intentional (many
December obligations are due in January, but January Monotributo is not
December). Each digit retains its catalog date separately from the actual
parsed public observation and is matched/new/conflict/unobserved. A retained
catalog date is **not** proof of fresh publication or absence of a prórroga.
CM03 and ordinary ARBA use only the exact observed fiscal year and original
validated annual layout, URL, resolution (where present), and evidence hash.
A 2026 calendar cannot fill a 2027 fiscal period. CM05/special obligations
remain separate. An unavailable or invalid source remains unverified; no
missing date is zero and no missing observation deletes an existing date.
ARCA and AGIP explicitly remain manual exact-regime and revision review:
the January dates already catalogued do not establish later official dates
or a machine-readable format. The matrix never applies dates or installs
a schedule; independent official publication and revision review remains
required for every route.
