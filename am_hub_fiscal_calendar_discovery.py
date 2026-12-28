"""Bounded recurring public calendar discovery; read-only comparisons, never apply."""
from datetime import date
from hashlib import sha256
from html.parser import HTMLParser
import re
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener

from am_hub_fiscal_calendar_arba_capture import fetch_arba, capture_arba, compare_arba_capture
from am_hub_fiscal_calendar_comarb_capture import (
    _NoRedirect, fetch_annual_comarb, capture_annual_comarb, compare_public_capture,
)
from am_hub_fiscal_calendar_publications import watch_publication_coverage
from am_hub_fiscal_calendar_monthly_readiness import monthly_readiness, arca_month_scope
from am_hub_fiscal_calendar_arca_capture import fetch_arca_month, capture_arca, compare_arca_capture

COMARB_INDEX = "https://www.ca.gob.ar/ordenamiento-juridico/resoluciones-generales-orden/vencimiento"
MAX_HTML = 2_000_000
ANNUAL_PATH = re.compile(r"/resoluciones-comarb/download/(\d+)-(20\d{2})/(\d+)-rg-(\d+)-vencimientos-sifere-(20\d{2})")
TITLE = re.compile(r"Resoluci[oó]n General N[.°º\s]*(\d+)/(20\d{2})", re.I)
REVISION = re.compile(r"(prorroga|prórroga|modificaci[oó]n|ratifica|disposicion|disposición)", re.I)


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.active = None
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            if self.active is not None:
                raise ValueError("nested_anchor")
            hrefs = [v for k, v in attrs if k == "href"]
            self.active = (hrefs[0] if len(hrefs) == 1 else "", [])

    def handle_data(self, data):
        if self.active is not None:
            self.active[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.active is not None:
            href, chunks = self.active
            self.links.append((href, " ".join(" ".join(chunks).split())))
            self.active = None


def _official_link(href):
    if type(href) is not str or not href or len(href) > 1500 or any(ord(c) < 33 for c in href):
        return None
    u = urlsplit(urljoin(COMARB_INDEX, href))
    if (u.scheme != "https" or u.netloc != "www.ca.gob.ar" or u.fragment
            or not u.path.startswith("/resoluciones")):
        return None
    return u


def fetch_index():
    request = Request(COMARB_INDEX, headers={"Accept":"text/html", "User-Agent":"AMHub-Public-Fiscal-Calendar-Review/1"}, method="GET")
    with build_opener(_NoRedirect()).open(request, timeout=25) as response:
        if response.status != 200 or response.geturl() != COMARB_INDEX:
            raise ValueError("index_identity")
        size = response.headers.get("Content-Length")
        if size is not None and not 0 < int(size) <= MAX_HTML:
            raise ValueError("index_size")
        raw = response.read(MAX_HTML + 1)
        if not 0 < len(raw) <= MAX_HTML or (size is not None and len(raw) != int(size)):
            raise ValueError("index_size")
        return raw


def discover_comarb(raw, *, as_of):
    """Only actual index links; unresolved revisions never become effective dates."""
    base = dict(disposition="HOLD", requires_independent_review=True)
    try:
        if type(raw) is not bytes or not 0 < len(raw) <= MAX_HTML or type(as_of) is not date:
            raise ValueError()
        p = _Links()
        p.feed(raw.decode("utf-8"))
        p.close()
        if p.active is not None:
            raise ValueError()
        annual = {}
        revisions = set()
        for href, label in p.links:
            u = _official_link(href)
            if u is None:
                continue
            m = ANNUAL_PATH.fullmatch(u.path)
            if m and not u.query:
                _, decision_year, _, number, year = m.groups()
                if not as_of.year <= int(year) <= as_of.year + 1:
                    continue
                title = TITLE.fullmatch(label)
                if not title or title.groups() != (number, decision_year) or int(decision_year) not in (int(year)-1, int(year)):
                    raise ValueError()
                url = u.geturl().replace("/download/", "/send/", 1)
                annual.setdefault(year, set()).add(url)
            elif REVISION.search(label + " " + u.path + " " + u.query):
                # Only candidate review links. Year in a URL/label is not a period
                # and a title mentioning an extension is not a revised deadline.
                if re.search(rf"(?<!\d)(?:{as_of.year-1}|{as_of.year}|{as_of.year+1})(?!\d)", label+" "+u.geturl()):
                    revisions.add(u.geturl())
        if not annual or any(len(v) != 1 for v in annual.values()) or len(revisions)>200:
            raise ValueError()
        return dict(base, disposition="candidate_links_only",
                    index_sha256=sha256(raw).hexdigest(),
                    annual_candidates=[dict(period_year=y, url=next(iter(v))) for y,v in sorted(annual.items())],
                    revision_candidates=sorted(revisions),
                    revision_effect_unverified=True, coverage_exhaustive=False)
    except Exception:
        return dict(base, reason="comarb_index_or_identity_unverified")


def review_public_sources(catalog, *, as_of, horizon_months=12, arca_due_months=()):
    """Fixed public observations, max two explicit anonymous ARCA queries."""
    try:
        requested=arca_month_scope(as_of,horizon_months,arca_due_months)
    except Exception:
        return dict(mode="PUBLIC_DISCOVERY_REVIEW_ONLY", disposition="HOLD", reason="arca_due_month_scope_unverified",
                    writers_enabled=False,scheduler_installed=False,requires_independent_review=True)
    plan = watch_publication_coverage(catalog, as_of=as_of, horizon_months=horizon_months)
    out = dict(mode="PUBLIC_DISCOVERY_REVIEW_ONLY", writers_enabled=False,
               scheduler_installed=False, plan=plan, requires_independent_review=True)
    if plan.get("mode") == "HOLD":
        return dict(out, disposition="HOLD", reason="coverage_unverified")
    try:
        discovery = discover_comarb(fetch_index(), as_of=as_of)
    except Exception:
        discovery = dict(disposition="HOLD", reason="comarb_index_fetch_unverified")
    comparisons = []
    captures = []
    for candidate in discovery.get("annual_candidates", []):
        try:
            capture = capture_annual_comarb(fetch_annual_comarb(candidate["url"]),
                                            source_url=candidate["url"], as_of=as_of)
            comp = compare_public_capture(catalog, capture)
            captures.append(capture)
        except Exception:
            comp = dict(disposition="HOLD", reason="annual_fetch_unverified")
        comparisons.append(dict(period_year=candidate["period_year"], comparison=comp))
    arba_capture = None
    try:
        arba_capture = capture_arba(fetch_arba(), as_of=as_of)
        arba = compare_arba_capture(catalog, arba_capture)
    except Exception:
        arba = dict(disposition="HOLD", reason="arba_fetch_unverified")
    arca_captures={};arca_comparisons=[]
    for month in requested:
        try:
            captured=capture_arca(fetch_arca_month(month),due_month=month,as_of=as_of)
            arca_captures[month]=captured
            comparison=compare_arca_capture(catalog,captured)
        except Exception:
            comparison=dict(disposition="HOLD",reason="arca_public_query_unavailable_or_unverified")
        arca_comparisons.append(dict(due_month=month,comparison=comparison))
    # Do not infer that absent/failed sources have zero changes or zero obligations.
    complete = (discovery.get("disposition") == "candidate_links_only" and bool(comparisons)
                and all(c["comparison"].get("disposition") == "public_comparison_only" for c in comparisons)
                and arba.get("disposition") == "public_comparison_only"
                and all(c["comparison"].get("disposition")=="public_comparison_only" for c in arca_comparisons))
    readiness=monthly_readiness(catalog, as_of=as_of, horizon_months=horizon_months,
                                comarb_captures=captures, arba_capture=arba_capture,
                                arca_due_months=requested,arca_captures=arca_captures,
                                comarb_observation_complete=(discovery.get("disposition") == "candidate_links_only"
                                    and bool(comparisons) and all(c["comparison"].get("disposition") == "public_comparison_only"
                                                                 for c in comparisons)))
    complete=complete and readiness.get("disposition")=="review_required"
    return dict(out, disposition="review_required", source_observation_complete=complete, comarb_discovery=discovery,
                comarb_annual_comparisons=comparisons, arba_monthly_comparison=arba,
                arca_agenda="explicit_public_month_queries_review_only" if requested else "exact_due_month_not_requested",
                arca_monthly_comparisons=arca_comparisons,
                arca_normativa="manual_revision_review_required",
                agip="manual_exact_regime_revision_review_required",
                annual_and_special_obligations="explicit_enrollment_and_separate_review_only",
                published_revision_effect="unknown_until_independently_reviewed",
                monthly_readiness=readiness,
                missing_dates="unknown_not_zero")
