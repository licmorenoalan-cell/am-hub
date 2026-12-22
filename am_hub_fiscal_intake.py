"""Offline fiscal preparation from synthetic transcriptions of exports.

Not an upload format. Never converts an export into a tax submission.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re

from am_hub_fiscal_pilot import Candidate, Proof
from am_hub_fiscal_source_contract import OfflineAcquisition
from am_hub_fiscal_worker import ROUTES, SuspendedInput, tick
from am_hub_notice_extract import parse_ddjj
from am_hub_payment_notice import amount, normalized_notice_period

FORMATS = {"F2051": ("IVA", "NACIONAL", "IVA SIMPLE"),
           "CM03": ("IIBB", "COMARB", "CONVENIO MULTILATERAL"),
           "CCMA-AUTONOMOS": ("AUTONOMOS", "NACIONAL", "AUTONOMOS"),
           "CCMA-MONOTRIBUTO": ("MONOTRIBUTO", "NACIONAL", "MONOTRIBUTO")}

SETI_REQUIREMENTS = {
    "convenio": "Convenio de intercambio vigente del organismo solicitante",
    "wsauth": "Servicio habilitado y autenticación WSAUTH en ambiente autorizado",
    "representacion": "CUIT del organismo representado y relación admitida por el token; titular verificado aparte",
    "osiris": "Especificación Osiris aprobada por tipo de pago y formulario",
}


def seti_gate(receipts=None):
    # Only simulated references, never credentials. Even a complete fixture
    # cannot open the production connector.
    receipts = receipts or {}
    documented = [name for name in SETI_REQUIREMENTS if
                  isinstance(receipts.get(name), str) and re.fullmatch(r"DEMO-[A-Z0-9-]+", receipts[name])]
    return {"estado": "Bloqueado · conector no habilitado",
            "documentados_en_fixture": documented,
            "requisitos": dict(SETI_REQUIREMENTS)}


@dataclass(frozen=True)
class Expected:
    candidate: Candidate
    cuit: str
    format: str
    portal_lookup: bool = False


def normalize_cuit(raw):
    value = re.sub("-", "", str(raw).strip())
    # Reserved, deliberately non-operable identity series for this fixture.
    if not re.fullmatch(r"00[0-9]{9}", value):
        raise SuspendedInput("Identidad no admitida en el importador de prueba.")
    return value


def read_unique_json(raw):
    def reject_duplicates(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError("duplicate JSON key")
            result[k] = v
        return result
    return json.loads(raw, object_pairs_hook=reject_duplicates)


def inspection(expected, doc, day, root_hash):
    c = expected.candidate
    key = c.key
    kind = expected.format
    tax, jurisdiction, regime = FORMATS[kind]
    if (doc.get("schema") != "AM-HUB-FISCAL-FIXTURE-1" or doc.get("formato") != kind or
        (key.tax, key.jurisdiction) != (tax, jurisdiction) or doc.get("regimen") != regime or
        normalize_cuit(doc.get("cuit", "")) != normalize_cuit(expected.cuit) or
        doc.get("periodo") != key.period):
        raise SuspendedInput("CUIT, período, régimen o formato no coinciden con el inventario.")
    observed = date.fromisoformat(doc["observado"])
    if observed > day:
        raise SuspendedInput("El insumo tiene fecha posterior al corte.")
    text = doc["texto"]
    if not isinstance(text, str):
        raise SuspendedInput("La transcripción del documento no es legible.")
    if kind in ("F2051", "CM03"):
        tags = {"F2051": (r"\bF\.2051\b", r"\bIVA SIMPLE\b"),
                "CM03": (r"\bCM03\b", r"\bCONVENIO MULTILATERAL\b")}
        if not all(re.search(tag, text, re.I) for tag in tags[kind]):
            raise SuspendedInput("Layout fiscal no verificado; no se produce archivo de carga.")
        parsed = parse_ddjj(text)
        if (normalize_cuit(parsed["cuit"]) != normalize_cuit(expected.cuit) or
            normalized_notice_period(parsed["periodo"]) != normalized_notice_period(key.period)):
            raise SuspendedInput("Identidad o período contradictorios dentro del documento.")
        if not parsed["resultado"] or not parsed["monto"]:
            raise SuspendedInput("No se pudo verificar el resultado y los totales del documento.")
        parsed_value = amount(parsed["monto"], allow_zero=True)
        if kind == "F2051" and parsed["resultado"] == "A pagar":
            raise SuspendedInput("F.2051: saldo técnico ARCA no verifica saldo final a pagar.")
        if parsed["resultado"] == "A pagar" and any("otras jurisdicciones" in w for w in parsed["advertencias"]):
            raise SuspendedInput("CM03 mixto sin conciliación por jurisdicción; no se compensa.")
        balance = parsed_value if parsed["resultado"] == "A pagar" else Decimal(0)
        credit = parsed_value if parsed["resultado"] == "Saldo a favor" else Decimal(0)
        if (balance, credit) != (c.balance, c.credit):
            raise SuspendedInput("Los totales no concilian con el inventario revisado.")
        ref = doc.get("acuse", "")
        if ref and not re.fullmatch(r"DEMO-ACUSE-[A-Z0-9-]+", ref):
            raise SuspendedInput("Acuse no admitido en el expediente de prueba.")
        if ref and re.search(r"vista previa|borrador", text, re.I):
            raise SuspendedInput("Una vista previa no acredita presentación.")
        # Fixture envelope reserves an explicit, separate accepted-ack assertion.
        if ref and doc.get("estado_acuse") != "aceptado_fixture":
            raise SuspendedInput("Acuse sin aceptación verificable en la prueba.")
        proof = (Proof(key, "filed", f"fixture:{ref}:{root_hash}", balance, observed, credit=credit),) if ref else ()
        return proof, {"presentacion": "Acuse aceptado simulado" if ref else "No acreditada",
                       "saldo": str(balance), "saldo_a_favor": str(credit)}
    # CCMA has no verified interchange layout here. Only a normalized test
    # envelope with explicit component lines is accepted, not an arbitrary PDF.
    if text != "EXTRACTO NORMALIZADO FICTICIO CCMA":
        raise SuspendedInput("Layout CCMA no verificado: exportación real requiere revisión.")
    components = doc["componentes"]
    required = {"aporte"} if tax == "AUTONOMOS" else {"impositivo", "previsional", "obra_social"}
    if not isinstance(components, dict) or set(components) != required:
        raise SuspendedInput("No coinciden los componentes de la obligación CCMA.")
    if any(not isinstance(v, str) for v in (*components.values(), doc["total"])):
        raise SuspendedInput("Los importes CCMA no tienen el formato de prueba esperado.")
    total = sum((amount(v, allow_zero=True) for v in components.values()), Decimal(0))
    if total != amount(doc["total"], allow_zero=True) or total != c.balance:
        raise SuspendedInput("Los componentes CCMA no concilian con saldo del período.")
    return (), {"presentacion": "No aplica", "saldo": str(total), "saldo_a_favor": "0.00"}


class FolderIntake:
    def __init__(self, folder, expected, *, browser=None):
        self.folder = Path(folder)
        expected = tuple(expected)
        self.expected = {item.candidate.key: item for item in expected}
        self.docs, self.manifest, self.payments = {}, {}, {}
        self.browser = browser
        if len(self.expected) != len(expected):
            raise ValueError("Inventario de prueba duplicado.")
        self.exceptions = []
        for path in sorted(self.folder.iterdir()):
            if path.is_symlink() or not path.is_file() or path.suffix != ".json":
                self.exceptions.append("Archivo/layout no admitido; no se abrió.")
                continue
            try:
                with path.open("rb") as source:
                    raw = source.read(128001)
                if len(raw) > 128000:
                    raise ValueError()
                record = read_unique_json(raw)
                if not isinstance(record, dict) or record.get("schema") not in (
                        "AM-HUB-FISCAL-FIXTURE-1","AM-HUB-PAYMENT-FIXTURE-1"):
                    raise ValueError()
                digest = sha256(raw).hexdigest()
                matches = [item for item in expected if
                           (normalize_cuit(item.cuit), item.candidate.key.period, item.format)
                           == (normalize_cuit(record.get("cuit", "")), record.get("periodo"), record.get("formato"))]
                if len(matches) != 1:
                    raise ValueError()
                key = matches[0].candidate.key
                target = self.payments if record["schema"] == "AM-HUB-PAYMENT-FIXTURE-1" else self.docs
                canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
                target.setdefault(key, {})[sha256(canonical.encode()).hexdigest() if target is self.payments
                                            else digest] = record
            except (SuspendedInput, ValueError, TypeError, OSError):
                self.exceptions.append("Exportación sin correspondencia única o formato de prueba válido.")

    def inventory(self):
        return tuple(item.candidate for item in self.expected.values())

    def prepared_summary(self, key):
        return self.manifest.get(key)

    def prepare(self, candidate, day):
        key = candidate.key
        expected = self.expected[key]
        versions = self.docs.get(key, {})
        if len(versions) != 1:
            raise SuspendedInput("Falta exportación válida o hay versiones de archivo en conflicto.")
        digest, record = next(iter(versions.items()))
        try:
            evidence, summary = inspection(expected, record, day, digest)
            independent = self.payments.get(key, {})
            if len(independent)>1:
                raise SuspendedInput("Constancias de pago contradictorias; verificar imputación.")
            if independent:
                pay_hash, payment=next(iter(independent.items()))
                evidence += (payment_proof(candidate,payment,day,pay_hash),)
        except (KeyError, ValueError, TypeError, ArithmeticError):
            raise SuspendedInput("Layout o totales sin verificar; no hay expediente emitible.") from None
        self.manifest[key] = dict(summary, fuente="Archivo de prueba", hash_archivo=digest,
                                  estado="Preparado", archivo_de_carga=None,
                                  acuse=next((p.ref for p in evidence if p.kind == "filed"), None))
        if expected.portal_lookup:
            portal = self.browser.get(key) if isinstance(self.browser, dict) else self.browser
            if portal is None:
                raise SuspendedInput("Falta navegador ficticio habilitado para consulta.")
            browser, grants = portal
            result = OfflineAcquisition((candidate,), browser, grants).prepare(candidate, day)
            evidence += tuple(result.evidence)
            self.manifest[key]["consulta_portal"] = "Evidencia ficticia conciliada"
        return replace(candidate, evidence=evidence)


def prepare_folder(folder, expected, db, *, clock, browser=None):
    adapter = FolderIntake(folder, expected, browser=browser)
    report = tick(db, adapter, clock=clock, routes=ROUTES)
    report["expedientes"] = [
        {"id": row["id"], "preparacion": row.get("preparacion"),
         "vep": row.get("referencia_vep") or None,
         "pago": {"Pago acreditado":"Acreditado en fixture",
                  "Débito en curso":"Débito en curso; no acreditado"}.get(row["estado"],"No acreditado")}
        for row in report["obligaciones"] if row["estado"] != "Suspendido"
    ]
    report["entrada_excepciones"] = adapter.exceptions
    report["seti"] = seti_gate()
    return report


def payment_proof(candidate, doc, day, digest):
    """Normalized synthetic statement only; neither VEP nor acuse is a payment."""
    expected={"schema","cuit","periodo","formato","fecha_corte","referencia",
              "tipo_fuente","estado","cargo","importe_imputado","saldo"}
    if (set(doc)!=expected or not all(isinstance(v,str) for v in doc.values())
            or doc["tipo_fuente"]!="cuenta_corriente_fixture"
            or not re.fullmatch(r"DEMO-PAGO-[A-Z0-9-]+",doc["referencia"])):
        raise SuspendedInput("No se verificó una constancia independiente de imputación.")
    checked=date.fromisoformat(doc["fecha_corte"])
    if checked!=day:
        raise SuspendedInput("La imputación no corresponde al corte de prueba.")
    charge=amount(doc["cargo"])
    paid=amount(doc["importe_imputado"],allow_zero=True)
    net=amount(doc["saldo"],allow_zero=True)
    if candidate.assessed!=charge or candidate.balance!=net or candidate.credit!=0:
        raise SuspendedInput("Cargo o saldo de pago no concilian con el expediente.")
    if doc["estado"]=="imputado" and paid==charge and net==0:
        return Proof(candidate.key,"payment","fixture:"+doc["referencia"]+":"+digest,paid,checked,
                     status="accredited")
    if doc["estado"]=="debito_en_curso" and paid==0 and net==charge:
        return Proof(candidate.key,"payment","fixture:"+doc["referencia"]+":"+digest,charge,checked,
                     status="debit_pending")
    raise SuspendedInput("Pago parcial, en conflicto o sin imputación suficiente; revisión humana.")
