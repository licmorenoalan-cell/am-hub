"""Public catalog snapshot before 2027-01-01 date expansion.

The historical rows remain the exact prefix of the append-only catalog. Pin
those 140 rows rather than treating newly published dates as still unavailable.
"""
from hashlib import sha256
import json
from am_hub_tax_calendar import load_calendar

LEGACY_COUNT = 140
LEGACY_SHA = "da7fd296e93a07795d06de1b54003aa1cd053e8de19ee0cdc14f21f2fb8f451d"


def legacy_calendar():
    prior = load_calendar()[:LEGACY_COUNT]
    assert len(prior) == LEGACY_COUNT
    assert sha256(json.dumps(prior, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest() == LEGACY_SHA
    return prior
