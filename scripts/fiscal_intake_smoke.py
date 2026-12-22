"""Run the integrated synthetic file intake from an isolated folder."""
from datetime import date, datetime
from decimal import Decimal
import json
from pathlib import Path
import argparse
from contextlib import ExitStack

from am_hub_fiscal_intake import Expected, prepare_folder
from am_hub_fiscal_pilot import Candidate, Obligation
from am_hub_fiscal_source_contract import Channel, ReadGrant
from scripts.fiscal_browser_fixture import FixtureBrowser, fixture_portal

DAY = date(2026, 12, 21)


def clock():
    return datetime.fromisoformat("2026-12-21T09:00:00-03:00")


def demo():
    items = []
    for index, (kind, tax, jurisdiction, regime, balance, credit, period) in enumerate((
        ("F2051", "IVA", "NACIONAL", "IVA SIMPLE", 0, 630, "2026-11"),
        ("CM03", "IIBB", "COMARB", "CONVENIO MULTILATERAL", 0, 270, "2026-11"),
        ("CCMA-MONOTRIBUTO", "MONOTRIBUTO", "NACIONAL", "MONOTRIBUTO", 1500, 0, "2026-12"),
        ("CCMA-AUTONOMOS", "AUTONOMOS", "NACIONAL", "AUTONOMOS", 1700, 0, "2026-11"),
    ), 1):
        cuit = f"00{index:09d}"
        key = Obligation(f"DEMO-TITULAR-{index}", tax, jurisdiction, period)
        item = Expected(Candidate(key, DAY, Decimal(balance), requires_filing=not kind.startswith("CCMA"),
                                  medium="QR" if index == 3 else "", credit=Decimal(credit)),
                        cuit, kind, portal_lookup=index in (3, 4))
        if kind == "F2051":
            doc = f"IVA SIMPLE F.2051\nCUIT: {cuit}\nPeríodo: 202611\n" \
                  "Saldo técnico a favor de ARCA $ 0,00\n" \
                  "Saldo de libre disponibilidad a favor del contribuyente del período $ 630,00\n"
        elif kind == "CM03":
            doc = f"CONVENIO MULTILATERAL CM03\nCUIT: {cuit}\nAnticipo: 202611\n" \
                  "Jurisdicciones incluidas Valores Restan Valores Suman Contribuyente A Favor Fisco A Pagar\n" \
                  "TOTALES $ 0,00 $ 270,00 $ 0,00 $ 270,00 $ 0,00 $ 0,00\nTotal a pagar: $ 0,00\n"
        else:
            doc = "EXTRACTO NORMALIZADO FICTICIO CCMA"
        record = dict(schema="AM-HUB-FISCAL-FIXTURE-1", formato=kind, cuit=cuit, periodo=period,
                      regimen=regime, observado=DAY.isoformat(), texto=doc)
        if index <= 2:
            record.update(acuse=f"DEMO-ACUSE-{index}", estado_acuse="aceptado_fixture")
        elif index == 3:
            record.update(componentes=dict(impositivo="500", previsional="600", obra_social="400"), total="1500")
        else:
            record.update(componentes=dict(aporte="1700"), total="1700")
        items.append((item, record))
    return items


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", required=True, type=Path, help="Directorio de trabajo nuevo para fixtures")
    parser.add_argument("--chrome", default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    parser.add_argument("--load-layouts", action="store_true", help="Escribe ejemplos sintéticos XML, CSV y ZIP offline")
    args = parser.parse_args()
    inbox = args.work_dir / "entrada-fixture"
    items = demo()
    if not inbox.exists():
        inbox.mkdir(mode=0o700)
        for index, (_, doc) in enumerate(items):
            (inbox / f"exportacion-demo-{index}.json").write_text(json.dumps(doc), encoding="utf-8")
    with ExitStack() as stack:
        browsers = {}
        for item, _ in items:
            if not item.portal_lookup:
                continue
            candidate = item.candidate
            provision = "recorded" if candidate.key.tax == "MONOTRIBUTO" else "unpaid_without_vep"
            server, _ = stack.enter_context(fixture_portal(candidate, provision=provision))
            browser = FixtureBrowser(server, args.chrome)
            grant = ReadGrant(Channel.PERMITTED_BROWSER, candidate.key, browser.source, DAY)
            browsers[candidate.key] = (browser, (grant,))
        report = prepare_folder(inbox, [item for item, _ in items], args.work_dir / "fiscal-fixture-intake.sqlite3",
                                clock=clock, browser=browsers)
    if args.load_layouts:
        from am_hub_fiscal_loadfiles import (
            cm03, demo_artifacts, demo_retenciones, iva_exentas, iva_retenciones,
            verify_cm03, verify_fixture_destination,
        )
        cm, iva = demo_artifacts()
        xml, _ = cm03(*cm)
        csv, iva_manifest = iva_exentas(*iva)
        ret, ret_manifest = iva_retenciones(*demo_retenciones())
        cm_manifest = verify_cm03(xml, *cm)
        cm_manifest["preflight"] = verify_fixture_destination(
            xml, cm_manifest, dict(cm_manifest["contexto"], modo="SOLO_FIXTURES",
                                   pantalla="Actividades por Jurisdicción")
        )
        artifacts = [
            ("SOLO-FIXTURE-CM03-901.xml", xml, cm_manifest),
            ("SOLO-FIXTURE-IVA-APERTURA.csv", csv, iva_manifest),
            ("SOLO-FIXTURE-IVA-RETENCIONES.csv", ret, ret_manifest),
        ]
        from am_hub_fiscal_import_review import review
        audited=[]
        for route, (record, expected) in zip(("cm03","iva_apertura","iva_retenciones"),
                                             (cm,iva,demo_retenciones())):
            contents, _, statuses=review(route,record,expected)
            if contents != artifacts[len(audited)][1]:
                raise ValueError("El generador y el expediente no coinciden.")
            audited.append(dict(ruta=route,**statuses))
        from am_hub_fiscal_arba_batch import demo_arba_batches, prepare_arba_batch, verify_arba_batch
        for record, expected in demo_arba_batches():
            payload, meta = prepare_arba_batch(record, expected)
            verify_arba_batch(meta["archivo"], payload, record, expected)
            artifacts.append((meta["archivo"], payload, meta))
            audited.append(dict(ruta=meta["layout"], archivo="LISTO_FIXTURE",
                                portal=meta["aceptacion_portal"], presentacion=meta["presentacion"],
                                pago="FUERA_DEL_LOTE", borrador="NO_GENERADO"))
        report["estado_importacion"]=audited
        for name, payload, _ in artifacts:
            path = args.work_dir / name
            try:
                with path.open("xb") as output:
                    output.write(payload)
            except FileExistsError:
                if path.is_symlink() or path.read_bytes() != payload:
                    raise ValueError("Archivo de prueba existente con contenido distinto; no se sobrescribió.")
        report["layouts_fixture"] = [dict(meta, archivo=name) for name, _, meta in artifacts]
    print(json.dumps(report, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
