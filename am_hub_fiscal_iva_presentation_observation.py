"""Optional structured, operator-reviewed presentation observation.

An exact reviewed record and a distinct pinned query artifact document the
operator's observation; neither authenticates the portal or grants access.
Existing legacy observations remain supported. No review is constructed here.
"""
from hashlib import sha256

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_recurrence import specimen

FORMAT = "AMHUB-IVA-PRESENTATION-OBSERVATION-1"
STATUSES = ("unfiled_observed", "already_filed", "uncertain")
MAX_REVIEW = 65536
MAX_QUERY = 10_000_000


def _need(ok):
    if not ok:
        raise ValueError("presentation_observation_unverified")


def decode_observation(raw, *, owner, period, scope_sha256, today, status=None, required=True):
    """Validate a pre-existing reviewed record, never infer the status.

    An unrecognized legacy document is ignored only for legacy entry points.
    A record marked with this format must pass every exact scope check.
    """
    try:
        obj = read_unique_json(raw)
    except Exception:
        if required:
            raise ValueError("presentation_observation_unverified") from None
        return None
    if not required and (type(obj) is not dict or obj.get("format") != FORMAT):
        return None
    _need(type(raw) is bytes and 0 < len(raw) <= MAX_REVIEW
          and type(obj) is dict and set(obj) == {
              "format", "source", "owner", "period", "scope_sha256", "observed_on", "status", "query_evidence"}
          and obj["format"] == FORMAT and obj["source"] == "Portal IVA / DDJJ presentadas"
          and obj["owner"] == owner and obj["period"] == period
          and obj["scope_sha256"] == scope_sha256 and obj["observed_on"] == today.isoformat()
          and obj["status"] in STATUSES and (status is None or obj["status"] == status))
    specimen(obj["query_evidence"])
    return obj


def strict_evidence_pins(case_dir, capture, *, owner, today):
    """Reserve the nested proof across later technical/archival roles.

    The intake already verifies the proof bytes; re-bind its reviewed digest
    here so a separate role cannot recycle the same evidence.
    """
    ref = capture["unfiled"]["review"]
    if not ref["name"].lower().endswith(".json"):
        return set()
    raw = read_private(case_dir, ref["name"], limit=MAX_QUERY)
    _need(sha256(raw).hexdigest() == ref["sha256"])
    obj = decode_observation(raw, owner=owner, period=capture["period"],
        scope_sha256=capture["scope_sha256"], today=today,
        status=capture["unfiled"]["status"], required=False)
    return set() if obj is None else {obj["query_evidence"]["sha256"]}
