"""Cola local IVA: revisa expedientes independientes ya autorizados, sin exportar ni operar."""
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
import sys

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_acquisition_plan import MAX_REQUEST
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME, decode_prefiling_scope
from scripts.fiscal_review_iva_one_card import (
    review_one_card, _Discard, _PrivateParser, CHECKPOINTS,
)

FORMAT = "AMHUB-IVA-LOCAL-REVIEW-QUEUE-1"
MAX_MANIFEST = 256 * 1024
MAX_CASES = 50
PATHS = {"case_dir", "policy_dir", "source_dir", "history_dir", "drive_dir", "archive_dir"}
NAMES = {"capture_name", "capture_selection_name", "recurrence_name", "drive_manifest_name", "archive_index_name"}
REQUIRED = {"case_dir", "policy_dir", "scope_sha256"}


def _sha(raw):
    return sha256(raw).hexdigest()


def _valid_pin(value):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _manifest(raw, today):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_MANIFEST:
        raise ValueError
    obj = read_unique_json(raw)
    if (type(obj) is not dict or set(obj) != {"format", "reviewed_on", "period", "cases"}
            or obj["format"] != FORMAT or obj["reviewed_on"] != today.isoformat()
            or type(obj["period"]) is not str or not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", obj["period"])
            or obj["period"] >= today.strftime("%Y-%m") or type(obj["cases"]) is not list
            or not 1 <= len(obj["cases"]) <= MAX_CASES):
        raise ValueError
    return obj


def _hold(slot, reason, *, detail=None):
    out = dict(slot=slot, status=reason, disposition="HOLD", external_actions=0)
    if detail is not None:
        out["review"] = detail
    return out


def _descriptor(row, period):
    # No discovery or inference of policy, scope, or documents from a customer
    # list. Each row is a separately selected private folder and exact pin.
    if (type(row) is not dict or not REQUIRED <= row.keys() <= REQUIRED | PATHS | NAMES
            or not _valid_pin(row["scope_sha256"])):
        raise ValueError
    args = {}
    for key in PATHS & row.keys():
        value = row[key]
        if type(value) is not str or len(value) > 4096:
            raise ValueError
        path = Path(value)
        if not path.is_absolute() or path.resolve() != path:
            raise ValueError
        args[key] = path
    for key in NAMES & row.keys():
        value = row[key]
        if (type(value) is not str or not value.lower().endswith('.json') or Path(value).name != value
                or '\\' in value or not 1 <= len(value) <= 255 or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
            raise ValueError
        args[key] = value
    if "capture_name" in args and "capture_selection_name" in args:
        raise ValueError
    if (not {"capture_name", "capture_selection_name"} & args.keys()
            and {"recurrence_name", "drive_manifest_name", "archive_index_name"} & args.keys()):
        raise ValueError
    scope_raw = read_private(args["case_dir"], SCOPE_NAME, limit=MAX_REQUEST)
    if _sha(scope_raw) != row["scope_sha256"]:
        raise ValueError
    scope = decode_prefiling_scope(scope_raw)
    if scope.period != period:
        raise ValueError
    # Duplicate taxpayer + tax + jurisdiction + period is not a second case
    # even when a freshly exported card has a different pin.
    return args, (scope.owner, scope.period), row["scope_sha256"]


def review_queue(raw, *, today=None):
    live = today is None
    today = datetime.now(TZ).date() if live else today
    result = dict(mode="IVA_LOCAL_REVIEW_QUEUE_READ_ONLY", disposition="HOLD", external_actions=0,
                  writer_enabled=False, calculation_authorized=False, presentacion_allowed=False,
                  vep_allowed=False, payment_allowed=False, send_allowed=False,
                  scope_state="local_review_not_live_authority", rows=[])
    try:
        manifest = _manifest(raw, today)
    except Exception:
        return dict(result, status="invalid_or_stale_manifest")
    rows = manifest["cases"]
    # Preflight all scopes so every occurrence of a duplicate is held before
    # reading any evidence. A bad/absent scope never grants permission.
    descriptors = []
    pins = Counter(row.get("scope_sha256") for row in rows if type(row) is dict and _valid_pin(row.get("scope_sha256")))
    for row in rows:
        try:
            descriptors.append(_descriptor(row, manifest["period"]))
        except Exception:
            descriptors.append(None)
    identities = Counter(item[1] for item in descriptors if item is not None)
    for slot, item in enumerate(descriptors, 1):
        if item is None:
            result["rows"].append(_hold(slot, "invalid_or_unavailable_exact_scope"))
            continue
        args, identity, pin = item
        if pins[pin] != 1 or identities[identity] != 1:
            result["rows"].append(_hold(slot, "duplicate_scope_or_owner_period"))
            continue
        if live and datetime.now(TZ).date() != today:
            result["rows"].append(_hold(slot, "local_day_changed"))
            continue
        try:
            # The existing reviewer binds the exact scope internally and
            # rechecks all independent evidence. Do not synthesize proofs.
            review = review_one_card(**args, expected_scope_sha256=pin, today=today if not live else None)
            if (type(review) is not dict or review.get("disposition") != "HOLD"
                    or review.get("external_actions") != 0 or review.get("checkpoint") not in CHECKPOINTS
                    or any(value is not False for key, value in review.items()
                           if key.endswith(("_authorized", "_allowed", "_verified")))
                    or review.get("writer_enabled") is not False):
                raise ValueError
            if _sha(read_private(args["case_dir"], SCOPE_NAME, limit=MAX_REQUEST)) != pin or (live and datetime.now(TZ).date() != today):
                result["rows"].append(_hold(slot, "scope_changed_during_review"))
                continue
            # The one-card reviewer emits only fixed vocabulary/counts,
            # never raw data, paths or amounts. Descriptors stay private.
            entry = _hold(slot, "reviewed_documentary_hold", detail=review)
            if review.get("archived_original_pair_matched") is True:
                entry["documentary_status"] = "archived_pair_reviewed_no_repeat"
            elif review.get("technical_candidates_documentary_only") is True and review.get("current_triage_documentary_only") is True:
                entry["documentary_status"] = "technical_candidates_reviewed_independent_controls_pending"
            else:
                entry["documentary_status"] = "pending_documentary_capture_or_review"
            result["rows"].append(entry)
        except Exception:
            result["rows"].append(_hold(slot, "review_failed_closed"))
    result["status"] = "review_queue_completed_hold"
    result["counts"] = dict(Counter(row["status"] for row in result["rows"]))
    result["reviewed_on"] = today.isoformat()
    result["period"] = manifest["period"]
    return result


def main(argv=None):
    parser = _PrivateParser(description=__doc__)
    parser.parse_args(argv)
    previous = logging.root.manager.disable
    sink = _Discard()
    try:
        logging.disable(logging.CRITICAL)
        with redirect_stdout(sink), redirect_stderr(sink):
            output = review_queue(sys.stdin.buffer.read(MAX_MANIFEST + 1))
    finally:
        logging.disable(previous)
    print(json.dumps(output, ensure_ascii=False, sort_keys=True))
    return 2  # A documentary review never authorizes liquidation or operation.


if __name__ == "__main__":
    sys.exit(main())
