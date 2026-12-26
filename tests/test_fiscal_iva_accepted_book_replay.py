from decimal import Decimal as D
from datetime import date
from io import BytesIO
import unittest
from zipfile import ZipFile
from openpyxl import Workbook
from am_hub_fiscal_iva_accepted_book_replay import (
    accepted_rows, accepted, compare_inventories, csv_cols, fresh_cols, fresh_rows,
    review_accepted_historical, NS, ROLES,
)

OWNER="00000000019"
OTHER="00000000027"
PERIOD="2026-01"


def accepted_csv(side, kind=1, serial=1, fx="1,00", cur="PES", vat="21,03", summary="21,00", name='"DEMO "two" words"', day="2026-01-01"):
    h=csv_cols(side);p="Comprador" if side=="ventas" else "Vendedor"
    row={k:"" for k in h}
    s="-" if kind==3 else ""
    row.update({"Fecha de Emisión":day,"Tipo de Comprobante":str(kind),"Punto de Venta":"1",
                "Número de Comprobante":str(serial),f"Tipo Doc. {p}":"80",f"Nro. Doc. {p}":OTHER,
                f"Denominación {p}":name,"Tipo de Cambio":fx,"Moneda Original":cur,
                "Neto Gravado IVA 21%":s+"100,00","Importe IVA 21%":s+vat,"Total IVA":s+summary})
    if side=="ventas":row["Número de Comprobante Hasta"]=str(serial)
    else:row["Crédito Fiscal Computable"]=s+vat
    return (";".join('"'+k+'"' for k in h)+"\n"+";".join(row[k] for k in h)+"\n").encode("latin1")


def fresh_xlsx(side, *, holder=OWNER, kind=1, serial=1, fx=1, cur="$", vat=21.03, dni=False, cae=10000000000000,day="01/01/2026"):
    h=fresh_cols(side);p="Emisor" if side=="compras" else "Receptor"
    w=Workbook(); s=w.active;s.title="Sheet1"
    s.append(["Mis Comprobantes "+("Recibidos" if side=="compras" else "Emitidos")+" - CUIT "+holder]);s.append(h)
    row={k:None for k in h}
    row.update({"Fecha":day,"Tipo":{1:"1 - Factura A",81:"81 - Tique Factura A"}[kind],"Punto de Venta":1,"Número Desde":serial,"Número Hasta":serial,
                "Cód. Autorización":cae,"Tipo Doc. "+p:"CUIT","Nro. Doc. "+p:int(OTHER),"Denominación "+p:"DEMO","Tipo Cambio":fx,
                "Moneda":cur,"IVA 21%":vat,"Neto Grav. IVA 21%":100,"Total IVA":vat,"Neto Gravado Total":100,"Imp. Total":100+vat})
    if side=="compras":row.update({"Tipo Doc. Receptor":"DNI" if dni else "CUIT","Nro. Doc. Receptor":int(OWNER[2:10]) if dni else int(OWNER)})
    # XLSX can't preserve leading zeros for this synthetic-only ID; use strings
    # to exercise parser shape, never a real tax identity.
    row[f"Nro. Doc. {p}"]=OTHER
    if side=="compras":row["Nro. Doc. Receptor"]=OWNER[2:10] if dni else OWNER
    s.append([row[k] for k in h]); b=BytesIO();w.save(b);return b.getvalue()


def synthetic_archive(period=PERIOD,extra=False,debit="22.03",other="1.00"):
    xml="""<libro_iva xmlns="http://fisca.afip.gob.ar/xml"><info_presentacion><codigo>82010025</codigo><periodo>202601</periodo><secuencia>1</secuencia></info_presentacion>
    <iva_compras><informacion_consolidada><totales_compras><total_computable>21.03</total_computable></totales_compras><totales_compras_mlcf_restituir><total_computable>0.00</total_computable></totales_compras_mlcf_restituir><totales_ajustes_deb_rest_otros><total_liquidado>1.00</total_liquidado></totales_ajustes_deb_rest_otros></informacion_consolidada></iva_compras>
    <iva_ventas><informacion_consolidada><totales_ventas_ri><total_liquidado>21.03</total_liquidado></totales_ventas_ri><totales_ventas_cons_fin_exento_no_alcanzado><total_liquidado>0.00</total_liquidado></totales_ventas_cons_fin_exento_no_alcanzado><totales_ventas_ri_otros_rest_deb_fiscal><total_liquidado>0.00</total_liquidado></totales_ventas_ri_otros_rest_deb_fiscal><totales_ventas_exentos_no_alcanzado_mono_cons_fin_rest_deb_fiscal><total_liquidado>0.00</total_liquidado></totales_ventas_exentos_no_alcanzado_mono_cons_fin_rest_deb_fiscal></informacion_consolidada></iva_ventas>
    <total_debito_fiscal>22.03</total_debito_fiscal><total_credito_fiscal>21.03</total_credito_fiscal></libro_iva>"""
    def archive(text,extra=False):
        b=BytesIO()
        with ZipFile(b,"w") as z:
            z.writestr("libro_iva.xml",text)
            z.writestr("liva_export.xsd","synthetic placeholder")
            z.writestr("comprobantes_compras.csv",accepted_csv("compras",day=period+"-01"))
            z.writestr("comprobantes_ventas.csv",accepted_csv("ventas",day=period+"-01"))
            if extra:z.writestr("extra.csv","unrecognized file")
        return b.getvalue()
    return archive(xml.replace("202601",period.replace("-","")).replace("22.03",debit).replace("1.00</total_liquidado>",other+"</total_liquidado>"),extra)


class AcceptedReplayTests(unittest.TestCase):
    def test_component_not_rounded_summary_and_unescaped_name(self):
        result=accepted_rows(accepted_csv("compras"),"compras",PERIOD)
        self.assertEqual(next(iter(result.values()))[3],D("21.03"))

    def test_unescaped_semicolon_not_guessed(self):
        with self.assertRaises(ValueError):
            accepted_rows(accepted_csv("compras",name='"DEMO;SHIFT"'),"compras",PERIOD)

    def test_bad_component_pair_held(self):
        raw=accepted_csv("compras").replace(b"100,00;21,03",b";21,03")
        self.assertNotEqual(raw,accepted_csv("compras"))
        with self.assertRaises(ValueError):accepted_rows(raw,"compras",PERIOD)

    def test_fx_already_ars_and_unmatched_remains_separate(self):
        a=accepted_rows(accepted_csv("compras",vat="2103,00",summary="2100,00",fx="100,00",cur="DOL"),"compras",PERIOD)
        f,_=fresh_rows(fresh_xlsx("compras",fx=100,cur="USD"),"compras",OWNER,PERIOD)
        # The fixture's accepted net also needs ARS conversion, unlike raw MC.
        k=next(iter(a)); v=a[k]; parts=list(v[2]);parts[7]=D("10000.00");a[k]=(v[0],v[1],tuple(parts),v[3])
        r=compare_inventories(a,f);self.assertEqual(r["exact_FX"],1)
        f={(*k[:3],2,k[4]):next(iter(f.values()))}
        r=compare_inventories(a,f);self.assertEqual((r["accepted_only"],r["fresh_only"],r["identity_matches"]),(1,1,0))

    def test_dni_not_owner_verified_and_ticket_specific_missing_cae(self):
        a=accepted_rows(accepted_csv("compras",kind=81),"compras",PERIOD)
        f,holds=fresh_rows(fresh_xlsx("compras",kind=81,dni=True,cae=None),"compras",OWNER,PERIOD)
        self.assertEqual(holds,1)
        self.assertEqual(compare_inventories(a,f)["components_or_owner_hold"],1)
        with self.assertRaises(ValueError):fresh_rows(fresh_xlsx("compras",cae=None),"compras",OWNER,PERIOD)

    def test_original_zip_totals_and_extra_member_hold(self):
        _,_,r=accepted(synthetic_archive(),PERIOD)
        self.assertEqual((r["debit"],r["credit"]),(D("22.03"),D("21.03")))
        with self.assertRaises(ValueError):accepted(synthetic_archive(debit="22.00"),PERIOD)
        with self.assertRaises(ValueError):accepted(synthetic_archive(extra=True),PERIOD)
    def test_scope_bad_pin_holds_no_actions(self):
        r=review_accepted_historical(files={x:b'x' for x in ROLES},pins={x:"0"*64 for x in ROLES},reviewed_owner=OWNER,period=PERIOD,reference="12345678",observed_on=date(2026,2,1))
        self.assertEqual(r["calculation"],"HOLD")
        self.assertEqual(r["external_actions"],0)
        self.assertFalse(r["presentacion_allowed"])


if __name__=="__main__":
    unittest.main()


def test_supervised_packet_and_cli_use_same_private_scope(tmp_path,monkeypatch,capsys):
    from hashlib import sha256
    import io
    import json
    import sys
    from types import SimpleNamespace
    from am_hub_fiscal_iva_accepted_book_replay import FORMAT,review_accepted_packet
    from am_hub_fiscal_card_schedule import demo_config
    from am_hub_fiscal_supervised_intake import select_case,decode_scope
    from test_fiscal_iva_historical_replay import pdf
    from test_fiscal_iva_local_check import DDJJ,ACK
    from test_fiscal_iva_deduction_replay import xlsx,row
    from scripts.fiscal_supervised_intake import main

    demo=demo_config()
    period="2026-11"
    selected=dict(client=demo["client_id"],profile=demo["profile_id"],cuit=OWNER,
                  card=demo["card_ids"][0],period=period,route=("IVA","NACIONAL"),
                  reference="9999999990",sequence="original",clients=demo["clients"],profiles=demo["profiles"],cards=demo["cards"])
    case=select_case(**selected,fixture=True)
    scope=json.dumps(dict(selected,reviewed_agenda_revision=case.agenda_revision)).encode()
    # Real validator with an explicit test-only fixture substitution; not a
    # CLI bypass, no fixture flag available in production.
    monkeypatch.setattr("am_hub_fiscal_supervised_intake.decode_scope",lambda raw:decode_scope(raw,fixture=True))
    md5="a"*32
    detail=DDJJ.split("  Saldo técnico")[0]+f"""
 F.2051 V.100 {md5}
 Total del débito fiscal del período $ 31,03
 Total del crédito fiscal del período $ 21,03
 Saldo técnico a favor del contribuyente del período anterior $ 0,00
 Saldo técnico a favor de ARCA $ 10,00
 Saldo técnico a favor de ARCA $ 10,00
 Saldo a favor de libre disponibilidad del período anterior neto de usos $ 0,00
 Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ 2,00
 Saldo de impuesto a favor de ARCA $ 8,00
"""
    receipt=ACK+f"Verificador de integridad (algorítmo MD5)\n[{md5}]\n"
    data=dict(accepted_book=synthetic_archive(period,debit="31.03",other="10.00"),
              fresh_purchases=fresh_xlsx("compras",day="01/11/2026"),
              fresh_sales=fresh_xlsx("ventas",day="01/11/2026"),
              perceptions=xlsx([row("1",2,**{"Fecha Ret./Perc.":"01/11/2026","Fecha Comprobante":"01/11/2026","Fecha Ingreso":"02/11/2026"})]),
              ddjj=pdf(detail),acuse=pdf(receipt))
    private_dir=tmp_path/"case";source_dir=tmp_path/"sources"
    private_dir.mkdir(mode=0o700);source_dir.mkdir(mode=0o700)
    scope_path=private_dir/"alcance.json";scope_path.write_bytes(scope);scope_path.chmod(0o600)
    ext=dict(accepted_book=".zip",fresh_purchases=".xlsx",fresh_sales=".xlsx",perceptions=".xlsx",ddjj=".pdf",acuse=".pdf")
    manifest=dict(format=FORMAT,period=period,observed_on="2026-12-16",scope_sha256=sha256(scope).hexdigest(),files={})
    for role,raw in data.items():
        f=(private_dir if role in ("ddjj","acuse") else source_dir)/(role+ext[role])
        f.write_bytes(raw);f.chmod(0o600);manifest["files"][role]=dict(name=f.name,sha256=sha256(raw).hexdigest())
    before={f.name:sha256(f.read_bytes()).hexdigest() for d in (private_dir,source_dir) for f in d.iterdir()}
    raw=json.dumps(manifest).encode()
    r=review_accepted_packet(private_dir,source_dir,raw)
    assert r["filed_pair_match"] and r["file_integrity"]=="pinned_match" and r["scope"]=="archived_projection_only",r
    assert r["reported_payable"]==D("8.00") and r["perception_total"]==D("2.00")
    assert r["purchase_comparison"]["exact_ARS"]==r["sales_comparison"]["exact_ARS"]==1
    assert r["calculation"]=="HOLD" and r["external_actions"]==0 and r["presentacion_allowed"] is False
    args=["fiscal_supervised_intake","--private-dir",str(private_dir),"--iva-accepted-historical-replay","--replay-source-dir",str(source_dir)]
    monkeypatch.setattr(sys,"argv",args);monkeypatch.setattr(sys,"stdin",SimpleNamespace(buffer=io.BytesIO(raw)))
    main()
    out=capsys.readouterr().out
    assert json.loads(out)["reported_payable"]=="8.00"
    assert all(x not in out for x in (OWNER,"9999999990",md5,str(private_dir),manifest["scope_sha256"]))
    assert before=={f.name:sha256(f.read_bytes()).hexdigest() for d in (private_dir,source_dir) for f in d.iterdir()}
    mutations=[dict(manifest,scope_sha256="0"*64),dict(manifest,format="AMHUB-IVA-HISTORICAL-REPLAY-1"),
               dict(manifest,period="2026-10"),dict(manifest,files=dict(manifest["files"],accepted_book=dict(name="../book.zip",sha256="0"*64)))]
    for m in mutations:
        r=review_accepted_packet(private_dir,source_dir,json.dumps(m).encode())
        assert r["calculation"]=="HOLD" and r["disposition"]=="source_or_scope_unverified" and "filed_pair_match" not in r
    # Private metadata protection and unchanged capture pins remain mandatory.
    (source_dir/"accepted_book.zip").chmod(0o644)
    assert review_accepted_packet(private_dir,source_dir,raw)["stage"]=="private_files"
    (source_dir/"accepted_book.zip").chmod(0o600)
    import pytest
    monkeypatch.setattr(sys,"argv",args+["--iva-historical-replay"])
    monkeypatch.setattr(sys,"stdin",SimpleNamespace(buffer=io.BytesIO(raw)))
    with pytest.raises(SystemExit) as e:main()
    assert e.value.code==2
