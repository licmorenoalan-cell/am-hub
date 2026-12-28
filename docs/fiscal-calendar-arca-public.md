# ARCA public ordinary monthly Agenda observation

Source: [official complete Agenda](https://seti.afip.gob.ar/av/seleccionVencimientos.do),
whose anonymous Buscar form POSTs to [results](https://seti.afip.gob.ar/av/viewVencimientos.do).
This is a public date query, not a fiscal account or submission. No CUIT,
credentials, tax filings, payments, or client identifiers. A fresh anonymous
session is confined to the fixed HTTPS host; redirects are rejected and
cookies/URL session tokens are never returned. No linked pages are fetched.

Run explicitly for a **due-date month**, not a fiscal period:

    python -m scripts.fiscal_watch_arca_public --due-month 2027-02

The exact observed selection is a complete calendar month, all CUIT endings
(Todos), taxes 1/2/14. The parser checks echoed selection, server update
timestamp and exact subject, regime, obligation, normative labels, nested
date table, period and complete digit groups for ordinary IVA RI, Autónomos
and Monotributo. IVA/Autónomos period is the prior month; Monotributo current
month. Date context is a check on the observed response, never computation of
a deadline. Other IVA and social security regimes, deferred payment, phase,
agent, special scheme and semestral recategorization are excluded. Unknown
or ambiguous layout holds the entire observation.

Actual public January and February response retrieved 28/12/2026, source
update stamp 27/12/2026 06:23 ART. Tests use sanitized public excerpts of
the exact nested tables and selection (not the raw original bytes, no session
tokens, no external links). Full original response was independently parsed
during development: January 30 digit slots matched existing catalog;
February 30 were new relative to baseline. These are candidate observations,
not effective changes; independent review of official regulations/extensions
remains necessary. An HTTP response or update label is not legal publication
proof. The output preserves the returned update timestamp and exact raw
response SHA on real queries. No automatic import, publication, changes to
calendar, flags, cards, scheduler or DB. Existing COMARB/ARBA discovery
unchanged; AGIP exact 2027 local ordinary schedule still requires official
publication evidence rather than a prior-year table or the current JS page.

AGIP annual link verified: https://www.agip.gob.ar/calendario/calendario-anual
returns the JavaScript page shell; legacy https://imagenes.agip.gob.ar/vencimientos/ingresos-brutos
does not expose 2027 ordinary local dates. Official CABA 2026 schedule
(557/AGIP/25) is amended, e.g. public resolution 2321/DGR/26
https://boletinoficial.buenosaires.gob.ar/normativaba/norma/887225.
No matching 2027 ordinary local general resolution was verified in the
public search. These limitations do not prove nonpublication; keep manual
calendar/revision review pending actual 2027 evidence.
