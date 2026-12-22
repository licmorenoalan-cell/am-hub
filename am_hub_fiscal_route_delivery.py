"""Seven-route offline rehearsal from reviewed evidence to a private draft journal."""
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import Evidence, FixtureMailbox, Scope, source_documents
from am_hub_fiscal_filing_acceptance import FORMS, Receipt
from am_hub_fiscal_pilot import Candidate, Proof
from am_hub_fiscal_route_acceptance import CONTRACTS, examine
from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_source_contract import Channel, ReadGrant

SCENARIOS = ("Sin saldo", "Saldo a favor", "A pagar", "Falta evidencia")


def _verify_mono_components(components, balance):
    if (not isinstance(components, dict)
            or set(components) != {"impositivo", "previsional", "obra_social"}
            or any(not isinstance(v, Decimal) or not v.is_finite() or v < 0 for v in components.values())
            or sum(components.values()) != balance):
        raise ValueError("No concilian los tres componentes de la cuota de Monotributo.")


def prepare(row, at, scenario, *, mono_components=None):
    if scenario not in SCENARIOS:
        raise ValueError("Escenario fuera de la simulación.")
    key, due = row["key"], row["due"]
    route = key.tax, key.jurisdiction
    day = at.date()
    balance = Decimal("20.42") if scenario in ("A pagar", "Falta evidencia") else Decimal("0")
    credit = Decimal("12.30") if scenario == "Saldo a favor" else Decimal("0")
    # Use the independently mapped legal date as the synthetic processing date.
    candidate = Candidate(key, due, balance, credit=credit, network="Red Link")
    grant = ReadGrant(Channel.VERIFIED_IMPORT, key, "fixture:" + CONTRACTS[route].source, day)
    transaction, number = "9988776610", "999654321"
    needs_filing = route in FORMS
    receipts = (Receipt(key, FORMS[route], 0, "DEMO-ACUSE-" + transaction,
                        day, balance, credit),) if needs_filing and scenario != "Falta evidencia" else ()
    vep = Proof(key, "vep", number, balance, day, day+timedelta(days=2), network="Red Link", status="active")
    findings = examine(candidate, day, grants=(grant,), receipts=receipts,
                       proofs=(vep,) if scenario == "A pagar" or (scenario == "Falta evidencia" and needs_filing) else ())
    if findings["resultado"] not in ("Sin saldo", "Saldo a favor", "VEP oficial reutilizable"):
        return findings, None
    if key.tax == "MONOTRIBUTO":
        try:
            _verify_mono_components(mono_components, balance)
        except ValueError as exc:
            return dict(findings, resultado="Evidencia incompleta", motivo=str(exc)), None
    scope = Scope("DEMO-FICHA-COMUN", "00000000019", key.period, "1", "fixture@example.com", *route)
    kinds = source_documents(scope) | ({"vep"} if balance else set())
    # Deliberately synthetic bytes; no PDF source claim is inferred from filenames.
    docs = {kind: f"%PDF-DEMO {key.tax}/{key.jurisdiction}/{key.period}/{kind}".encode() for kind in kinds}
    if balance and findings["referencia_vep"] != vep.ref:
        raise ValueError("El VEP del expediente no coincide con la comprobación.")
    money = lambda value: f"{value:.2f}".replace(".", ",")
    proof = Evidence(scope, transaction, due, money(balance),
                     tuple(sorted((kind, sha256(raw).hexdigest()) for kind, raw in docs.items())), True,
                     credit=money(credit), vep_amount=money(vep.amount) if balance else "",
                     vep_number=vep.ref if balance else "", vep_expires=vep.expires if balance else None,
                     unpaid_verified_on=day if balance else None, reviewed_at=at if balance else None)
    fields = dict(email=scope.email, cliente="Titular ficticio", monto=money(balance or credit), resultado=scenario)
    return findings, (scope, proof, fields, docs)


def preview_delivery(scenario, *, calendar=None):
    config = demo_config()
    rows, blocked = plan(config["client_id"], config["profile_id"], config["card_ids"],
                         config["clients"], config["profiles"], config["cards"],
                         calendar=calendar, _fixture=True)
    if blocked and calendar is None:
        raise ValueError("Una fecha de las tarjetas ficticias dejó de resolverse.")
    output = []
    mailbox = FixtureMailbox()
    with TemporaryDirectory(prefix="amhub-route-delivery-") as directory:
        root = Path(directory).resolve()
        for row in rows:
            at = datetime.combine(row["due"]-timedelta(days=1), datetime.min.time(), ART)
            mono = None
            if row["key"].tax == "MONOTRIBUTO":
                amounts = ("5.12", "10.20", "5.10") if scenario == "A pagar" else ("0", "0", "0")
                mono = dict(zip(("impositivo", "previsional", "obra_social"), map(Decimal, amounts)))
            findings, package = prepare(row, at, scenario, mono_components=mono)
            key = row["key"]
            record = dict(impuesto=key.tax, jurisdiccion=key.jurisdiction, periodo=key.period,
                          evidencia=findings["resultado"], acuse=findings["acuse"], motivo=findings["motivo"],
                          antes_del_horario="No programado", borrador="Bloqueado", reejecucion="No ejecutada",
                          adjuntos=[], borradores=0)
            if package is not None:
                scope, proof, fields, docs = package
                queue = Queue(root)
                queue.stage(scope, proof, fields, docs, at)
                approval = queue._binding(scope, proof, fields)
                before = len(mailbox.drafts)
                record["antes_del_horario"] = queue.tick(scope, proof, fields, mailbox, at-timedelta(seconds=1),
                                                         approved=approval)
                record["borrador"] = queue.tick(scope, proof, fields, mailbox, at, approved=approval,
                                                absence_reviewed=True)
                record["reejecucion"] = Queue(root).tick(scope, proof, fields, mailbox, at, approved=approval,
                                                         absence_reviewed=True)
                record["borradores"] = len(mailbox.drafts)-before
                record["adjuntos"] = sorted(docs)
            output.append(record)
    return dict(modo="SOLO_FIXTURES", escenario=scenario, rutas=output,
                escrituras_externas=0, veps_emitidos=0, pagos=0, envios=0)
