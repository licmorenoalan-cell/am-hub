"""December 2026 review rehearsal; synthetic amounts and identities only."""
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from am_hub_fiscal_pilot import Candidate, Obligation, Proof
from am_hub_tax_calendar import encode_metadata, resolve

DAY = date(2026, 12, 21)
CLOCK = datetime(2026, 12, 21, 9, tzinfo=ZoneInfo("America/Argentina/Buenos_Aires"))


def cases():
    resolution = resolve({"id_externo": encode_metadata(dict(
        impuesto="MONOTRIBUTO", obligacion="MENSUAL", jurisdiccion="NACIONAL",
        periodo="2026-12", terminacion=9))})
    if resolution["contexto"].get("estado") != "verificado":
        raise ValueError("Falta una fecha oficial exacta para el ensayo de diciembre.")
    due = date.fromisoformat(resolution["fecha"])
    charge = Decimal("1430.25")
    def make(name, proof=None, *, balance=charge, network="Red Link", medium="standard"):
        key = Obligation("DEMO-" + name, "MONOTRIBUTO", "NACIONAL", "2026-12")
        evidence = () if not proof else (Proof(key, ref="DEMO-REF-" + name, checked=DAY, **proof),)
        return Candidate(key, due, balance, evidence, network=network, medium=medium, assessed=charge)
    active = dict(kind="vep", status="active", amount=charge, network="Red Link",
                  medium="standard", expires=DAY + timedelta(days=2))
    def mismatch(name, **identity):
        item = make(name, active)
        return replace(item, evidence=(replace(item.evidence[0], key=replace(item.key, **identity)),))
    return (
        make("PAGO-IMPUTADO", dict(kind="payment", status="accredited", amount=charge), balance=Decimal(0)),
        make("DEBITO-EN-CURSO", dict(kind="payment", status="debit_pending", amount=charge)),
        make("VEP-VIGENTE-LINK", active),
        make("VEP-VENCIDO", dict(active, expires=DAY - timedelta(days=1))),
        make("CERO-SIN-CONSTANCIA", balance=Decimal(0)),
        mismatch("VEP-DEUDA-DE-OTRO-PERIODO", period="2026-11"),
        mismatch("VEP-DE-OTRO-TITULAR", holder="DEMO-FUERA-DE-ALCANCE"),
        make("VEP-OTRA-RED", dict(active, network="Banelco")),
        make("SALDO-SIN-CONSULTA-VEP"),
        make("SIN-VEP-CONFIRMADO", dict(kind="no_active_vep", status="unpaid", amount=charge)),
        make("VEP-VIGENTE-QR", dict(active, network="", medium="QR"), network="", medium="QR"),
        make("VEP-NUEVO", dict(active, status="Nuevo", expires=None)),
    )
