"""Offline operator-evidence checklist. No live SIFERE navigation or issuer API.

SIFERE Mensuales and Pagos are corroboration, not provincial balances.
Individual issuer documents need a human-reviewed exact identity and scope.
"""
from dataclasses import dataclass
from hashlib import sha256
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from am_hub_fiscal_iibb_local_check import _CM03_JURISDICTION_ALIASES
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_supervised_observation import _amount

# COMARB RG 15/2023, official table of jurisdiction codes (901–924).
_NAMES = (
    "caba", "buenos aires", "catamarca", "cordoba", "corrientes", "chaco",
    "chubut", "entre rios", "formosa", "jujuy", "la pampa", "la rioja",
    "mendoza", "misiones", "neuquen", "rio negro", "salta", "san juan",
    "san luis", "santa cruz", "santa fe", "santiago del estero", "tierra del fuego", "tucuman",
)
_CODES = {name: str(901+i) for i, name in enumerate(_NAMES)}
# These are internal issuer labels, never API names or navigation permission.
# Other entries mean the official issuing tax authority of that jurisdiction,
# an operator-reviewed document; no assumption that a portal/read route exists.
ISSUERS = {code: "FISCO_" + code for code in _CODES.values()}
ISSUERS.update({"901": "AGIP", "902": "ARBA", "921": "API_SANTA_FE"})

@dataclass(frozen=True)
class SifereFixturePath:
    menu: tuple
    action: str


def fixture_read_path(path):
    """Fixture-only allowlist of exact UI facts, NOT a deployed browser adapter.

    The live service name is never enough; all other actions/screens stop.
    """
    if (not isinstance(path, SifereFixturePath) or not isinstance(path.menu, tuple)
            or any(not isinstance(part, str) for part in path.menu) or not isinstance(path.action, str) or (
            path.menu, path.action) not in {
                (("DDJJ", "Mensuales"), "view"),
                (("DDJJ", "Mensuales"), "download"),
                (("Pagos",), "view"),
                (("Pagos",), "print"),
            }):
        raise ValueError("Pantalla o acción SIFERE no autorizada por el contrato de lectura.")
    return path


def code_for(label):
    if not isinstance(label, str):
        raise ValueError("Jurisdicción declarada no reconocida.")
    name = _CM03_JURISDICTION_ALIASES.get(label, label)
    if name not in _CODES:
        raise ValueError("Jurisdicción declarada no reconocida.")
    return _CODES[name]


def review_observations(case, pin, labels, day, manifest, filing_hashes, read_pdf, *, filing_matched):
    """Return scoped review states and evidence hashes; never payment or write authorization.

    read_pdf is an offline callback for an exact filename. The manifest is a
    human-reviewed transcript, not an authenticated API or automatically parsed
    proof of the ledger. Missing documents remain UNKNOWN independently.
    """
    if (case.route != ("IIBB", "COMARB") or filing_matched is not True
            or type(day) is not date or day > datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()):
        raise ValueError("Falta CM03 y acuse conciliados.")
    codes = [code_for(v) for v in labels]
    if not codes or len(set(codes)) != len(codes):
        raise ValueError("Inventario declarado ambiguo.")
    codes.sort()
    report = {
        "filing": "document_match", "monthly": "unknown",
        "jurisdictions": {c: {"payments": "unknown", "balance": "unknown"} for c in codes},
        "payment": "not_verified", "draft": "not_authorized",
        "new_ddjj_allowed": False, "new_vep_allowed": False, "write_attempted": False,
    }
    if manifest is None:
        return "recover_independent_provincial_balances", report, None
    if (not isinstance(manifest, dict) or set(manifest) != {"scope_sha256","monthly","payments","balances"}
            or manifest["scope_sha256"] != pin
            or not isinstance(manifest["payments"], list) or not isinstance(manifest["balances"], list)):
        raise ValueError("Observación Convenio fuera del alcance.")
    seen = set(filing_hashes.values())
    fingerprints = {}
    common = {"source","cuit","period","observed_on","sha256"}
    def check(row, fields, source, filename):
        if (not isinstance(row, dict) or set(row) != fields
                or row["source"] != source or validate_cuit(row["cuit"]) != case.cuit
                or row["period"] != case.period):
            raise ValueError("Documento de observación fuera del alcance.")
        if row["observed_on"] != day.isoformat():
            raise ValueError("Fecha de observación fuera del corte revisado.")
        digest = row["sha256"]
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) or digest in seen:
            raise ValueError("Respaldo de observación duplicado o inválido.")
        try:
            raw = read_pdf(filename)
        except FileNotFoundError:
            return False
        if sha256(raw).hexdigest() != digest:
            raise ValueError("Huella de observación incorrecta.")
        seen.add(digest)
        fingerprints[filename.removesuffix(".pdf")] = digest
        return True
    if manifest["monthly"] is not None:
        row = manifest["monthly"]
        if (not isinstance(row, dict) or row.get("transaction") != case.reference
                or row.get("sequence") != case.sequence or not isinstance(row.get("jurisdictions"), list)
                or any(not isinstance(code, str) for code in row["jurisdictions"])
                or sorted(row["jurisdictions"]) != codes):
            raise ValueError("Mensuales no corresponde a la última declaración revisada.")
        if check(row, common | {"transaction","sequence","jurisdictions"},
                 "SIFERE_DDJJ_MENSUALES", "sifere-mensuales.pdf"):
            report["monthly"] = "operator_observed_match"
    for category, source_label, field, status_values in (
        ("payments", "SIFERE_PAGOS", "status", {"no_movements_observed","recorded_movements_observed"}),
        ("balances", None, "balance_kind", {"zero","credit","debt"}),
    ):
        used = set()
        for row in manifest[category]:
            code = row.get("jurisdiction") if isinstance(row, dict) else None
            if not isinstance(code, str) or code not in codes or code in used:
                raise ValueError("Jurisdicción de observación ajena o repetida.")
            used.add(code)
            if not isinstance(row.get(field), str) or row[field] not in status_values:
                raise ValueError("Estado de observación no reconocido.")
            fields = common | {"jurisdiction",field}
            if category == "balances":
                fields.add("amount")
                amount = _amount(row.get("amount"))
                if (amount == 0) != (row[field] == "zero"):
                    raise ValueError("Saldo provincial contradictorio.")
            source = source_label if category == "payments" else ISSUERS[code]
            filename = ("sifere-pagos-" if category == "payments" else "saldo-provincial-") + code + ".pdf"
            if check(row, fields, source, filename):
                report["jurisdictions"][code]["payments" if category == "payments" else "balance"] = (
                    row[field] if category == "payments" else "operator_observed_" + row[field])
    statuses = [v["balance"] for v in report["jurisdictions"].values()]
    if any(v in {"operator_observed_debt","operator_observed_credit"} for v in statuses):
        return "review_provincial_balance_conflict", report, None
    if any(v == "unknown" for v in statuses):
        return ("recover_independent_provincial_balances" if all(v == "unknown" for v in statuses)
                else "review_partial_provincial_balances"), report, None
    if report["monthly"] != "operator_observed_match" or any(
            v["payments"] == "unknown" for v in report["jurisdictions"].values()):
        return "recover_sifere_corroboration", report, None
    # A recorded payment in an all-zero declared case merits review rather
    # than treating it as proof of payment or silently ignoring a conflict.
    if any(v["payments"] == "recorded_movements_observed" for v in report["jurisdictions"].values()):
        return "review_sifere_payment_movements", report, None
    return "documentary_match", report, fingerprints
