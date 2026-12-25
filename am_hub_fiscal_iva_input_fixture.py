"""Offline IVA Simple input reconciliation, ordinary domestic A fixture only.

Source layouts: official ARCA Libro IVA Digital developer manual (pages 1,3,
4,6), tables and July 2025 validation manual linked by IVA Simple. This is not
an importer/filing adapter, source authentication, or a real tax determination.
"""
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import csv
import io
import json
import re

from am_hub_fiscal_onboarding import validate_cuit

CENT=Decimal("0.01")
ZERO=Decimal("0.00")
RATES={"0004":Decimal("0.105"),"0005":Decimal("0.21"),"0006":Decimal("0.27"),
       "0008":Decimal("0.05"),"0009":Decimal("0.025")}
LENGTHS={"ventas_cbte":266,"ventas_alicuotas":62,"compras_cbte":325,"compras_alicuotas":84}
ROLES=set(LENGTHS)|{"retenciones","percepciones"}
CONTROL_FIELDS={"ventas_operaciones_neto","ventas_nc_neto","ventas_operaciones_iva","ventas_nc_iva",
                "compras_operaciones_neto","compras_nc_neto","compras_operaciones_iva","compras_nc_iva",
                "retenciones","percepciones"}
BALANCE_FIELDS={"tecnico_anterior","libre_anterior_bruto","libre_ya_utilizado","debito_ajuste_positivo",
                "debito_ajuste_negativo","credito_ajuste_positivo","credito_ajuste_negativo",
                "pagos_a_cuenta","restituciones_deducciones"}


def _require(condition,message="Entrada fuera del subconjunto IVA ordinario de prueba."):
    if not condition:
        raise ValueError(message)


def fixture_pin(value):
    """Deterministic fixture binding, not proof of official source or approval."""
    return sha256(json.dumps(value,sort_keys=True,separators=(",", ":"),ensure_ascii=False).encode()).hexdigest()


def _qty(value):
    _require(type(value) is int and 0<=value<=100_000,"Cantidad de registros inválida.")
    return value


def _money(value):
    _require(isinstance(value,str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,15})\.[0-9]{2}",value),
             "Importe explícito de control ausente o inválido.")
    return Decimal(value)


def _fixed(value):
    _require(re.fullmatch(r"[0-9]{15}",value),"Importe de registro no canónico o negativo.")
    return Decimal(value)/100


def _num(value):
    _require(re.fullmatch(r"[0-9]+",value) and int(value)>0,"Identificador de comprobante inválido.")
    return value


def _cuit20(value):
    _require(re.fullmatch(r"000000000[0-9]{11}",value),"CUIT en campo fijo no reconocido.")
    result=validate_cuit(value[-11:])
    _require(result.startswith("00"),"Solo contraparte ficticia.")
    return result


def _records(raw,width):
    _require(type(raw) is bytes and len(raw)<=10_000_000,"Archivo TXT fuera del límite.")
    if not raw:
        return []
    # ANSI is a single-byte layout; cp1252 permits Argentine accented names.
    # No BOM, tabs, controls or blank records, including mixed line endings.
    _require(not raw.startswith(b"\xef\xbb\xbf"),"BOM no admitido en TXT ANSI.")
    if b"\r\n" in raw:
        _require(b"\r" not in raw.replace(b"\r\n",b"") and b"\n" not in raw.replace(b"\r\n",b""))
        lines=raw.split(b"\r\n")
    else:
        _require(b"\r" not in raw)
        lines=raw.split(b"\n")
    if lines[-1]==b"": lines.pop()
    _require(all(len(line)==width and not any(b<32 or b==127 for b in line) for line in lines),
             "Longitud fija, control o línea vacía no válida.")
    try:
        return [line.decode("cp1252") for line in lines]
    except UnicodeError:
        raise ValueError("Codificación ANSI no admitida.") from None


def _day(raw,period,fmt):
    try: result=datetime.strptime(raw,fmt).date()
    except ValueError: raise ValueError("Fecha de fuente inválida.") from None
    _require(result.strftime(fmt)==raw and result.isoformat()[:7]==period,"Fecha fuera del período exacto.")
    return result


def _header(line,side,period,owner):
    _day(line[:8],period,"%Y%m%d")
    kind,pv,number=line[8:11],_num(line[11:16]),_num(line[16:36])
    _require(kind in {"001","002","003"},"Tipo fuera del piloto factura/ND/NC A.")
    _require(int(number)<=99_999_999,"Numeración fuera del piloto ordinario.")
    if side=="ventas":
        _require(line[36:56]==number,"Rango de comprobantes no admitido.")
        doc,other=line[56:58],_cuit20(line[58:78])
        _require(bool(line[78:108].strip()))
        total=_fixed(line[108:123]); extras=[_fixed(line[n:n+15]) for n in range(123,228,15)]
        _require(line[228:231]=="PES" and line[231:241]=="0001000000","Moneda o cambio no ARS.")
        count=line[241]; op=line[242]; extras.append(_fixed(line[243:258]))
        _require(line[258:266]=="00000000","Vencimiento especial fuera del piloto.")
        computable=None; perception=ZERO
        key=(kind,pv,number)
    else:
        _require(not line[36:52].strip(),"Despacho/importación fuera del piloto.")
        doc,other=line[52:54],_cuit20(line[54:74])
        _require(bool(line[74:104].strip()))
        total=_fixed(line[104:119]); extras=[_fixed(line[n:n+15]) for n in range(119,224,15)]
        _require(line[224:227]=="PES" and line[227:237]=="0001000000","Moneda o cambio no ARS.")
        count=line[237];op=line[238];computable=_fixed(line[239:254]);extras.append(_fixed(line[254:269]))
        _require(line[269:280]=="00000000000" and not line[280:310].strip() and _fixed(line[310:325])==0,
                 "Corredor/comisión fuera del piloto.")
        perception=extras[2]
        key=(kind,pv,number,doc,other)
    _require(doc=="80" and other!=owner,"Contraparte CUIT no válida o misma ficha.")
    _require(count in "12345" and op in {" ","0"},"Alícuota o código especial fuera del piloto.")
    # No fiscal exemption, untaxed/nonintegrating base or unusual receipts.
    _require(extras[0]==0 and extras[1 if side=="compras" else 2]==0,
             "Exento/no gravado fuera del piloto.")
    if side=="ventas":
        _require(extras[1]==0,"Percepción a no categorizados fuera del piloto.")
    return key,int(count),total,sum(extras,ZERO),computable,perception,other


def _aliquot(line,side):
    if side=="ventas":
        key=(line[:3],line[3:8],line[8:28]); start=28
    else:
        key=(line[:3],line[3:8],line[8:28],line[28:30],_cuit20(line[30:50]));start=50
    net,rate,tax=_fixed(line[start:start+15]),line[start+15:start+19],_fixed(line[start+19:start+34])
    _require(rate in RATES and net>0 and tax>0,"Alícuota desconocida/cero fuera del piloto.")
    _require((net*RATES[rate]).quantize(CENT,rounding=ROUND_HALF_UP)==tax,
             "IVA liquidado no coincide con neto/alícuota; revisar redondeo o detalle.")
    return key,rate,net,tax


def _ledger(files,side,period,owner):
    headers=_records(files[side+"_cbte"],LENGTHS[side+"_cbte"])
    lines=_records(files[side+"_alicuotas"],LENGTHS[side+"_alicuotas"])
    sums={part:ZERO for part in ("operaciones_neto","nc_neto","operaciones_iva","nc_iva")}
    seen=set();position=0;invoices={}
    for raw in headers:
        key,count,total,extras,computable,perception,other=_header(raw,side,period,owner)
        _require(key not in seen,"Comprobante repetido o corrección ambigua; no deduplicar automáticamente.")
        seen.add(key); rates=set();net=tax=ZERO
        _require(position+count<=len(lines),"Alícuotas incompletas.")
        for entry in lines[position:position+count]:
            actual,rate,item_net,item_tax=_aliquot(entry,side)
            _require(actual==key and rate not in rates,"Alícuota huérfana, fuera de orden, o repetida.")
            rates.add(rate);net+=item_net;tax+=item_tax
        position+=count
        _require(total==net+tax+extras,"Total de comprobante no concilia con alícuotas y tributos.")
        if side=="compras":
            _require(computable==tax,"Crédito computable distinto del IVA liquidado; revisar prorrateo/deducción.")
            if perception:
                _require(key[0]=="001","Percepción con ND/NC requiere revisión específica.")
            if key[0]=="001":
                invoices[(other,f"{key[1]}-{int(key[2]):08d}")]=perception
        elif key[0]=="001":
            invoices[(other,f"{key[1]}-{int(key[2]):08d}")]=tax
        prefix="nc" if key[0]=="003" else "operaciones"
        sums[prefix+"_neto"]+=net;sums[prefix+"_iva"]+=tax
    _require(position==len(lines),"Alícuota adicional sin cabecera.")
    return {side+"_"+key:value for key,value in sums.items()},invoices,(len(headers),len(lines))


def _deductions(raw,role,period,owner,regimes):
    _require(type(raw) is bytes and len(raw)<=10_000_000)
    if not raw:return ZERO,{},0
    try:
        value=raw.decode("ascii")
        rows=list(csv.reader(io.StringIO(value),delimiter=";",strict=True))
    except (UnicodeError,csv.Error):
        raise ValueError("CSV F2051 no válido.") from None
    seen=set();total=ZERO;invoices={}
    for row in rows:
        if role=="retenciones":
            _require(len(row)==9 and row[0]=="767","Retención fuera del layout/tributo 767.")
            _,regime,agent,intermediate,when,kind,invoice,certificate,amount=row
            _require(re.fullmatch(r"[0-9]{1,16}",certificate) and int(certificate)>0)
            key=(agent,int(certificate))
        else:
            _require(len(row)==7,"Percepción fuera del layout oficial.")
            regime,agent,intermediate,when,kind,invoice,amount=row
            key=(agent,int(regime) if re.fullmatch(r"[0-9]{1,4}",regime) else None,kind,invoice)
        _require(regime in regimes and re.fullmatch(r"[0-9]{1,4}",regime) and not intermediate and kind=="1",
                 "Régimen no revisado, intermediario o tipo especial de comprobante.")
        _require(re.fullmatch(r"[0-9]{11}",agent) and validate_cuit(agent)==agent and agent.startswith("00") and agent!=owner)
        _day(when,period,"%Y-%m-%d")
        # Import schema supports other dates/regimes; first pilot only current
        # period ordinary positive invoice, no automatic prior-period credits.
        _require(re.fullmatch(r"[0-9]{5}-[0-9]{8}",invoice) and int(invoice[:5])>0 and int(invoice[6:])>0)
        _require(key not in seen,"Certificado/percepción duplicado o corrección ambigua.")
        seen.add(key)
        _require(re.fullmatch(r"(?:0|[1-9][0-9]{0,15}),[0-9]{2}",amount),"Importe CSV no canónico.")
        cash=Decimal(amount.replace(",","."));_require(cash>0)
        total+=cash
        invoices[(agent,invoice)]=invoices.get((agent,invoice),ZERO)+cash
    return total,invoices,len(rows)


def estimate_fixture(files,manifest,control,balances,*,observed_on):
    """One declared synthetic scope; return estimate only, never authorizations."""
    _require(type(manifest) is dict and set(manifest)=={"mode","profile","cuit","period","files","no_movement","coverage","control_sha256","balances_sha256"})
    owner=validate_cuit(manifest["cuit"]);period=manifest["period"]
    _require(manifest["mode"]=="SOLO_FIXTURES" and owner.startswith("00") and
             isinstance(manifest["profile"],str) and manifest["profile"].startswith("DEMO-") and
             re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",period) and period>="2025-11","Solo expediente IVA Simple ficticio.")
    _require(type(observed_on) is date and observed_on.isoformat()[:7]>period,"Período aún abierto.")
    _require(manifest["coverage"]=="ordinary_A_ARS_no_prorrateo_no_specials_reviewed_fixture" and
             type(manifest["no_movement"]) is bool,"Falta cobertura explícita del expediente.")
    _require(type(files) is dict and set(files)==ROLES and set(manifest["files"])==ROLES,"Faltan archivos, incluso si están vacíos.")
    for role,raw in files.items():
        pinned=manifest["files"][role]
        _require(type(raw) is bytes and type(pinned) is dict and set(pinned)=={"sha256","records"} and
                 sha256(raw).hexdigest()==pinned["sha256"],"Archivo distinto de revisión.")
        _qty(pinned["records"])
    _require(manifest["control_sha256"]==fixture_pin(control) and manifest["balances_sha256"]==fixture_pin(balances),
             "Controles cambiaron desde revisión.")
    # These synthetic controls bind the owner, tax period and independent
    # observation; fixed-width source records do not identify their own owner.
    for evidence,fields,source in ((control,CONTROL_FIELDS,"DEMO_INDEPENDENT_LEDGER_TOTALS"),
                                 (balances,BALANCE_FIELDS,"DEMO_INDEPENDENT_BALANCES_AND_ADJUSTMENTS")):
        _require(type(evidence) is dict and evidence.get("source")==source and
                 evidence.get("cuit")==owner and evidence.get("period")==period and
                 evidence.get("observed_on")==observed_on.isoformat() and
                 type(evidence.get("amounts")) is dict and set(evidence["amounts"])==fields,
                 "Control independiente ausente, de otro titular/período o incompleto.")
    _require(set(control)=={"source","cuit","period","observed_on","amounts","regimes"} and
             set(balances)=={"source","cuit","period","observed_on","amounts","previous_period","deductions_coverage"},"Campos de control no reconocidos.")
    y,m=map(int,period.split("-"));prev=f"{y-1:04d}-12" if m==1 else f"{y:04d}-{m-1:02d}"
    _require(balances["previous_period"]==prev,"Arrastres no correspondientes al período anterior.")
    _require(balances["deductions_coverage"]=="payments_and_restitutions_disjoint_from_ret_percep_reviewed_fixture",
             "Pagos a cuenta/restituciones sin revisión explícita de no solapamiento.")
    regimes=control["regimes"]
    _require(type(regimes) is list and all(type(r) is str and re.fullmatch(r"[0-9]{1,4}",r) and int(r)>0
             for r in regimes),"Regímenes sin revisión explícita.")
    _require(len({int(r) for r in regimes})==len(regimes),"Regímenes numéricos duplicados o alias.")
    sales,sale_invoices,sc=_ledger(files,"ventas",period,owner);purchases,perc,pc=_ledger(files,"compras",period,owner)
    r,retention_rows,rc=_deductions(files["retenciones"],"retenciones",period,owner,control["regimes"])
    p,perception_rows,pcnt=_deductions(files["percepciones"],"percepciones",period,owner,control["regimes"])
    observed_counts=dict(ventas_cbte=sc[0],ventas_alicuotas=sc[1],compras_cbte=pc[0],compras_alicuotas=pc[1],retenciones=rc,percepciones=pcnt)
    _require(all(observed_counts[k]==manifest["files"][k]["records"] for k in ROLES),"Cantidad de registros no conciliada.")
    _require(manifest["no_movement"]==(sc[0]==pc[0]==0),"Sin movimiento no coincide con inventario explícito.")
    _require(set(retention_rows)<=set(sale_invoices) and all(amount<=sale_invoices[key]
             for key,amount in retention_rows.items()),"Retención sin factura de venta ordinaria exacta o superior a su IVA; revisar origen.")
    _require(set(perception_rows)<=set(perc) and all(perception_rows.get(key,ZERO)==amount for key,amount in perc.items()),
             "Percepción en compra no conciliada con detalle F2051; no duplicar ni omitir.")
    sums=dict(sales,**purchases,retenciones=r,percepciones=p)
    _require(all(sums[k]==_money(control["amounts"][k]) for k in CONTROL_FIELDS),"Totales independientes no coinciden.")
    carry={k:_money(v) for k,v in balances["amounts"].items()}
    _require(carry["libre_ya_utilizado"]<=carry["libre_anterior_bruto"],"Saldo libre anterior neto inválido.")
    debit=sums["ventas_operaciones_iva"]+sums["compras_nc_iva"]+carry["debito_ajuste_positivo"]-carry["debito_ajuste_negativo"]
    credit=sums["compras_operaciones_iva"]+sums["ventas_nc_iva"]+carry["credito_ajuste_positivo"]-carry["credito_ajuste_negativo"]
    _require(debit>=0 and credit>=0,"Ajustes exceden base de IVA; revisar.")
    technical=debit-credit-carry["tecnico_anterior"]
    free=carry["libre_anterior_bruto"]-carry["libre_ya_utilizado"]
    deductions=r+p+carry["pagos_a_cuenta"]-carry["restituciones_deducciones"]
    _require(deductions>=0,"Deducciones netas negativas fuera del piloto.")
    position=max(technical,ZERO)-free-deductions
    return dict(mode="FIXTURE_ESTIMATE_ONLY",input_revision=fixture_pin(manifest),counts=observed_counts,subtotals=sums,debito=debit,credito=credit,
                tecnico_arca=max(technical,ZERO),tecnico_favor=max(-technical,ZERO),libre_previo_neto=free,
                deducciones_netas=deductions,saldo_pagar=max(position,ZERO),libre_favor=max(-position,ZERO),
                presentacion_allowed=False,import_allowed=False,vep_allowed=False,draft_allowed=False,
                payment_allowed=False,external_actions=0)
