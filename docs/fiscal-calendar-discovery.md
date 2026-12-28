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

ARCA Agenda exact regime/month/CUIT group observation is opt-in using
the verified public response format below. ARCA normative prórroga review
and AGIP exact ordinary local calendar remain manual. The publicly observed ARBA page on 28/12/2026
still identified fiscal year 2026; its December 2026 row explicitly rolls
into January 2027. It gives no authority for subsequent 2027 periods.
COMARB RG 14/2026 annual 2027 annex and CM05 2026 are already published.
COMARB's consolidated index includes prórrogas/dispositions, which are not
automatically applied. No forecast from weekdays, prior months, holidays,
general extensions or missing source rows.

Exit 0 means the requested automated public-source observations returned
comparison results (not legal readiness); exit 2 means a partial or held source observation.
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
ARCA and AGIP revision review explicitly remains manual:
January dates already catalogued do not establish later official dates.
ARCA automatic public observation is available only for explicit requested
due months (see below); AGIP source remains manual. The matrix never applies dates or installs
a schedule; independent official publication and revision review remains
required for every route.

ARCA public monthly observation is now available in this same review, with
**explicit bounded scope**, at most two calendar months of due dates:

    python -m scripts.fiscal_discover_public_calendar --arca-current-next
    python -m scripts.fiscal_discover_public_calendar --arca-due-month 2027-01 --arca-due-month 2027-02

Without either option the existing COMARB/ARBA-only observation is unchanged.
Requested due months must be within the displayed horizon, current month or
later. The matrix maps IVA and Autónomos from the observed prior **fiscal**
period, and Monotributo from the observed same period. Not-requested,
unavailable, malformed or stale observation metadata are distinct from
candidate observation and never generate a date. A failed ARCA month does
not erase another successfully checked month or any catalog date.
Independent ARCA normativa/prórroga and AGIP review remain manual; no
calendar or task mutation, automatic application, credentials, scheduler or
new production configuration. An exit 0 is only successful observation of
requested direct sources, not legal readiness or complete horizon coverage.
