"""Consume the exact two existing PDFs downloaded by a supervising operator.

No portal transport, cookies, credentials, requests, scheduler, or writer.
The observation is a manual attestation, not an authentication grant.
"""
from datetime import datetime, timedelta
import os
import re
import stat

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_supervised_intake import inspect


FLAG = "AMHUB_FISCAL_IVA_PORTAL_HANDOFF"
VIEW = "Portal IVA / DDJJ presentadas"


def review(case, directory, *, now):
    if os.getenv(FLAG) != "1":
        raise PermissionError
    if (case.route != ("IVA", "NACIONAL") or now.utcoffset() is None
            or not directory.is_absolute() or directory.resolve() != directory
            or not directory.is_dir() or directory.stat().st_uid != os.getuid()
            or directory.stat().st_mode & 0o077):
        raise ValueError
    fd = os.open(directory / "consulta-iva.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077 or not 0 < info.st_size <= 4096):
            raise ValueError
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError
    row = read_unique_json(raw)
    if not isinstance(row, dict) or set(row) != {
        "view", "status", "cuit", "period", "reference", "sequence", "observed_at",
        "ddjj_sha256", "acuse_sha256",
    }:
        raise ValueError
    if (row["view"], row["status"], validate_cuit(row["cuit"]), row["period"],
            row["reference"], row["sequence"]) != (
            VIEW, "presentada", case.cuit, case.period, case.reference, case.sequence):
        raise ValueError
    observed = datetime.fromisoformat(row["observed_at"])
    if observed.utcoffset() is None or not timedelta(0) <= now - observed <= timedelta(minutes=15):
        raise ValueError
    expected = [row["ddjj_sha256"], row["acuse_sha256"]]
    if any(not isinstance(v, str) or not re.fullmatch(r"[a-f0-9]{64}", v) for v in expected):
        raise ValueError
    result = inspect(case, directory, detail="ddjj.pdf", receipt="acuse.pdf")
    if (result["presentation"] != "document_match" or not result["totals_correlated"]
            or result["document_sha256"] != expected):
        raise ValueError
    return {key: result[key] for key in (
        "presentation", "totals_correlated", "reported_balance", "payment", "vep", "draft"
    )} | {"state": "portal_pair_reviewed", "source": "operator_observed"}
