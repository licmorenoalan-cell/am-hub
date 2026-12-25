"""Private documentary prior-IVA inventory; never proves future eligibility."""
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import re

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_deduction_replay import applied, source_perception_inventory, MAX_BYTES as SOURCE_MAX
from am_hub_fiscal_iva_historical_replay import read_private, _digest, _require, _sha, _filed_on, _declared, _flags
from am_hub_fiscal_iva_local_check import compare
from am_hub_fiscal_onboarding import validate_cuit

FORMAT = "AMHUB-IVA-PRIOR-HISTORY-1"
ROLES = ("ddjj", "acuse", "applied_ret", "applied_perc", "source_perc")
ZERO = Decimal("0.00")


def prior_periods(target):
    _require(type(target) is str and re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", target))
    year, month = map(int, target.split("-"))
    serial = year * 12 + month - 1
    return [f"{(serial-i)//12:04d}-{(serial-i)%12+1:02d}" for i in range(5, 0, -1)]


def _manifest(raw, expected_pin, today):
    _require(type(raw) is bytes and 0 < len(raw) <= 65536 and _sha(expected_pin) and _digest(raw) == expected_pin)
    m = read_unique_json(raw)
    _require(type(m) is dict and set(m) == {"format", "owner_cuit", "target_period", "observed_on", "periods"} and m["format"] == FORMAT)
    owner = validate_cuit(m["owner_cuit"])
    _require(type(m["owner_cuit"]) is str and m["owner_cuit"] == owner)
    observed = date.fromisoformat(m["observed_on"])
    _require(observed.isoformat() == m["observed_on"] and observed <= today)
    periods = prior_periods(m["target_period"])
    _require(periods[-1] < observed.isoformat()[:7] and m["target_period"] <= observed.isoformat()[:7])
    _require(type(m["periods"]) is dict and set(m["periods"]) == set(periods))
    refs, hashes = set(), {expected_pin}
    for period in periods:
        p = m["periods"][period]
        _require(type(p) is dict and set(p) == {"reference", "filed_on", "files"})
        ref = p["reference"]
        _require(type(ref) is str and re.fullmatch(r"[0-9]{8,16}", ref) and ref not in refs)
        refs.add(ref)
        filed = date.fromisoformat(p["filed_on"])
        _require(filed.isoformat() == p["filed_on"] and period < filed.isoformat()[:7] and filed <= observed)
        _require(type(p["files"]) is dict and set(p["files"]) == set(ROLES))
        names = set()
        for role, spec in p["files"].items():
            _require(type(spec) is dict and set(spec) == {"name", "sha256"} and type(spec["name"]) is str and
                     spec["name"].lower().endswith(".pdf" if role in ("ddjj", "acuse") else ".xlsx" if role == "source_perc" else ".csv") and
                     _sha(spec["sha256"]) and spec["sha256"] not in hashes and spec["name"].casefold() not in names)
            hashes.add(spec["sha256"]); names.add(spec["name"].casefold())
    return m, owner, observed, periods


def _text(raw):
    from pypdf import PdfReader
    _require(raw.startswith(b"%PDF-"))
    pdf = PdfReader(BytesIO(raw))
    _require(not pdf.is_encrypted and 1 <= len(pdf.pages) <= 8)
    return "\n".join(p.extract_text(extraction_mode="layout") or "" for p in pdf.pages)


def _sums(rows):
    gross = sum((k[-1] for k in rows if k[-1] > ZERO), ZERO)
    restitution = -sum((k[-1] for k in rows if k[-1] < ZERO), ZERO)
    return {"rows": len(rows), "gross": gross, "restitution": restitution, "net": gross-restitution}


def _cross_groups(entries):
    groups = defaultdict(list)
    for month, key in entries:
        groups[key].append(month)
    overlapping = [months for months in groups.values() if len(set(months)) > 1]
    return len(overlapping), sum(map(len, overlapping)), max((len(set(months)) for months in overlapping), default=0)


def review_prior_history(folders, manifest_bytes, *, expected_manifest_sha256, today=None):
    """Externally authorized documentary review, *not* an AM Hub Case or claim.

    Expected manifest hash and exact file bytes are operator-supplied pins, not
    authority or evidence that the downloaded CSVs exhaust the filed inventory.
    Output has aggregate counts/sums only. No paths, taxpayer, refs, keys or
    hashes are emitted. No persistence; future deduction eligibility stays HOLD.
    """
    if today is None:
        today = datetime.now(TZ).date()
    def held():
        return dict(mode="PRIOR_HISTORY_DOCUMENTARY_ONLY", disposition="source_or_scope_unverified",
                    future_deductions_ready=False, **_flags())
    try:
        _require(type(today) is date)
        m, owner, observed, periods = _manifest(manifest_bytes, expected_manifest_sha256, today)
        _require(type(folders) is dict and set(folders) == set(periods))
        ret_keys, perc_dated, perc_undated, perc_full = [], [], [], []
        independent = []
        monthly = {}
        prior_reported = None
        carry = {}
        for period in periods:
            p = m["periods"][period]
            locations = folders[period]
            _require(type(locations) is dict and set(locations) == set(ROLES))
            raws = {}
            for role, spec in p["files"].items():
                b = read_private(Path(locations[role]), spec["name"], limit=SOURCE_MAX if role not in ("ddjj", "acuse") else 10_000_000)
                _require(_digest(b) == spec["sha256"])
                raws[role] = b
            result = compare(_text(raws["ddjj"]), _text(raws["acuse"]), expected_cuit=owner, expected_period=period,
                             expected_transaction=p["reference"], expected_sequence="original")
            checks = result["controles"]
            _require(result["presentacion"] == "Acreditada" and checks.get("huella_declarada_coincide") is True and
                     all(v for k, v in checks.items() if k != "saldos_en_acuse") and _filed_on(raws["acuse"]).isoformat() == p["filed_on"])
            d = _declared(raws["ddjj"])
            # Require the full explicit reported deduction rubric; no missing/zero fallback.
            ret = applied(raws["applied_ret"], "ret", period, observed)
            perc = applied(raws["applied_perc"], "perc", period, observed)
            observed_keys, observed_certificates = source_perception_inventory(raws["source_perc"], period, observed)
            # Same signed documentary multiset. Identical projected keys are
            # ambiguous even if multiplicity matches: never assign a certificate
            # to an applied row from an omitted field.
            _require(Counter(observed_keys) == Counter(perc) and
                     max(Counter(k[:-2]+k[-1:] for k in observed_keys).values()) == 1)
            independent.extend((period, k) for k in observed_certificates)
            r, q = _sums(ret), _sums(perc)
            total = r["net"] + q["net"]
            _require(total == d["deducciones"])
            monthly[period] = dict(pair_match=True, declared_net=d["deducciones"], applied_net=total, ret=r, perc=q, independent_perception_signed_multiset_match=True, independent_perception_rows=len(observed_keys))
            if prior_reported is not None:
                carry[period] = dict(technical_matches_previous_reported=prior_reported['tecnico_favor'] == d['tecnico_anterior'],
                                     free_net_matches_previous_reported=prior_reported['libre_favor'] == d['libre_anterior_neto'],
                                     previous_technical_reported=prior_reported['tecnico_favor'],
                                     current_prior_technical_reported=d['tecnico_anterior'],
                                     previous_free_reported=prior_reported['libre_favor'],
                                     current_prior_free_net_reported=d['libre_anterior_neto'])
            prior_reported = d
            # Certificates are numeric-shaped in this archive, but text on the
            # specification; canonical equality is a *potential* collision,
            # not proof that textual zero-padding aliases are the same certificate.
            ret_keys.extend((period, (k[0], k[1], k[2], int(k[5]))) for k in ret)
            # No certificate or tax field exists in the applied perception layout.
            # Document canonical IDs grouped with/without date are only candidates.
            for regime, agent, when, doc, doc_type, amount in perc:
                base = (regime, agent, int(doc))
                perc_dated.append((period, base + (when,)))
                perc_undated.append((period, base))
                perc_full.append((period, base + (when, doc_type, amount)))
        ret_counter = Counter(key for _, key in ret_keys)
        dated_counter = Counter(key for _, key in perc_dated)
        full_counter = Counter(key for _, key in perc_full)
        holds = ["external_documentary_scope_not_production_authority", "applied_csv_owner_not_embedded", "independent_perception_xlsx_owner_not_embedded",
                 "historical_inventory_completeness_not_proven", "current_source_not_proven",
                 "perception_certificate_and_tax_not_in_applied", "prior_use_eligibility_not_proven"]
        ret_cross, ret_occ, ret_max = _cross_groups(ret_keys)
        perc_cross, perc_occ, perc_max = _cross_groups(perc_undated)
        collisions = dict(retention_certificate_groups_repeated=sum(n > 1 for n in ret_counter.values()),
                          retention_certificate_cross_month_groups=ret_cross, retention_certificate_cross_month_occurrences=ret_occ,
                          retention_certificate_cross_month_max_periods=ret_max,
                          perception_document_date_groups_repeated=sum(n > 1 for n in dated_counter.values()),
                          perception_signed_key_groups_repeated=sum(n > 1 for n in full_counter.values()),
                          perception_document_cross_month_groups=perc_cross, perception_document_cross_month_occurrences=perc_occ,
                          perception_document_cross_month_max_periods=perc_max)
        # This inventory uses the independent source's TAX and CERTIFICATE,
        # never substitutes them into a historical applied CSV. All groups
        # are documentary ambiguity, not legal duplicate or eligibility.
        cert_groups, doc_groups = defaultdict(list), defaultdict(list)
        for period, k in independent:
            tax, regime, agent, cert, when, doc, doc_type, amount = k
            cert_groups[(tax, regime, agent, int(cert))].append((period, cert, when, doc, doc_type, amount))
            doc_groups[(tax, regime, agent, int(doc))].append((period, cert, when, doc, doc_type, amount))
        cross_cert = [rows for rows in cert_groups.values() if len({row[0] for row in rows}) > 1]
        cross_doc = [rows for rows in doc_groups.values() if len({row[0] for row in rows}) > 1]
        independent_collisions = dict(
            certificate_cross_period_groups=len(cross_cert),
            certificate_occurrences=sum(map(len, cross_cert)),
            certificate_same_literal_conflicting_payload_groups=sum(len({r[1] for r in rows}) == 1 and len({r[2:] for r in rows}) > 1 for rows in cross_cert),
            certificate_numeric_alias_groups=sum(len({r[1] for r in rows}) > 1 for rows in cross_cert),
            document_cross_period_groups=len(cross_doc),
            document_occurrences=sum(map(len, cross_doc)),
            document_distinct_literal_certificates=sum(len({r[1] for r in rows}) for rows in cross_doc),
            document_distinct_amounts=sum(len({r[-1] for r in rows}) for rows in cross_doc),
            document_groups_with_repeated_canonical_certificates=sum(len({int(r[1]) for r in rows}) < len(rows) for rows in cross_doc),
        )
        holds.append("independent_certificate_observed_not_applied_identity")
        if cross_cert:
            holds.append("potential_independent_perception_certificate_collision")
        if cross_doc:
            holds.append("independent_recurring_document_requires_review")
        holds.append("gross_prior_credit_and_uses_not_independently_verified")
        if any(not (v["technical_matches_previous_reported"] and v["free_net_matches_previous_reported"]) for v in carry.values()):
            holds.append("reported_carry_difference_requires_review")
        if collisions["retention_certificate_groups_repeated"]:
            holds.append("potential_retention_certificate_collision")
        if any(v for k, v in collisions.items() if k.startswith("perception_")):
            holds.append("ambiguous_perception_document_collisions")
        return dict(mode="PRIOR_HISTORY_DOCUMENTARY_ONLY", disposition="historical_five_period_documentary_match",
                    future_deductions_ready=False, **_flags(), periods=monthly, reported_carry=carry, collisions=collisions, independent_perception_collisions=independent_collisions, holds=holds)
    except Exception:
        return held()


def main():
    """Local shell entry: input paths/manifest on stdin, aggregate JSON on stdout."""
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(262145)
        _require(len(raw) <= 262144)
        envelope = read_unique_json(raw)
        _require(type(envelope) is dict and set(envelope) == {"manifest_json", "folders"} and type(envelope["manifest_json"]) is str)
        report = review_prior_history(envelope["folders"], envelope["manifest_json"].encode("utf-8"),
                                      expected_manifest_sha256=args.manifest_sha256)
    except Exception:
        report = dict(mode="PRIOR_HISTORY_DOCUMENTARY_ONLY", disposition="source_or_scope_unverified",
                      future_deductions_ready=False, **_flags())
    print(json.dumps(report, default=str, ensure_ascii=False))
    return 0 if report["disposition"] == "historical_five_period_documentary_match" else 1


if __name__ == "__main__":
    raise SystemExit(main())
