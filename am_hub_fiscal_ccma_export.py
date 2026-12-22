"""Offline scope for one supervised CCMA read. Not a portal or mail grant."""
from datetime import datetime, timezone
import hashlib
import json
import re

NAMESPACE = "am-hub-ccma-supervised-read-v1"
PRINCIPAL = "am-hub-fiscal-reviewer"
FORMAT = "AMHUB-CCMA-READ-1"
FIXED = dict(format=FORMAT, service="CCMA", tax="MONOTRIBUTO", jurisdiction="NACIONAL",
             access="balance_only_no_download")
LIMIT = 900


def _cuit(value):
    if not re.fullmatch(r"[1-9][0-9]{10}", value):
        return False
    rest = sum(int(a) * b for a, b in zip(value, (5,4,3,2,7,6,5,4,3,2))) % 11
    return (11 - rest) % 11 == int(value[-1])


def _encode(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def new_request(*, client, profile, cuit, period, reference, now):
    raw = _encode(dict(FIXED, client=client, profile=profile, cuit=cuit, period=period,
                       reference=reference, issued=now, expires=now+LIMIT))
    validate(raw, now=now)
    return raw


def validate(raw, *, now=None):
    if len(raw) > 2048:
        raise ValueError("scope_invalid")
    if now is None:
        now = int(datetime.now(timezone.utc).timestamp())
    try:
        body = json.loads(raw)
        fields = {"client": r"[A-Za-z0-9_-]{1,64}", "profile": r"[A-Za-z0-9_-]{1,64}",
                  "cuit": r"[0-9]{11}", "period": r"20[0-9]{2}-(?:0[1-9]|1[0-2])",
                  "reference": r"[0-9]{1,24}"}
        if (not isinstance(body, dict) or _encode(body) != raw
                or set(body) != {*FIXED, *fields, "issued", "expires"}
                or any(body[k] != v for k,v in FIXED.items())
                or any(not isinstance(body[k],str) or not re.fullmatch(pattern,body[k])
                       for k,pattern in fields.items())
                or not _cuit(body["cuit"])
                or type(body["issued"]) is not int or type(body["expires"]) is not int
                or not body["issued"] <= now < body["expires"] <= body["issued"] + LIMIT):
            raise ValueError
    except (ValueError, TypeError, UnicodeError, KeyError, RecursionError):
        raise ValueError("scope_invalid_or_expired") from None
    return hashlib.sha256(raw).hexdigest()
