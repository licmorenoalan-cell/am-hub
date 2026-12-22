"""Offline, deterministic fiscal rehearsal. No adapters for real execution."""
from __future__ import annotations
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal
from hashlib import sha256
from itertools import groupby
import json

from am_hub_fiscal import calcular_iva, calcular_iibb, calcular_iibb_convenio
from am_hub_tax_calendar import encode_metadata, resolve


@dataclass(frozen=True, order=True)
class Obligation:
    holder: str
    tax: str
    jurisdiction: str
    period: str


@dataclass(frozen=True)
class Proof:
    key: Obligation
    kind: str  # filed, payment, vep, no_active_vep
    ref: str
    amount: Decimal | None = None
    checked: date | None = None
    expires: date | None = None
    network: str = ""
    medium: str = ""  # QR / standard, separate from payment network
    verified: bool = True
    status: str = ""  # accredited, unpaid, or active as applicable
    credit: Decimal = Decimal("0")


@dataclass(frozen=True)
class Candidate:
    key: Obligation
    due: date | None
    balance: Decimal | None
    evidence: tuple[Proof, ...] | frozenset[Proof] = ()
    requires_filing: bool = False
    historical: bool = False
    network: str = ""
    medium: str = ""
    credit: Decimal = Decimal("0")
    assessed: Decimal | None = None  # Optional verified original charge, distinct from net balance.


def decision(candidate, day):
    k = candidate.key
    result = dict(asdict(k), vencimiento_legal=candidate.due, expiracion_volante=None,
                  importe=candidate.balance, referencia_vep="", red=candidate.network,
                  modalidad=candidate.medium, saldo_a_favor=candidate.credit, causa="", borrador=None)
    proof = set(candidate.evidence)
    result["evidencia"] = sorted({p.ref for p in proof if p.verified})

    def outcome(status, reason):
        return dict(result, estado=status, causa=reason)

    if any(p.key != k for p in proof):
        return outcome("Bloqueado", "Evidencia de otro titular, impuesto, jurisdicción o período.")
    verified = {p for p in proof if p.verified and p.ref and p.checked and p.checked <= day}
    if candidate.balance is None or candidate.due is None:
        return outcome("Evidencia incompleta", "Falta saldo de la obligación o vencimiento legal.")
    filings = {p for p in verified if p.kind == "filed"}
    if candidate.requires_filing and not filings:
        return outcome("Evidencia incompleta", "Falta acuse de presentación para esta obligación.")
    if len(filings) > 1:
        return outcome("Bloqueado", "Hay más de un acuse sin una secuencia de presentación conciliada.")
    if any((p.amount, p.credit) != (candidate.balance, candidate.credit) for p in filings):
        return outcome("Bloqueado", "El importe del acuse difiere del cálculo; conciliar antes de continuar.")
    payments = {p for p in verified if p.kind == "payment" and p.status == "accredited"}
    debits = {p for p in verified if p.kind == "payment" and p.status == "debit_pending" and p.checked == day}
    if payments:
        paid_against = candidate.assessed if candidate.assessed is not None else candidate.balance
        if (not debits and len(payments) == 1 and paid_against is not None
                and (candidate.assessed is None or candidate.balance == 0)
                and paid_against > 0 and next(iter(payments)).amount == paid_against):
            return outcome("Pago acreditado", "Constancia acreditada; no corresponde generar ni pedir otro pago.")
        return outcome("Bloqueado", "Pago parcial, importe distinto o constancias en conflicto.")
    if debits:
        debit_against = candidate.assessed if candidate.balance == 0 else candidate.balance
        if (len(debits) != 1 or debit_against is None or debit_against <= 0
                or next(iter(debits)).amount != debit_against):
            return outcome("Bloqueado", "El débito informado no coincide con el cargo de la obligación.")
        return outcome("Débito en curso", "No está acreditado; volver a consultar antes de preparar otro pago.")
    if any(p.kind == "payment" for p in proof):
        return outcome("Evidencia incompleta", "Hay un pago informado sin acreditación verificada.")
    if candidate.balance == 0:
        if candidate.credit > 0:
            return outcome("Saldo a favor", "No corresponde volante; se conserva el crédito informado.")
        return outcome("Sin saldo", "No corresponde volante; sin afirmar que se efectuó un pago.")
    if candidate.balance < 0:
        return outcome("Bloqueado", "Saldo inválido para un volante.")

    veps = {p for p in verified if p.kind == "vep"}
    unavailable = any(p.kind == "vep" for p in proof - verified)
    fresh_absence = {p for p in verified if p.kind == "no_active_vep"
                     and p.checked == day and p.status == "unpaid"}
    if unavailable:
        return outcome("Evidencia incompleta", "Hay un posible VEP sin verificación suficiente.")
    existing = {p for p in veps if p.status == "recorded"}
    if existing:
        if len(veps) != 1 or fresh_absence:
            return outcome("Bloqueado", "El VEP documentado contradice otro insumo.")
        item = next(iter(existing))
        result.update(expiracion_volante=item.expires, referencia_vep=item.ref)
        if (item.amount, item.network, item.medium) != (candidate.balance, candidate.network, candidate.medium):
            return outcome("Bloqueado", "El VEP documentado no coincide con la obligación.")
        return outcome("VEP existente · pago por verificar",
                       "Se conserva el volante documentado. No confirma pago ni vigencia en la red.")
    in_transit = {p for p in veps if p.status.strip().casefold() in {"nuevo", "new"}}
    if in_transit:
        if len(in_transit) != 1 or len(veps) != 1 or fresh_absence:
            return outcome("Bloqueado", "Evidencia contradictoria sobre el VEP en tránsito.")
        vep = next(iter(in_transit))
        result.update(expiracion_volante=vep.expires, referencia_vep=vep.ref)
        return outcome("VEP en tránsito", "Emitido; falta recepción de la red. No generar otro.")
    active = {p for p in veps if p.status == "active" and p.checked == day and p.expires and p.expires > day}
    if any(p.expires is None or (p.expires >= day and p not in active) for p in veps):
        return outcome("Evidencia incompleta", "Falta estado actualizado o la hora exacta de expiración del VEP.")
    if len(active) > 1 or (active and fresh_absence):
        return outcome("Bloqueado", "Evidencia contradictoria sobre volantes vigentes.")
    if active:
        vep = next(iter(active))
        result.update(expiracion_volante=vep.expires, referencia_vep=vep.ref)
        if (vep.amount, vep.network, vep.medium) != (candidate.balance, candidate.network, candidate.medium):
            return outcome("Bloqueado", "El VEP vigente no coincide en importe, red o modalidad.")
    elif veps:
        result["expiracion_volante"] = max(p.expires for p in veps)
    if candidate.historical:
        return outcome("Deuda histórica", "Revisar aparte. No sumar a la cuota del período corriente.")
    if active:
        return outcome("VEP oficial reutilizable", "Vigente según evidencia simulada; no generar otro.")
    if veps:
        return outcome("VEP vencido", "No utilizar el volante expirado; revisar saldo actualizado.")
    if len(fresh_absence) != 1:
        return outcome("Evidencia incompleta", "Falta verificación al día de saldo impago y ausencia de VEP vigente.")
    if any(p.amount is not None and p.amount != candidate.balance for p in fresh_absence):
        return outcome("Bloqueado", "El saldo impago informado no coincide con el saldo de la obligación.")
    return outcome("Revisión interna", "Cuota impaga sin volante vigente según evidencia simulada.")


def dry_run(candidates, day, reviewed=()):
    """Deduplicate exact rows, fail closed on conflicts; prepare an in-memory audit."""
    rows = []
    for key, group in groupby(sorted(candidates, key=lambda c: c.key), key=lambda c: c.key):
        variants = {replace(c, evidence=frozenset(c.evidence)) for c in group}
        if len(variants) == 1:
            row = decision(next(iter(variants)), day)
        else:
            row = dict(asdict(key), estado="Bloqueado", causa="Fuentes duplicadas con datos distintos.",
                       borrador=None)
        identity = json.dumps(asdict(key), sort_keys=True)
        row["id"] = sha256(identity.encode()).hexdigest()[:20]
        versions = []
        for candidate in variants:
            content = asdict(candidate)
            content["evidence"] = sorted(
                (_canonical(asdict(item)) for item in candidate.evidence)
            )
            versions.append(_canonical(content))
        row["version"] = sha256(_canonical(["v1", day, sorted(versions)]).encode()).hexdigest()
        can_review = row["estado"] in ("Revisión interna", "VEP oficial reutilizable")
        if can_review and (row["id"], row["version"]) in reviewed:
            intent = ("Referencia existente: " + row["referencia_vep"] if row["referencia_vep"]
                      else "Verificar manualmente; no hay volante para adjuntar.")
            row["borrador"] = {
                "asunto": f"[SIMULACIÓN INTERNA] {key.tax} · {key.holder} · {key.period} · {key.jurisdiction}",
                "texto": (f"Importe de prueba: ${row['importe']:.2f}. Vencimiento legal: {row['vencimiento_legal']}. "
                          f"Expiración del volante: {row['expiracion_volante'] or 'no aplica'}. "
                          f"Red: {row['red'] or 'no aplica'}; modalidad: {row['modalidad'] or 'no aplica'}. "
                          f"{intent} No enviar ni pagar."),
            }
        rows.append(row)
    return dict(modo="DRY_RUN_SINTÉTICO", fecha_corte=day, obligaciones=rows,
                auditoria=[dict(id=r["id"], version=r["version"], estado=r["estado"], causa=r["causa"],
                                revision_simulada=r["borrador"] is not None) for r in rows],
                escrituras=0)


def _canonical(value):
    def encode(item):
        if isinstance(item, Decimal):
            return format(item.normalize(), "f")
        if isinstance(item, date):
            return item.isoformat()
        raise TypeError(type(item).__name__)

    return json.dumps(value, sort_keys=True, default=encode, separators=(",", ":"))


@dataclass(frozen=True)
class Sirtac:
    key: Obligation
    certificate: str  # normalized authoritative identifier, not the import row ID
    amount: Decimal
    source: str


def sirtac_total(key, entries):
    """Return no usable deduction if ownership or identity cannot be reconciled."""
    unique = {}
    for row in entries:
        ref = row.certificate.strip()
        if row.key != key or not ref or not row.source or not row.amount.is_finite() or row.amount <= 0:
            raise ValueError("SIRTAC sin identidad, importe válido o correspondencia con la obligación.")
        if ref in unique and unique[ref] != row.amount:
            raise ValueError("SIRTAC con importes contradictorios para el mismo certificado.")
        unique[ref] = row.amount
    return sum(unique.values(), Decimal("0"))


DEMO_DAY = date(2026, 12, 21)


def demo_cases():
    """No live source, CUIT, QR, file or account; dates here are test fixtures."""
    def due(tax, jurisdiction, kind, period, day):
        fields = dict(impuesto=tax, jurisdiccion="COMARB" if kind == "CM03" else jurisdiction,
                      obligacion=kind, periodo=period)
        # Same strict resolver used by Tareas/recurrences; private fixture calendar only.
        synthetic = dict(fields, vencimiento=day, terminaciones=list(range(10)),
                         verificado=True, fuente="https://calendar.example/fixture",
                         norma="Fixture sin valor legal", verificado_el="2026-12-01")
        card = {"id_externo": encode_metadata(dict(fields, terminacion=2)), "frecuencia": "Mensual"}
        return date.fromisoformat(resolve(card, calendar=[synthetic])["fecha"])

    def candidate(holder, tax, jur, amount, *, period=None, kind="MENSUAL",
                  deadline="2026-12-21", network="", medium="", evidence=(), filed=False, old=False):
        period = period or ("2026-12" if tax == "MONOTRIBUTO" else "2026-11")
        key = Obligation(holder, tax, jur, period)
        proofs = tuple(Proof(key=key, ref=f"DEMO-{holder}-{n}", checked=DEMO_DAY, **item)
                       for n, item in enumerate(evidence, 1))
        return Candidate(key, due(tax, jur, kind, period, deadline) if not old else date(2026, 10, 20),
                         amount, proofs, filed, old, network, medium)

    def vep(amount, network, medium="standard", expires=date(2026, 12, 24)):
        return dict(kind="vep", status="active", amount=amount, network=network,
                    medium=medium, expires=expires)

    q = Decimal("12000")
    pending = dict(kind="no_active_vep", status="unpaid")
    vat = calcular_iva(21000, 10000)["saldo_pagar"]
    local_key = Obligation("Local-I", "IIBB", "CABA", "2026-11")
    deductions = sirtac_total(local_key, (
        Sirtac(local_key, "CERT-DEMO-1", Decimal("500"), "Padrón ficticio"),
        Sirtac(local_key, "CERT-DEMO-1", Decimal("500"), "Resumen ficticio"),
    ))
    local = calcular_iibb(100000, 3, retenciones=deductions)["saldo_pagar"]
    cm = calcular_iibb_convenio(100000, [
        {"codigo":"901", "coeficiente":Decimal(".4"), "alicuota":3},
        {"codigo":"902", "coeficiente":Decimal(".6"), "alicuota":4, "retenciones":100},
    ])
    first = candidate("Titular-A", "MONOTRIBUTO", "NACIONAL", q, medium="QR",
                      evidence=(vep(q, "", "QR"),))
    return (
        first, first,  # Two recurring cards for one exact obligation.
        candidate("Titular-B", "MONOTRIBUTO", "NACIONAL", q, network="Banelco", medium="standard",
                  evidence=(vep(q, "Banelco"),)),
        candidate("Cuota-C", "MONOTRIBUTO", "NACIONAL", q, evidence=(pending,)),
        candidate("Cuota-C", "MONOTRIBUTO", "NACIONAL", q, period="2026-10", old=True, evidence=(pending,)),
        candidate("Autónomos-D", "AUTONOMOS", "NACIONAL", q, network="Banelco", medium="standard",
                  evidence=(vep(q, "Banelco"),), deadline="2026-12-09"),
        candidate("Autónomos-E", "AUTONOMOS", "NACIONAL", q, network="Red Link", medium="standard",
                  evidence=(vep(q, "Red Link", expires=date(2026, 12, 19)),), deadline="2026-12-09"),
        candidate("Autónomos-J", "AUTONOMOS", "NACIONAL", q, network="Red Link", medium="standard",
                  evidence=(dict(vep(q, "Red Link"), status="Nuevo"),), deadline="2026-12-09"),
        candidate("IVA-F", "IVA", "NACIONAL", vat, filed=True,
                  evidence=(dict(kind="filed", amount=vat), dict(kind="payment", status="accredited", amount=vat))),
        candidate("Local-G", "IIBB", "CABA", local, filed=True),
        candidate("Local-I", "IIBB", "CABA", local, filed=True,
                  evidence=(dict(kind="filed", amount=local), pending)),
        *(candidate("Convenio-H", "IIBB", r["codigo"], r["saldo_pagar"], filed=True, kind="CM03",
                    evidence=(dict(kind="filed", amount=r["saldo_pagar"] + (1 if r["codigo"] == "902" else 0)),
                              pending)) for r in cm["detalle"]),
    )
