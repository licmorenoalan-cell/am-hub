"""Link the existing import review and draft queue for exact IIBB test cards."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from am_hub_fiscal_arba_batch import demo_arba_batches
from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import FixtureMailbox
from am_hub_fiscal_import_review import LAYOUTS, LotReceiptFixture, ReceiptFixture, review
from am_hub_fiscal_loadfiles import demo_artifacts, number
from am_hub_fiscal_orchestration_fixture import FixtureDocuments, Record, run_fixture
from am_hub_fiscal_pilot import Candidate, Proof
from am_hub_fiscal_filing_acceptance import FORMS, Receipt
from am_hub_fiscal_supervised_intake import Case, assess


@dataclass(frozen=True)
class Import:
    route: str
    inputs: dict
    expected: dict
    destination: dict
    receipts: tuple
    lots: tuple = ()


@dataclass(frozen=True)
class CM03Receipt:
    cuit: str
    period: str
    form: str
    sequence: int
    reference: str
    accepted: bool
    settlements: tuple
    balance: str
    credit: str


def prepare_cm03_group(row, cuit, jurisdictions, entries, deductions, day, *,
                       receipt=None, voucher=None, voucher_pdf=None):
    """Reconcile independently controlled art. 2 fixture files, not an official return."""
    key = row["key"]
    if ((key.tax, key.jurisdiction) != ("IIBB", "COMARB") or not key.holder.startswith("DEMO-")
            or not row["card"].startswith("DEMO-") or not cuit.startswith("00") or day > row["due"]):
        raise ValueError("Tarjeta fiscal o fecha fuera del ensayo.")
    inventory = tuple(jurisdictions)
    actual = tuple(entry.expected.get("jurisdiccion") for entry in entries)
    if (len(inventory) < 2 or len(set(inventory)) != len(inventory)
            or len(actual) != len(inventory) or set(actual) != set(inventory)
            or set(deductions) != set(inventory)):
        raise ValueError("Jurisdicción faltante, duplicada o fuera del inventario esperado.")
    settlements, details, sales = [], {}, set()
    coefficient = allocated = total_balance = total_credit = Decimal(0)
    for entry in sorted(entries, key=lambda item: item.expected["jurisdiccion"]):
        if entry.route != "cm03" or entry.destination is None or entry.receipts or entry.lots:
            raise ValueError("Se exige un destino por XML y un acuse independiente del conjunto.")
        _, manifest, checked = review("cm03", entry.inputs, entry.expected, destination=entry.destination)
        ctx, totals = manifest["contexto"], manifest["totales"]
        if (ctx["cuit"], ctx["periodo"]) != (cuit, key.period):
            raise ValueError("Titular o período distinto en la jurisdicción.")
        jur = ctx["jurisdiccion"]
        coef, base = number(entry.inputs["coeficiente"], 4, 1), Decimal(totals["base_atribuida"])
        sales.add(Decimal(totals["ingresos_gravados"]))
        coefficient += coef
        allocated += base
        gross, deduction = Decimal(manifest["impuesto_sin_ajustes_control"]), number(deductions[jur])
        balance, credit = max(gross - deduction, Decimal(0)), max(deduction - gross, Decimal(0))
        total_balance += balance
        total_credit += credit
        settlements.append((jur, manifest["sha256"], f"{deduction:.2f}", f"{balance:.2f}", f"{credit:.2f}"))
        details[jur] = dict(coeficiente=f"{coef:.4f}", base=f"{base:.2f}", impuesto=f"{gross:.2f}",
                            deducciones=f"{deduction:.2f}", saldo=f"{balance:.2f}", favor=f"{credit:.2f}",
                            archivo_sha256=manifest["sha256"])
    if coefficient != 1 or len(sales) != 1 or allocated not in sales:
        raise ValueError("Coeficientes, facturación común o suma de bases no concilian.")
    report = dict(checked, jurisdicciones=details, coeficiente_total=f"{coefficient:.4f}",
                  base_total=f"{allocated:.2f}", saldo=f"{total_balance:.2f}", favor=f"{total_credit:.2f}")
    if receipt is None:
        return report, None
    if (not isinstance(receipt, CM03Receipt) or (receipt.cuit, receipt.period, receipt.form) != (cuit, key.period, "CM03")
            or receipt.accepted is not True or type(receipt.sequence) is not int or receipt.sequence != 0
            or not re.fullmatch(r"DEMO-ACUSE-[A-Z0-9-]+", receipt.reference)
            or receipt.settlements != tuple(settlements)
            or (receipt.balance, receipt.credit) != (report["saldo"], report["favor"])):
        raise ValueError("El acuse no concilia con las jurisdicciones, la secuencia o el saldo agregado.")
    report["presentacion"] = "Acuse conciliado en fixture; sin presentación real"
    # A single-row notice cannot faithfully represent multiple liabilities or mixed credit and debt.
    if sum(Decimal(item["saldo"]) > 0 for item in details.values()) > 1 or (total_balance and total_credit):
        report["bloqueo_aviso"] = "Revisión por jurisdicción: no se compensan ni agrupan saldos en un solo VEP."
        return report, None
    if voucher is not None or voucher_pdf is not None:
        if (not voucher or not total_balance or voucher.key != key or voucher.amount != total_balance
                or voucher_pdf != f"%PDF-DEMO VEP {voucher.ref}".encode()):
            raise ValueError("El VEP ficticio no concilia con la obligación y el saldo.")
    docs = dict(ddjj=("%PDF-DEMO DDJJ " + " ".join(item[1] for item in settlements)).encode(),
                acuse=f"%PDF-DEMO acuse separado {receipt.reference}".encode())
    if voucher_pdf is not None:
        docs["vep"] = voucher_pdf
    proof = Receipt(key, "CM03", receipt.sequence, receipt.reference, day, total_balance, total_credit)
    items = tuple((label, sum(Decimal(detail[label]) for detail in details.values()))
                  for label in ("impuesto", "deducciones"))
    return report, Record(Candidate(key, row["due"], total_balance, credit=total_credit, network="Red Link"),
                          items, docs, proof, voucher)


def demo_cm03_group(cuit, period, scenario):
    inputs, expected = demo_artifacts()[0]
    payable = scenario == "A pagar"
    entries, settlements = [], []
    deductions = {"901": "11.50" if payable else "33.00", "902": "52.50" if payable else "53.50"}
    for jur, coef, base, balance, credit in (
        ("901", "0.3750", "1050.00", "20.00" if payable else "0.00", "0.00" if payable else "1.50"),
        ("902", "0.6250", "1750.00", "0.00", "0.00" if payable else "1.00"),
    ):
        scope = dict(cuit=cuit, periodo=period, jurisdiccion=jur, coeficiente=coef)
        data = dict(inputs, **scope, actividades=[dict(inputs["actividades"][0], base=base)])
        control = dict(expected, **scope)
        _, manifest, _ = review("cm03", data, control)
        destination = dict(manifest["contexto"], modo="SOLO_FIXTURES", pantalla=LAYOUTS["cm03"][1],
                           sha256=manifest["sha256"])
        entries.append(Import("cm03", data, control, destination, ()))
        settlements.append((jur, manifest["sha256"], deductions[jur], balance, credit))
    receipt = CM03Receipt(cuit, period, "CM03", 0, "DEMO-ACUSE-90000123", True, tuple(settlements),
                          "20.00" if payable else "0.00", "0.00" if payable else "2.50")
    return tuple(entries), deductions, receipt


def agip_rehearsal(scenario):
    case = Case("demo", "00000000019", "2026-10", ("IIBB", "CABA"), datetime(2026,11,15).date(),
                "1234567", "original")
    ticket = ("Acuse de Presentación\nFormulario: 5220 v100 -IIBB Ciudad\nCUIT: 00-00000001-9\n"
              "Impuesto: 5100 IIBB\nPeriodo: 10/2026\nNro. de Transacción: 1234567\n")
    if scenario == "Transacción distinta":
        ticket = ticket.replace("1234567", "2234567")
    result = assess(case, receipt=None if scenario == "Sin ticket" else ticket)
    return dict(regimen="AGIP e-SICOL", portal="No consultado", control_ticket=result["state"],
                presentacion="No acreditada", pago="No verificado", borradores_ficticios=0,
                proximo_paso="Cotejar F.5220 y ticket oficiales de la misma declaración, secuencia y saldo.",
                importacion="Sin layout de carga integral vigente verificado."), None


def prepare(row, scoped_cuit, source, day, *, assessment, separate_deductions="0.00",
            voucher=None, voucher_pdf=None):
    key = row["key"]
    expected_route = {"cm03":"COMARB","arba_percepciones":"BUENOS AIRES"}.get(source.route)
    if (not expected_route or not key.holder.startswith("DEMO-") or not row["card"].startswith("DEMO-")
            or (key.tax,key.jurisdiction) != ("IIBB",expected_route)
            or not scoped_cuit.startswith("00") or day > row["due"]):
        raise ValueError("Tarjeta fiscal o fecha fuera del ensayo.")
    raw, manifest, report = review(source.route,source.inputs,source.expected,destination=source.destination,
                                  receipts=source.receipts,lot_receipts=source.lots)
    expected_jurisdiction = "901" if expected_route == "COMARB" else "902"
    ctx = manifest["contexto"]
    if (ctx["cuit"],ctx["periodo"],ctx["jurisdiccion"]) != (scoped_cuit,key.period,expected_jurisdiction):
        raise ValueError("El insumo no pertenece al titular, período o jurisdicción de la tarjeta.")
    if expected_route == "BUENOS AIRES":
        if not report["lote"].startswith("Aceptación conciliada"):
            return report, None
        gross = Decimal(assessment)
        deductions = Decimal(manifest["totales"]["neto"])
    else:
        gross = Decimal(manifest["impuesto_sin_ajustes_control"])
        if gross != Decimal(assessment):
            raise ValueError("El impuesto de control no coincide con XML y bases de actividades.")
        deductions = Decimal(separate_deductions)
    if not all(v.is_finite() and v >= 0 for v in (gross,deductions)):
        raise ValueError("Importe de control no admisible.")
    balance, credit = max(gross-deductions,Decimal(0)), max(deductions-gross,Decimal(0))
    if not report["presentacion"].startswith("Acuse conciliado"):
        return report,None
    confirmed = source.receipts[0]
    if confirmed.sequence != 0 or (Decimal(confirmed.balance),Decimal(confirmed.credit)) != (balance,credit):
        raise ValueError("La secuencia o el saldo del acuse no concilian con la liquidación.")
    # The documented artifact uses the form printed by ARBA (R-606M).
    # The shared orchestration uses a route identifier (ARBA-DDJJ).
    # The import review above already checked the exact printed form.
    receipt = Receipt(key,FORMS[(key.tax,key.jurisdiction)],confirmed.sequence,confirmed.reference,day,balance,credit)
    # These artifacts explicitly stand in for reviewed documents in the
    # fixture. Neither the generated input nor the lot is the DDJJ/acuse.
    docs = dict(ddjj=f"%PDF-DEMO DDJJ {row['card']} {manifest['sha256']}".encode(),
                acuse=f"%PDF-DEMO acuse separado {confirmed.reference}".encode())
    if voucher_pdf is not None:
        if not voucher or not voucher_pdf.startswith(b"%PDF-DEMO "):
            raise ValueError("Falta PDF ficticio del mismo VEP.")
        if voucher_pdf != f"%PDF-DEMO VEP {voucher.ref}".encode():
            raise ValueError("El PDF del VEP no coincide con la referencia.")
        docs["vep"] = voucher_pdf
    record = Record(Candidate(key,row["due"],balance,credit=credit,network="Red Link"),
                    (("impuesto",gross),("deducciones",deductions)),docs,receipt,voucher)
    report.update(archivo_sha256=sha256(raw).hexdigest(), saldo=f"{balance:.2f}",favor=f"{credit:.2f}")
    return report,record


def rehearsal(regime, scenario):
    if regime == "AGIP e-SICOL":
        return agip_rehearsal(scenario)
    demo = demo_config()
    cm = regime == "Convenio Multilateral"
    route = "cm03" if cm else "arba_percepciones"
    row = plan(demo["client_id"],demo["profile_id"],[demo["card_ids"][1 if cm else 3]],
               demo["clients"],demo["profiles"],demo["cards"],_fixture=True)[0][0]
    key = row["key"]
    at = datetime.combine(row["due"]-timedelta(days=1),time(9),ART)
    cuit = demo["profiles"][0]["cuit"]
    voucher = Proof(key,"vep","99001234",Decimal("20.00"),at.date(),row["due"]+timedelta(days=1),
                    network="Red Link",status="active") if scenario == "A pagar" else None
    voucher_pdf = b"%PDF-DEMO VEP 99001234" if voucher else None
    if cm:
        entries, deductions, receipt = demo_cm03_group(cuit, key.period, scenario)
        accepted, prepared = prepare_cm03_group(row, cuit, ("901", "902"), entries, deductions, at.date(),
            receipt=None if scenario == "Sin acuse" else receipt, voucher=voucher, voucher_pdf=voucher_pdf)
        return _run(row, regime, at, accepted, prepared)
    record, expected = demo_arba_batches()[1]
    record, expected = dict(record,cuit=cuit), dict(expected,cuit=cuit)
    gross = "7.84"
    deductions = "10.34"
    if scenario == "A pagar":
        gross = "30.34"
    balance = "20.00" if scenario == "A pagar" else "0.00"
    credit = "0.00" if scenario == "A pagar" else "2.50"
    expected = dict(expected,declaracion_fixture=dict(secuencia=0,saldo=balance,credito=credit))
    _,manifest,_ = review(route,record,expected)
    ctx = manifest["contexto"]
    destination = dict(ctx,modo="SOLO_FIXTURES",pantalla=LAYOUTS[route][1],sha256=manifest["sha256"])
    receipt = ReceiptFixture(ctx,LAYOUTS[route][2],0,"DEMO-ACUSE-90000123",True,balance,credit)
    destination["archivo"] = manifest["archivo"]
    lots = (LotReceiptFixture(ctx,"P",manifest["archivo"],manifest["sha256"],"aceptado","DEMO-LOTE-1",
                                  2,"10.34",0),)
    entry = Import(route,record,expected,destination,() if scenario == "Sin acuse" else (receipt,),lots)
    accepted, prepared = prepare(row,cuit,entry,at.date(),assessment=gross,separate_deductions=deductions,
                                 voucher=voucher,voucher_pdf=voucher_pdf)
    return _run(row, regime, at, accepted, prepared)


def _run(row, regime, at, accepted, prepared):
    key = row["key"]
    result = dict(tarjeta=row["card"],periodo=key.period,regimen=regime,**accepted,
                  estado_aviso=accepted.get("bloqueo_aviso", "Bloqueado: falta acuse"),
                  adjuntos=[],borradores_ficticios=0)
    if prepared is None:
        return result, None
    box = FixtureMailbox()
    with TemporaryDirectory(prefix="amhub-iibb-fixture-") as tmp:
        root = Path(tmp).resolve()
        prepared_source = FixtureDocuments({key:prepared})
        first = run_fixture(Queue(root),prepared_source,key,box,at,at)
        repeated = run_fixture(Queue(root),prepared_source,key,box,at,at)
    fields, attachments = next(iter(box.drafts.values())) if box.drafts else (None,[])
    result.update(estado_aviso=first["estado"],reapertura=repeated["estado"],
                  borradores_ficticios=len(box.drafts),adjuntos=[name for name,_ in attachments])
    return result,fields
