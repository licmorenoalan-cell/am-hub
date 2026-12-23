"""Link the existing import review and draft queue for exact IIBB test cards."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from am_hub_fiscal_arba_batch import demo_arba_batches
from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import FixtureMailbox
from am_hub_fiscal_import_review import LAYOUTS, LotReceiptFixture, ReceiptFixture, review
from am_hub_fiscal_loadfiles import demo_artifacts
from am_hub_fiscal_orchestration_fixture import FixtureDocuments, Record, run_fixture
from am_hub_fiscal_pilot import Candidate, Proof
from am_hub_fiscal_filing_acceptance import FORMS, Receipt


@dataclass(frozen=True)
class Import:
    route: str
    inputs: dict
    expected: dict
    destination: dict
    receipts: tuple
    lots: tuple = ()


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
    demo = demo_config()
    cm = regime == "Convenio Multilateral"
    route = "cm03" if cm else "arba_percepciones"
    row = plan(demo["client_id"],demo["profile_id"],[demo["card_ids"][1 if cm else 3]],
               demo["clients"],demo["profiles"],demo["cards"],_fixture=True)[0][0]
    key = row["key"]
    at = datetime.combine(row["due"]-timedelta(days=1),time(9),ART)
    record, expected = (demo_artifacts()[0] if cm else demo_arba_batches()[1])
    cuit = demo["profiles"][0]["cuit"]
    record, expected = dict(record,cuit=cuit), dict(expected,cuit=cuit)
    gross = "31.50" if cm else "7.84"
    deductions = "34.00" if cm else "10.34"
    if scenario == "A pagar":
        gross = "31.50" if cm else "30.34"
        deductions = "11.50" if cm else "10.34"
    balance = "20.00" if scenario == "A pagar" else "0.00"
    credit = "0.00" if scenario == "A pagar" else "2.50"
    expected = dict(expected,declaracion_fixture=dict(secuencia=0,saldo=balance,credito=credit))
    _,manifest,_ = review(route,record,expected)
    ctx = manifest["contexto"]
    destination = dict(ctx,modo="SOLO_FIXTURES",pantalla=LAYOUTS[route][1],sha256=manifest["sha256"])
    receipt = ReceiptFixture(ctx,LAYOUTS[route][2],0,"DEMO-ACUSE-90000123",True,balance,credit)
    lots = ()
    if not cm:
        destination["archivo"] = manifest["archivo"]
        lots = (LotReceiptFixture(ctx,"P",manifest["archivo"],manifest["sha256"],"aceptado","DEMO-LOTE-1",
                                  2,"10.34",0),)
    entry = Import(route,record,expected,destination,() if scenario == "Sin acuse" else (receipt,),lots)
    voucher = Proof(key,"vep","99001234",Decimal("20.00"),at.date(),row["due"]+timedelta(days=1),
                    network="Red Link",status="active") if scenario == "A pagar" else None
    accepted, prepared = prepare(row,cuit,entry,at.date(),assessment=gross,separate_deductions=deductions,
                                 voucher=voucher,voucher_pdf=b"%PDF-DEMO VEP 99001234" if voucher else None)
    result = dict(tarjeta=row["card"],periodo=key.period,regimen=regime,**accepted,
                  estado_aviso="Bloqueado: falta acuse",adjuntos=[],borradores_ficticios=0)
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
