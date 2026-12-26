"""Additional synthetic-only accepted-book regression; no real source data."""
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from am_hub_fiscal_iva_accepted_book_replay import csv_cols, fresh_cols, review_accepted_historical, accepted
from test_fiscal_iva_accepted_book_replay import OWNER, OTHER
from test_fiscal_iva_historical_replay import pdf
from test_fiscal_iva_local_check import DDJJ, ACK
from test_fiscal_iva_deduction_replay import xlsx, row

PERIOD="2026-11"
OBSERVED=date(2026,12,16)
REFERENCE="9999999990"
# Invented amounts and document IDs. Counts stress the parser's inventory
# rather than reusing any taxpayer's actual transactions.
def items():
    sales=[(1,21.03)]*120+[(6,10.53)]*5+[(3,4.21)]*5
    purchases=[(1,21.05)]*50+[(81,10.05)]*2+[(3,5.01)]*2+[(6,0),(11,0)]
    return purchases,sales


def dec(n):return D(str(n)).quantize(D(".01"))

def as_csv(n):return str(dec(n)).replace(".",",")

def net(v):return (dec(v)/D(".21")).quantize(D(".01"),rounding=ROUND_HALF_UP)


def accepted_csv(side,rows):
    h=csv_cols(side);party="Comprador" if side=="ventas" else "Vendedor"
    lines=[";".join('"'+k+'"' for k in h)]
    for serial,(kind,vat) in enumerate(rows,1):
        sign=-1 if kind==3 else 1
        data={k:"" for k in h}
        data.update({"Fecha de Emisión":"2026-11-01","Tipo de Comprobante":str(kind),"Punto de Venta":"1",
                     "Número de Comprobante":str(serial),f"Tipo Doc. {party}":"80",f"Nro. Doc. {party}":OTHER,
                     f"Denominación {party}":'"SYNTHETIC DEMO"',"Tipo de Cambio":"1,00","Moneda Original":"PES",
                     "Neto Gravado IVA 21%":as_csv(sign*net(vat)),"Importe IVA 21%":as_csv(sign*dec(vat)),
                     # Deliberately rounded display value never used as CF/DF.
                     "Total IVA":as_csv(sign*dec(vat).quantize(D(".1"),rounding=ROUND_HALF_UP))})
        if side=="ventas":data["Número de Comprobante Hasta"]=str(serial)
        else:data["Crédito Fiscal Computable"]=as_csv(sign*dec(vat))
        lines.append(";".join(data[k] for k in h))
    return ("\n".join(lines)+"\n").encode("latin1")


def fresh_xlsx(side,rows,*,blank_until=False,foreign_layout=False):
    headers=fresh_cols(side);p="Emisor" if side=="compras" else "Receptor"
    titles={1:"Factura A",2:"Nota de Débito A",3:"Nota de Crédito A",6:"Factura B",11:"Factura C",81:"Tique Factura A"}
    w=Workbook();s=w.active;s.title="Sheet1"
    label="Recibidos" if side=="compras" else "Emitidos"
    prefix="Comprobantes de Compras" if foreign_layout else "Mis Comprobantes "+label
    s.append([prefix+" - CUIT "+OWNER]);s.append(headers)
    for serial,(kind,vat) in enumerate(rows,1):
        data={k:None for k in headers}
        data.update({"Fecha":"01/11/2026","Tipo":f"{kind} - {titles[kind]}","Punto de Venta":1,
                     "Número Desde":serial,"Número Hasta":None if blank_until else serial,
                     "Cód. Autorización":None if kind==81 else 10000000000000+serial,
                     f"Tipo Doc. {p}":"CUIT",f"Nro. Doc. {p}":OTHER,f"Denominación {p}":"SYNTHETIC DEMO",
                     "Tipo Cambio":1,"Moneda":"$","IVA 21%":float(dec(vat)),"Neto Grav. IVA 21%":float(net(vat)),
                     "Neto Gravado Total":float(net(vat)),"Total IVA":float(dec(vat)),"Imp. Total":float(net(vat)+dec(vat))})
        if side=="compras":data.update({"Tipo Doc. Receptor":"CUIT","Nro. Doc. Receptor":OWNER})
        s.append([data[k] for k in headers])
    b=BytesIO();w.save(b);return b.getvalue()


def archive(purchases,sales):
    # Independent, fixed expected accounting arithmetic:
    # Sales ordinary 120*21.03 + 5*10.53 = 2576.25
    # Purchases ordinary 50*21.05 + 2*10.05 = 1072.60
    # Purchase NC restitution 2*5.01 = 10.02; sales NC restitution 5*4.21=21.05.
    xml="""<libro_iva xmlns="http://fisca.afip.gob.ar/xml"><info_presentacion><codigo>82010025</codigo><periodo>202611</periodo><secuencia>1</secuencia></info_presentacion>
    <iva_compras><informacion_consolidada><totales_compras><total_computable>1072.60</total_computable></totales_compras><totales_compras_mlcf_restituir><total_computable>10.02</total_computable></totales_compras_mlcf_restituir><totales_ajustes_deb_rest_otros><total_liquidado>7.25</total_liquidado></totales_ajustes_deb_rest_otros></informacion_consolidada></iva_compras>
    <iva_ventas><informacion_consolidada><totales_ventas_ri><total_liquidado>2523.60</total_liquidado></totales_ventas_ri><totales_ventas_cons_fin_exento_no_alcanzado><total_liquidado>52.65</total_liquidado></totales_ventas_cons_fin_exento_no_alcanzado><totales_ventas_ri_otros_rest_deb_fiscal><total_liquidado>21.05</total_liquidado></totales_ventas_ri_otros_rest_deb_fiscal><totales_ventas_exentos_no_alcanzado_mono_cons_fin_rest_deb_fiscal><total_liquidado>0.00</total_liquidado></totales_ventas_exentos_no_alcanzado_mono_cons_fin_rest_deb_fiscal></informacion_consolidada></iva_ventas>
    <total_debito_fiscal>2593.52</total_debito_fiscal><total_credito_fiscal>1093.65</total_credito_fiscal></libro_iva>"""
    b=BytesIO()
    with ZipFile(b,"w") as z:
        z.writestr("libro_iva.xml",xml)
        z.writestr("liva_export.xsd","synthetic placeholder")
        z.writestr("comprobantes_compras.csv",accepted_csv("compras",purchases))
        z.writestr("comprobantes_ventas.csv",accepted_csv("ventas",sales))
    return b.getvalue()


def files():
    p,s=items()
    md5="b"*32
    ddjj=DDJJ.split("  Saldo técnico")[0]+f"""
 F.2051 V.100 {md5}
 Total del débito fiscal del período $ 2.593,52
 Total del crédito fiscal del período $ 1.093,65
 Saldo técnico a favor del contribuyente del período anterior $ 0,00
 Saldo técnico a favor de ARCA $ 1.499,87
 Saldo técnico a favor de ARCA $ 1.499,87
 Saldo a favor de libre disponibilidad del período anterior neto de usos $ 0,00
 Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ 2,50
 Saldo de impuesto a favor de ARCA $ 1.497,37
"""
    receipt=ACK+f"Verificador de integridad (algorítmo MD5)\n[{md5}]\n"
    return dict(accepted_book=archive(p,s),fresh_purchases=fresh_xlsx("compras",p),
                fresh_sales=fresh_xlsx("ventas",s),
                perceptions=xlsx([row("1",2.50,**{"Fecha Ret./Perc.":"01/11/2026","Fecha Comprobante":"01/11/2026","Fecha Ingreso":"02/11/2026"})]),
                ddjj=pdf(ddjj),acuse=pdf(receipt))


def run(f):
    r=review_accepted_historical(files=f,pins={k:sha256(v).hexdigest() for k,v in f.items()},
                                 reviewed_owner=OWNER,period=PERIOD,reference=REFERENCE,observed_on=OBSERVED)
    assert r["calculation"]=="HOLD" and r["external_actions"]==0
    assert not any(v for k,v in r.items() if k.endswith("_allowed"))
    assert OWNER not in str(r) and OTHER not in str(r) and REFERENCE not in str(r)
    return r


def test_mixed_supported_inventory_restores_both_sides_without_cross_netting():
    r=run(files())
    assert r["filed_pair_match"] is True
    assert r["purchase_comparison"]["exact_ARS"]==56
    assert r["sales_comparison"]["exact_ARS"]==130
    assert r["purchase_credit_treatment"]=={"full_positive":52,"full_negative":2,"zero":2,"partial":0}
    assert r["bridge"]=={k:D(v) for k,v in dict(sales_debit="2576.25",purchase_restitution="10.02",
        other_debit="7.25",purchase_credit="1072.60",sales_restitution="21.05",debit="2593.52",credit="1093.65").items()}
    assert r["perception_total"]==D("2.50") and r["reported_payable"]==D("1497.37")


@pytest.mark.parametrize("stage,mutation",[
    ("accepted_zip","debit_note_unsupported_in_accepted_zip"),
    ("fresh_purchases","debit_note_unsupported_in_fresh_layout"),
    ("fresh_purchases","number_until_blank"),
    ("fresh_purchases","foreign_title_and_number_until_blank"),
])
def test_unsupported_invoice_or_layout_is_held_not_relabelled(stage,mutation):
    data=files();p,s=items()
    if mutation.startswith("debit_note"):
        # Synthetic unsupported type, no remapping to invoice A.
        p[0]=(2,p[0][1])
        if "accepted_zip" in mutation:data["accepted_book"]=archive(p,s)
        else:data["fresh_purchases"]=fresh_xlsx("compras",p)
    else:
        data["fresh_purchases"]=fresh_xlsx("compras",p,blank_until=True,foreign_layout=mutation.startswith("foreign"))
    r=run(data)
    assert r["disposition"]=="source_or_scope_unverified" and r["stage"]==stage
    assert "bridge" not in r and "reported_payable" not in r
    hint=r["source_format_hint"]
    if mutation.startswith("debit_note"):
        assert "unsupported_document_type" in hint["holds"]
        assert hint["layout"] in {"accepted_liva_zip_layout_candidate","mis_comprobantes_xlsx_layout_candidate"}
    elif mutation=="number_until_blank":
        assert hint["holds"]==["missing_required_document_range"]
    else:
        assert hint["layout"]=="unrecognized_or_unverified"


def test_other_observed_book_xlsx_shape_not_ingested_as_fresh():
    from test_fiscal_iva_documentary_replay import book
    f=files()
    f["fresh_purchases"]=book("compras",[(1,1,"ARS",1,100,21)])
    r=run(f)
    assert r["stage"]=="fresh_purchases" and "bridge" not in r
    assert r["source_format_hint"]["layout"]=="f2083_book_xlsx_layout_candidate"
    assert "not_fresh_mis_comprobantes_xlsx" in r["source_format_hint"]["holds"]


def test_other_csv_zip_shape_not_ingested_as_fresh():
    from test_fiscal_iva_documentary_replay import raw
    f=files()
    f["fresh_sales"]=raw("ventas",[(1,1,"ARS",1,100,21)])
    r=run(f)
    assert r["stage"]=="fresh_sales" and "bridge" not in r
    assert r["source_format_hint"]["layout"]=="mis_comprobantes_csv_zip_layout_candidate"
    assert "not_fresh_mis_comprobantes_xlsx" in r["source_format_hint"]["holds"]


def test_no_format_probe_before_source_pin_and_filed_pair():
    f=files();pins={k:sha256(v).hexdigest() for k,v in f.items()}
    f["accepted_book"]=b"cannot inspect unpinned file"
    r=review_accepted_historical(files=f,pins=pins,reviewed_owner=OWNER,period=PERIOD,reference=REFERENCE,observed_on=OBSERVED)
    assert r["stage"]=="scope_pins" and "source_format_hint" not in r
    f=files()
    r=review_accepted_historical(files=f,pins={k:sha256(v).hexdigest() for k,v in f.items()},reviewed_owner=OWNER,period=PERIOD,
                                 reference="12345678",observed_on=OBSERVED)
    assert r["stage"]=="filed_pair" and "source_format_hint" not in r


def test_caller_dict_mutation_after_pinning_cannot_replace_source(monkeypatch):
    import am_hub_fiscal_iva_accepted_book_replay as adapter
    f=files();pins={k:sha256(v).hexdigest() for k,v in f.items()}
    original=adapter.compare
    def mutate_after_pins(*args,**kwargs):
        f["fresh_sales"]=b"UNREVIEWED_SOURCE"
        pins["fresh_sales"]=sha256(f["fresh_sales"]).hexdigest()
        return original(*args,**kwargs)
    monkeypatch.setattr(adapter,"compare",mutate_after_pins)
    r=adapter.review_accepted_historical(files=f,pins=pins,reviewed_owner=OWNER,period=PERIOD,
                                          reference=REFERENCE,observed_on=OBSERVED)
    assert r["filed_pair_match"] and r["sales_comparison"]["exact_ARS"]==130
    assert r["calculation"]=="HOLD" and r["external_actions"]==0
    assert "UNREVIEWED_SOURCE" not in str(r)


def test_diagnostic_failure_cannot_throw_or_log_sensitive_exception(monkeypatch):
    import am_hub_fiscal_iva_source_hints as hints
    f=files()
    f["fresh_purchases"]=b"malformed reviewed export"
    def fail(*args,**kwargs):
        raise ValueError("SYNTHETIC_PRIVATE_EXCEPTION")
    monkeypatch.setattr(hints,"historical_source_hint",fail)
    r=run(f)
    assert r["stage"]=="fresh_purchases" and r["disposition"]=="source_or_scope_unverified"
    assert r["source_format_hint"]=={"layout":"unrecognized_or_unverified","holds":["review_original_capture_and_exact_format"]}
    assert "bridge" not in r and "SYNTHETIC_PRIVATE_EXCEPTION" not in str(r)
