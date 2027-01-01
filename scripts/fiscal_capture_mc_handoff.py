"""Receive a supervised, owner-scoped native ARCA capture; never log in or file."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME, decode_prefiling_scope
from am_hub_fiscal_mc_capture_review import (
    FORMAT as CAPTURE_FORMAT, MAX_MANIFEST, LIMIT, HOLD, ROLES, review_capture,
)
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_stage_key import stage_card_key
from am_hub_tax_calendar import metadata

FORMAT = "AMHUB-MC-SUPERVISED-HANDOFF-1"
RECEIPT_FORMAT = "AMHUB-MC-LOCAL-STAGE-1"
MAX_WINDOW = timedelta(minutes=15)


def _require(ok):
    if not ok:
        raise ValueError("unverified_handoff")


def _hash(raw):
    return sha256(raw).hexdigest()


def _encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()


def _stage_key(scope_raw):
    # Only called after decode_prefiling_scope validates unique card, profile,
    # regime, period and revision. Never send the key to stdout or a live DB.
    obj = read_unique_json(scope_raw)
    meta = metadata(obj["cards"][0])
    return stage_card_key(obj["profile"], obj["card"], meta["impuesto"],
                          meta["obligacion"], meta["jurisdiccion"], meta["periodo"])


def _timestamp(value):
    _require(type(value) is str and len(value) <= 40)
    dt = datetime.fromisoformat(value)
    _require(dt.utcoffset() is not None)
    return dt


def _write(folder, name, data):
    # No replacement or permission widening, even on retry.
    fd = os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _private_folder(folder):
    import stat
    p = Path(folder)
    _require(p.is_absolute() and p.resolve() == p)
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    finally:
        os.close(fd)
    return p


def _observe(raw, scope_raw, now):
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_MANIFEST and now.utcoffset() is not None)
    m = read_unique_json(raw)
    _require(type(m) is dict and set(m) == {
        "format", "scope_sha256", "period", "operator_role", "approved_windows",
        "session_observation", "sources",
    } and m["format"] == FORMAT and m["operator_role"] == "admin_general"
        and m["scope_sha256"] == _hash(scope_raw))
    scope = decode_prefiling_scope(scope_raw)
    day = now.astimezone(TZ).date()
    _require(m["period"] == scope.period and scope.period < day.strftime("%Y-%m"))
    # A written operator record is not a server-side grant. No portal access
    # results from this input. Require independent read/download windows.
    w = m["approved_windows"]
    _require(type(w) is dict and set(w) == {"read", "download"})
    windows = {}
    for op, item in w.items():
        _require(type(item) is dict and set(item) == {"from", "until"})
        start, end = _timestamp(item["from"]), _timestamp(item["until"])
        _require(start <= end and end - start <= MAX_WINDOW)
        windows[op] = start, end
    if not all(start <= now <= end for start, end in windows.values()):
        return scope, m, "operator_approval_window_inactive"
    s = m["session_observation"]
    _require(type(s) is dict and set(s) == {"state", "observed_at", "authenticated_owner", "represented_owner"})
    observed = _timestamp(s["observed_at"])
    _require(windows["read"][0] <= observed <= now
        and observed <= windows["read"][1] and observed.astimezone(TZ).date() == day)
    if s["state"] in ("expired", "not_available"):
        _require(s["authenticated_owner"] is None and s["represented_owner"] is None
                 and m["sources"] is None)
        return scope, m, "session_paused_operator_reported"
    _require(s["state"] == "authenticated_observed" and
        validate_cuit(s["authenticated_owner"]) == s["authenticated_owner"] and
        s["represented_owner"] == scope.owner)
    if m["sources"] is None:
        return scope, m, "capture_missing"
    _require(type(m["sources"]) is dict and set(m["sources"]) == set(ROLES))
    if any(m["sources"][r] is None for r in ROLES):
        return scope, m, "capture_incomplete"
    for side, item in m["sources"].items():
        _require(type(item) is dict and set(item) == {"name", "query", "queried_at", "downloaded_at"})
        qtime, dtime = _timestamp(item["queried_at"]), _timestamp(item["downloaded_at"])
        _require(observed <= qtime <= dtime <= now
            and windows["read"][0] <= qtime <= windows["read"][1]
            and windows["download"][0] <= dtime <= windows["download"][1]
            and qtime.astimezone(TZ).date() == dtime.astimezone(TZ).date() == day)
        _require(type(item["name"]) is str and item["name"].lower().endswith(".xlsx")
            and type(item["query"]) is dict)
    _require(len({m["sources"][r]["name"].casefold() for r in ROLES}) == 2)
    return scope, m, "capture_ready_for_review"


def receive(case_dir, source_dir, raw, *, now=None, retain=False, expected_original_pins=None):
    """Automate original-byte capture pins and query packet; never infer authority.

    A dedicated operator supplies actual observations from the legitimate
    session. This entrypoint makes no network connections. Retention writes
    only a new private evidence bundle, not database or fiscal state.
    """
    live = now is None
    now = datetime.now(TZ) if live else now
    out = dict(mode="MC_SUPERVISED_LOCAL_HANDOFF", disposition="HOLD", **HOLD,
               retained_private_bundle=False, source_session_operator_attested_only=True,
               approval_operator_attested_only=True)
    try:
        case_dir = _private_folder(case_dir)
        scope_raw = read_private(case_dir, SCOPE_NAME, limit=MAX_MANIFEST)
        scope, m, stage = _observe(raw, scope_raw, now)
        if stage != "capture_ready_for_review":
            return dict(out, stage=stage)
        source_dir = _private_folder(source_dir)
        if expected_original_pins is not None:
            _require(type(expected_original_pins) is dict and set(expected_original_pins) == set(ROLES))
        captures, files = {}, {}
        for side in ROLES:
            item = m["sources"][side]
            name, query = item["name"], item["query"]
            payload = read_private(source_dir, name, limit=LIMIT)
            if expected_original_pins is not None:
                _require(_hash(payload) == expected_original_pins[side])
            qname = f"{side}-query-reviewed.json"
            qraw = _encode(query)
            files[name], files[qname] = payload, qraw
            captures[side] = dict(workbook={"name":name, "sha256":_hash(payload)},
                                  query={"name":qname, "sha256":_hash(qraw)})
        manifest = _encode(dict(format=CAPTURE_FORMAT, owner=scope.owner,
            period=scope.period, observed_on=now.astimezone(TZ).date().isoformat(),
            captures=captures))
        with TemporaryDirectory(prefix="mc-capture-") as work:
            folder = Path(work).resolve()
            for name, data in files.items():
                _write(folder, name, data)
            review = review_capture(folder, manifest, today=now.astimezone(TZ).date())
        if (review["disposition"] != "observed_query_inventory_matched"
                or review.get("coverage") != "full_month_query_snapshot"
                or review.get("external_actions") != 0):
            return dict(out, stage="native_capture_unverified")
        # Recheck the scope and original bytes before materializing anything.
        _require(read_private(case_dir, SCOPE_NAME, limit=MAX_MANIFEST) == scope_raw)
        for side in ROLES:
            name = m["sources"][side]["name"]
            _require(read_private(source_dir,name,limit=LIMIT) == files[name])
        if live and _observe(raw,scope_raw,datetime.now(TZ))[2] != "capture_ready_for_review":
            return dict(out, stage="operator_approval_window_inactive")
        if retain:
            # A private receipt is an audit checkpoint, not a publishable
            # authorized_reader event. Keep exact originals and observations.
            name = "mc-capture-" + _hash(raw + manifest)[:32]
            receipt = _encode(dict(format=RECEIPT_FORMAT, scope_sha256=_hash(scope_raw),
                stage="native_full_month_capture_reviewed", stage_key=_stage_key(scope_raw), capture_sha256=_hash(manifest),
                handoff_sha256=_hash(raw), disposition="HOLD", external_actions=0))
            files.update({"capture-reviewed.json":manifest, "operator-handoff.json":raw,
                          "stage-receipt.json":receipt})
            dest = case_dir / name
            try:
                dest.mkdir(mode=0o700)
            except FileExistsError:
                # Existing complete identical bundle is the only replay allowed.
                _private_folder(dest)
                _require(set(p.name for p in dest.iterdir()) == set(files))
                for basename,data in files.items():
                    _require(read_private(dest,basename,limit=max(LIMIT,MAX_MANIFEST)) == data)
            else:
                # Receipt last: any partial bundle cannot claim a completed stage.
                for basename,data in files.items():
                    _write(dest,basename,data)
            out["retained_private_bundle"] = True
        return dict(out, stage="native_full_month_capture_reviewed",
            coverage=review["coverage"], queried_through=review["queried_through"],
            inventories=review["inventories"], refresh_required_before_fiscal_use=True)
    except Exception:
        return dict(out, stage="invalid_or_unavailable_handoff")


class _Discard:
    def write(self, text):
        return len(text)
    def flush(self):
        pass


class _PrivateParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '{"stage":"invalid_arguments","disposition":"HOLD","external_actions":0}\n')


def main(argv=None):
    parser = _PrivateParser(description=__doc__)
    parser.add_argument("--private-case-dir", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--retain-private-bundle", action="store_true")
    args = parser.parse_args(argv)
    old = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with redirect_stdout(_Discard()), redirect_stderr(_Discard()):
            result = receive(args.private_case_dir, args.source_dir,
                             sys.stdin.buffer.read(MAX_MANIFEST+1), retain=args.retain_private_bundle)
    finally:
        logging.disable(old)
    print(json.dumps(result,ensure_ascii=False))
    # Local documentary success is still fiscal HOLD.
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
