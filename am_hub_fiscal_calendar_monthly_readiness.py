"""Per-fiscal-period public-calendar review from existing parsed captures.

No new transport, date inference, scheduling, projection, or mutation.
Captures are internal outputs of the strict annual public extractors, not
a replacement for their original bytes or independent publication review.
"""
from collections import defaultdict
from datetime import date, datetime
import re

from am_hub_fiscal_calendar_publications import (
    _expand, ORDINARY_MONTHLY, ROUTES, DIGITS, _day, _sha,
)
from am_hub_fiscal_calendar_comarb_capture import _official_pdf_url, GROUPS as CM_GROUPS
from am_hub_fiscal_calendar_arba_capture import URL as ARBA_URL, GROUPS as ARBA_GROUPS
from am_hub_tax_calendar import shift_period
from am_hub_fiscal_calendar_arca_capture import (
    IVA, AUTONOMOS, MONO, compare_arca_capture, FORM as ARCA_FORM, RESULT as ARCA_RESULT,
)
ARCA_ROUTES = {IVA, AUTONOMOS, MONO}

COMARB = ("IIBB", "CM03", "COMARB")
ARBA = ("IIBB", "MENSUAL", "BUENOS AIRES")
DIRECT = {COMARB: "comarb", ARBA: "arba"}


def _need(ok):
    if not ok:
        raise ValueError("monthly_readiness_unverified")


def _annual(capture, route, as_of):
    """Check exact current parser observation identity and complete slot shape."""
    _need(type(capture) is dict and _sha(capture.get("evidence_sha256")))
    year = capture["period_year"]
    _need(type(year) is str and re.fullmatch(r"20[0-9]{2}", year)
          and as_of.year-1 <= int(year) <= as_of.year+1)
    url = capture["source_url"]
    if route == COMARB:
        _need(capture["disposition"] == "extracted_annual_schedule_only"
              and int(year) >= as_of.year)
        parsed = _official_pdf_url(url)
        resolution = capture["resolution"]
        _need(type(resolution) is str and re.fullmatch(r"[0-9]{1,3}/20[0-9]{2}", resolution))
        number, decision_year = resolution.split("/")
        _need(parsed.path.endswith("-rg-"+number+"-vencimientos-sifere-"+year)
              and re.search(r"/[0-9]+-"+decision_year+r"/", parsed.path)
              and int(decision_year) in (int(year)-1,int(year)))
        group_count = 48
    else:
        _need(route == ARBA and capture["disposition"] == "extracted_arba_monthly_only" and url == ARBA_URL)
        resolution = None
        group_count = 60
    _need(type(capture["rows"]) is list and len(capture["rows"]) == group_count)
    entries = {}
    group_sets=defaultdict(set)
    expected_groups={tuple(g) for g in (CM_GROUPS if route == COMARB else ARBA_GROUPS)}
    for row in capture["rows"]:
        _need(type(row) is dict and tuple(row.get(k) for k in ("impuesto","obligacion","jurisdiccion")) == route
              and row.get("regimen") == ROUTES[route][0])
        period = row["periodo"]
        _need(type(period) is str and re.fullmatch(year+r"-(0[1-9]|1[0-2])",period))
        due = _day(row["vencimiento"])
        # Validation of observed date context only; never compute a due day.
        _need(due.strftime("%Y-%m") == shift_period(period,1))
        digits = row["terminaciones"]
        _need(type(digits) is list and bool(digits)
              and all(type(d) is int and d in DIGITS for d in digits) and len(digits)==len(set(digits)))
        _need(tuple(digits) in expected_groups and tuple(digits) not in group_sets[period])
        group_sets[period].add(tuple(digits))
        for digit in digits:
            key = (*route,period,digit)
            _need(key not in entries)
            entries[key] = due.isoformat()
    _need(all(groups==expected_groups for groups in group_sets.values()))
    _need(set(entries) == {(*route,f"{year}-{month:02d}",d) for month in range(1,13) for d in DIGITS})
    return entries, dict(source_id=DIRECT[route], period_year=year, source_url=url,
                         evidence_sha256=capture["evidence_sha256"], resolution=resolution, observed_on=as_of.isoformat())


def arca_month_scope(as_of, horizon_months, due_months):
    """At most two explicit due months, both represented by the matrix."""
    _need(type(as_of) is date and type(horizon_months) is int and 1<=horizon_months<=18
          and type(due_months) in (list,tuple) and len(due_months)<=2)
    start=as_of.strftime("%Y-%m"); allowed={shift_period(start,i) for i in range(horizon_months+1)}
    _need(all(type(m) is str and m in allowed for m in due_months) and len(set(due_months))==len(due_months))
    return tuple(sorted(due_months))


def _arca_monthly(capture, due_month, as_of):
    _need(type(capture) is dict and capture.get("due_month")==due_month and capture.get("observed_on")==as_of.isoformat())
    stamp=datetime.fromisoformat(capture["agenda_updated_at_art"])
    _need(stamp.tzinfo is None and stamp.isoformat()==capture["agenda_updated_at_art"] and stamp.date()<=as_of)
    compared=compare_arca_capture([],capture)
    _need(compared["disposition"]=="public_comparison_only" and compared["counts"]==dict(matched=0,new=30,conflict=0))
    entries={}
    for row in capture["rows"]:
        route=tuple(row[k] for k in ("impuesto","obligacion","jurisdiccion"))
        for digit in row["terminaciones"]:
            key=(*route,row["periodo"],digit)
            _need(key not in entries)
            entries[key]=row["vencimiento"]
    _need(len(entries)==30)
    return entries,dict(source_id="arca_agenda",due_month=due_month,source_url=ARCA_RESULT,form_url=ARCA_FORM,
                        evidence_sha256=capture["evidence_sha256"],observed_on=as_of.isoformat(),
                        agenda_updated_at_art=capture["agenda_updated_at_art"])


def monthly_readiness(catalog, *, as_of, horizon_months, comarb_captures=(), arba_capture=None, comarb_observation_complete=False,
                      arca_due_months=(), arca_captures=None):
    """Internal matrix from verified-layout extractor outputs; no external actions.

    One prior fiscal month is included because most ordinary monthly taxes are
    due in the next month. Every digit retains its baseline date independently
    from the current public candidate. Missing observations are never zero or
    dates inferred from the prior year.
    """
    result = dict(mode="PUBLIC_MONTHLY_READINESS_REVIEW_ONLY", disposition="HOLD",
                  writers_enabled=False, scheduler_installed=False, external_actions=0,
                  source_authority_verified=False, revision_effect_verified=False)
    try:
        _need(type(as_of) is date and type(horizon_months) is int and 1<=horizon_months<=18
              and type(comarb_captures) in (tuple,list) and len(comarb_captures)<=2
              and type(comarb_observation_complete) is bool)
        requested=arca_month_scope(as_of,horizon_months,arca_due_months)
        arca_captures={} if arca_captures is None else arca_captures
        _need(type(arca_captures) is dict and set(arca_captures)<=set(requested))
        baseline=_expand(catalog)
        current={}; observations={}; rejected=set()
        arca_versions={}; arca_rejected=set()
        for route, captures in ((COMARB,comarb_captures),(ARBA,[] if arba_capture is None else [arba_capture])):
            candidates=[]
            try:
                for capture in captures:
                    entries, version = _annual(capture,route,as_of)
                    candidates.append((entries,version))
                years=[v["period_year"] for _,v in candidates]
                _need(len(years)==len(set(years)))
                _need(len({v["evidence_sha256"] for _,v in candidates})==len(candidates))
            except Exception:
                rejected.add(route);continue
            for entries,version in candidates:
                current.update(entries)
                observations[(route,version["period_year"])]=version
        for month,capture in arca_captures.items():
            try:
                entries,version=_arca_monthly(capture,month,as_of)
                _need(not current.keys() & entries.keys())
                current.update(entries);arca_versions[month]=version
            except Exception:
                arca_rejected.add(month)
        # Identical bytes cannot stand for distinct authorities/year/month observations.
        versions=list(observations.values())+list(arca_versions.values())
        if len({v["evidence_sha256"] for v in versions})!=len(versions):
            return result
        periods=[shift_period(as_of.strftime("%Y-%m"),n) for n in range(-1,horizon_months+1)]
        rows=[]
        for period in periods:
            routes=[]
            for route in sorted(ORDINARY_MONTHLY):
                version=observations.get((route,period[:4]))
                if route in ARCA_ROUTES:
                    due_month=period if route==MONO else shift_period(period,1)
                    version=arca_versions.get(due_month)
                    if due_month not in requested:
                        source_state="exact_due_month_not_requested"
                    elif due_month in arca_rejected:
                        source_state="public_source_observation_unverified"
                    elif version is None:
                        source_state="public_source_unavailable_or_unverified"
                    else:
                        source_state="current_public_layout_review_only"
                elif route not in DIRECT:
                    source_state="manual_exact_regime_and_revision_review_required"
                elif route in rejected:
                    source_state="public_source_observation_unverified"
                elif version is None:
                    source_state=("exact_fiscal_year_not_observed" if
                                  (route == COMARB and comarb_observation_complete and bool(comarb_captures)) or
                                  (route == ARBA and arba_capture is not None) else "public_source_unavailable_or_unverified")
                else:
                    source_state="current_public_layout_review_only"
                groups=defaultdict(list)
                counts={"baseline_known":0,"baseline_unknown":0,"matched":0,"new":0,"conflict":0,"unobserved":0}
                for d in sorted(DIGITS):
                    key=(*route,period,d);old=baseline.get(key)
                    before=old["vencimiento"] if old else None
                    after=current.get(key)
                    label="unobserved" if after is None else "matched" if before==after else "new" if before is None else "conflict"
                    counts["baseline_known" if before is not None else "baseline_unknown"]+=1
                    counts[label]+=1
                    groups[(before,after,label)].append(d)
                routes.append(dict(route=list(route),regime=ROUTES[route][0],source_state=source_state,
                                   source_observation=version, counts=counts,
                                   digit_groups=[dict(terminations=digits,catalog_date=before,observed_candidate_date=after,comparison=label)
                                                 for (before,after,label),digits in groups.items()],
                                   independent_publication_and_revision_review_required=True))
            rows.append(dict(fiscal_period=period,routes=routes))
        return dict(result,disposition="review_required",as_of=as_of.isoformat(),periods=rows,
                    arca_requested_due_months=list(requested),
                    annual_and_special_obligations="separate_explicit_enrollment_only",
                    missing_dates="unknown_not_zero")
    except Exception:
        return result
