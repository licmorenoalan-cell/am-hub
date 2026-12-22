"""Fixture-only adapters: keep source evidence separate from what a card claims."""
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from am_hub_fiscal_card_schedule import ROUTE, demo_config, plan
from am_hub_fiscal_filing_acceptance import FORMS, Filing, Receipt, reconcile
from am_hub_fiscal_pilot import Candidate, Proof, decision
from am_hub_fiscal_source_contract import Channel, OfflineAcquisition, ReadGrant
from am_hub_fiscal_worker import SuspendedInput


@dataclass(frozen=True)
class Contract:
    source: str
    artifact: str
    limitations: str


CONTRACTS = {
    ("IVA", "NACIONAL"): Contract("Portal IVA", "Apertura y retenciones F.2051 (subconjuntos)",
                                 "Requiere acuse; entrega a Zoho solo ensayada."),
    ("IIBB", "BUENOS AIRES"): Contract("ARBA DDJJ Web", "Lotes ZIP R/P, altas mensuales",
                                      "Aceptación de lote y acuse deben acreditarse por separado."),
    ("IIBB", "COMARB"): Contract("SIFERE", "XML de actividades por jurisdicción",
                                "No sustituye CM03, acuse ni pago de la jurisdicción."),
    ("IIBB", "CABA"): Contract("AGIP e-SICOL", "Sin archivo generado",
                              "Falta diseño vigente y muestra aceptada para el régimen local."),
    ("MONOTRIBUTO", "NACIONAL"): Contract("CCMA Monotributo", "Sin archivo de DDJJ",
                                         "Conciliar cuota y sus tres componentes; deuda previa por separado."),
    ("AUTONOMOS", "NACIONAL"): Contract("CCMA Autónomos", "Sin archivo de DDJJ",
                                       "Conciliar aporte, red y estado del volante."),
    ("GANANCIAS", "NACIONAL"): Contract("ARCA anticipos personas humanas", "Sin archivo de DDJJ",
                                       "Falta lector autorizado del anticipo exacto; no inferir de una DDJJ anual."),
}


class FixtureEvidence:
    channel = Channel.VERIFIED_IMPORT

    def __init__(self, contract, proofs):
        self.source = "fixture:" + contract.source
        self.proofs = tuple(proofs)

    def read(self, key, day):
        return self.proofs


def examine(candidate, day, *, grants=(), proofs=(), receipts=(), sequence=0):
    key = candidate.key
    route = key.tax, key.jurisdiction
    if not key.holder.startswith("DEMO-") or route not in CONTRACTS:
        raise SuspendedInput("Solo un alcance ficticio de una ruta conocida.")
    contract = CONTRACTS[route]
    needs_filing = route in FORMS
    adapter = FixtureEvidence(contract, proofs)
    if not any(g.channel == adapter.channel and g.obligation == key and g.source == adapter.source
               and g.ends_on >= day for g in grants):
        raise SuspendedInput("Falta permiso vigente de la fuente para este titular y período.")
    # Neither a prior card decision nor the generic payload may stand in for a filing.
    if any(p.kind == "filed" for p in proofs):
        raise SuspendedInput("El acuse se presenta por el contrato de DDJJ, no por el de pagos.")
    candidate = replace(candidate, evidence=(), requires_filing=needs_filing)
    if proofs:
        candidate = OfflineAcquisition((candidate,), adapter, grants).prepare(candidate, day)
    report = "No aplica"
    if needs_filing:
        candidate, filing = reconcile(Filing(candidate, sequence, tuple(receipts)), day)
        report = filing["presentacion"]
    elif receipts:
        raise SuspendedInput("Una DDJJ no acredita una cuota ni un anticipo.")
    result = decision(candidate, day)
    return dict(fuente=contract.source, archivo=contract.artifact, detalle=contract.limitations, acuse=report,
                resultado=result["estado"], motivo=result["causa"], referencia_vep=result["referencia_vep"],
                borrador="No generado",
                operaciones_externas=0)


def preview(day=date(2026, 12, 23)):
    cfg = demo_config()
    rows, blocked = plan(cfg["client_id"], cfg["profile_id"], cfg["card_ids"],
                         cfg["clients"], cfg["profiles"], cfg["cards"], _fixture=True)
    ready = {(r["key"].tax, r["key"].jurisdiction): r for r in rows}
    result = []
    for idx, (tax, _, jurisdiction) in enumerate(ROUTE):
        route = tax, jurisdiction
        contract = CONTRACTS[route]
        if route not in ready:
            result.append(dict(impuesto=tax, jurisdiccion=jurisdiction, fuente=contract.source,
                               archivo=contract.artifact, acuse="No consultado", borrador="No generado",
                               resultado=blocked[cfg["card_ids"][idx]], operaciones_externas=0))
            continue
        row = ready[route]
        key = row["key"]
        candidate = Candidate(key, row["due"], Decimal("20"), network="Red Link")
        grant = ReadGrant(Channel.VERIFIED_IMPORT, key, "fixture:" + contract.source, day)
        unavailable = examine(candidate, day, grants=(grant,))
        accepted = (Receipt(key, FORMS[route], 0, "DEMO-ACUSE-COBERTURA", day, candidate.balance, candidate.credit),) if route in FORMS else ()
        vep = Proof(key, "vep", "DEMO-VEP-COBERTURA", Decimal("20"), day, day+timedelta(days=1),
                    network="Red Link", status="active")
        complete = examine(candidate, day, grants=(grant,), receipts=accepted, proofs=(vep,))
        result.append(dict(impuesto=tax, jurisdiccion=jurisdiction, periodo=key.period,
                           sin_evidencia=unavailable["motivo"], **complete))
    return result
