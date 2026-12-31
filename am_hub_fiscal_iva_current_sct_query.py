"""Scoped SCT documentary query manifest. No parsing balance amounts."""
from calendar import monthrange
from datetime import date
from hashlib import sha256

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prior_history import prior_periods
from am_hub_fiscal_iva_recurrence import specimen

BALANCES = "AMHUB-IVA-CURRENT-SCT-QUERY-1"
ROLES = ("balance_query","uses_query")
MAX_REVIEW = 65536


def _need(ok):
    if not ok:raise ValueError("current_sct_query_unverified")


def structured_sct_requested(raw):
    if type(raw) is not bytes or not 0<len(raw)<=MAX_REVIEW:return False
    try:obj=read_unique_json(raw)
    except Exception:return False
    return type(obj) is dict and obj.get("format")==BALANCES


def decode_sct(raw,*,scope,today):
    """Validate exact scope and independently named proof references, not money."""
    _need(type(raw) is bytes and 0<len(raw)<=MAX_REVIEW and type(today) is date)
    b=read_unique_json(raw)
    months=prior_periods(scope["period"])
    _need(type(b) is dict and set(b)=={"format","scope","origin_period_through",*ROLES}
          and b["format"]==BALANCES and b["scope"]==scope and b["origin_period_through"]==months[-1])
    for role in ROLES:
        q=b[role]
        _need(type(q) is dict and set(q)=={"coverage","evidence","tax","establishment","query_from","query_through"}
              and q["coverage"] in ("complete_reviewed","partial","no_rows_observed")
              and q["tax"]=="30" and type(q["establishment"]) is int and q["establishment"]==0)
        first=date.fromisoformat(q["query_from"]);last=date.fromisoformat(q["query_through"])
        _need(first.isoformat()==q["query_from"] and last.isoformat()==q["query_through"] and first<=last<=today)
        if role=="balance_query":
            _need(last.strftime("%Y-%m")==months[-1] and last.day==monthrange(last.year,last.month)[1]
                  and first.day==1 and first.strftime("%Y-%m")<=months[0])
        else:
            _need(last==today and first<=date.fromisoformat(months[-1]+"-01"))
        specimen(q["evidence"])
    _need(len({b[r]["evidence"]["sha256"] for r in ROLES})==len(ROLES))
    return b


def review_sct(raw,*,scope,today,read_proof):
    b=decode_sct(raw,scope=scope,today=today)
    for role in ROLES:read_proof(b[role]["evidence"])
    return {role:b[role]["coverage"] for role in ROLES}


def sct_evidence_pins(source_dir,capture,*,owner,today):
    """Reserve structured query evidence already validated by intake."""
    item=capture["current_balances"]
    if item is None or not item["name"].lower().endswith(".json"):return set()
    raw=read_private(source_dir,item["name"],limit=10_000_000)
    _need(sha256(raw).hexdigest()==item["sha256"])
    if not structured_sct_requested(raw):return set()
    scope=dict(owner=owner,period=capture["period"],observed_on=today.isoformat(),scope_sha256=capture["scope_sha256"])
    b=decode_sct(raw,scope=scope,today=today)
    return {b[r]["evidence"]["sha256"] for r in ROLES}
