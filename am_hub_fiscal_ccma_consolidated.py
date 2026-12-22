"""Reconcile a CCMA selection against an existing consolidated VEP; never writes."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import re


@dataclass(frozen=True)
class Selection:
    tax: str
    concept: str
    principal: Decimal
    interest: Decimal


@dataclass(frozen=True)
class VoucherLine:
    tax: str
    concept: str
    amount: Decimal


def reconcile_fixture(*, holder, cuit, voucher_cuit, period, selection_ref, linked_collection_ref,
                      voucher_ref, expires, subveps, booked, displayed):
    """The selection reference binds the period; the voucher alone doesn't."""
    if (not holder.startswith("DEMO-") or not re.fullmatch(r"00[0-9]{9}", cuit) or cuit != voucher_cuit
            or not re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])", period)
            or not re.fullmatch(r"DEMO-CCMA-[0-9]+", selection_ref)
            or linked_collection_ref != selection_ref
            or not re.fullmatch(r"DEMO-VEP-[0-9]+", voucher_ref)
            or type(expires) is not date or type(subveps) is not int or subveps < 1):
        raise ValueError("Identidad, período o vínculo del volante y selección no verificables.")
    def money(value):
        return isinstance(value,Decimal) and value.is_finite() and value>=0 and value.as_tuple().exponent>=-2

    expected, found = {}, {}
    for row in booked:
        key = (row.tax, row.concept)
        if not all(re.fullmatch(r"[0-9]{2,5}", value) for value in key) or key in expected or not (
                money(row.principal) and money(row.interest)) or row.principal + row.interest <= 0:
            raise ValueError("Selección duplicada o importe inválido.")
        expected[key] = row.principal + row.interest
    for row in displayed:
        key = (row.tax, row.concept)
        if key in found or not money(row.amount) or row.amount <= 0:
            raise ValueError("Comprobante duplicado o importe inválido.")
        found[key] = row.amount
    if not expected or expected != found:
        raise ValueError("No concilian los grupos por impuesto/concepto; el total solo no alcanza.")
    return dict(periodo=period, grupos=len(found), subveps_informados=subveps, total=sum(found.values()),
                vep="Existente · vigencia y pago no acreditados", permite_duplicar=False,
                pago="No verificado", referencia= voucher_ref, expiracion=expires)


def demo_data():
    booked = tuple(Selection(str(500+i), "10", Decimal(i*10), Decimal(i)/100) for i in range(1,5))
    displayed = tuple(VoucherLine(r.tax,r.concept,r.principal+r.interest) for r in booked)
    return dict(holder="DEMO-CCMA", cuit="00000000019", voucher_cuit="00000000019", period="2026-09",
                selection_ref="DEMO-CCMA-1", linked_collection_ref="DEMO-CCMA-1", voucher_ref="DEMO-VEP-1",
                expires=date(2026,12,27), subveps=5, booked=booked, displayed=displayed)
