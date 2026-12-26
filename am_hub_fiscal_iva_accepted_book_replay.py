"""Historical only: original accepted LIVA archive and original MC XLSX.

No caller privilege, active eligibility, filing, import, claim or payment inferred.
Only the explicitly reviewed archived owner, original transaction and byte pins
bind the context. The accepted archive XML does not identify its owner.
"""
import csv
from datetime import date, datetime
from zoneinfo import ZoneInfo
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO, StringIO
import re
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from openpyxl import load_workbook
from pypdf import PdfReader

from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope
from am_hub_fiscal_iva_local_check import compare,field,normalized
from am_hub_fiscal_iva_deduction_replay import source_perception_inventory

LIMIT = 10 * 1024 * 1024
ZERO = Decimal(0)
CENT = Decimal(".01")
RATES = ("2,5%", "5%", "10,5%", "21%", "27%")
TYPES = {1: "Factura A", 3: "Nota de Crédito A", 6: "Factura B", 11: "Factura C",
         63: "Liquidaciónes A", 64: "Liquidaciónes B", 81: "Tique Factura A"}
MEMBERS = {"libro_iva.xml", "liva_export.xsd", "comprobantes_compras.csv", "comprobantes_ventas.csv"}
NS = "{http://fisca.afip.gob.ar/xml}"
ROLES = {"accepted_book", "fresh_purchases", "fresh_sales", "perceptions", "ddjj", "acuse"}
FORMAT = "AMHUB-IVA-ACCEPTED-HISTORICAL-1"
MAX_MANIFEST = 65536


def _held():
    return dict(mode="ACCEPTED_LIVA_HISTORICAL_ONLY",calculation="HOLD",presentacion_allowed=False,
                import_allowed=False,vep_allowed=False,draft_allowed=False,payment_allowed=False,external_actions=0)


def need(condition):
    if not condition:
        raise ValueError("observed_layout_or_scope")


def amount(value, places=2):
    if value is None or value == "":
        return ZERO
    if isinstance(value, str):
        need(re.fullmatch(r"-?(?:0|[1-9][0-9]{0,15})(?:,[0-9]{1,6})?", value) is not None)
        value = value.replace(",", ".")
    else:
        need(type(value) in (int, float))
    result = Decimal(str(value))
    need(result.is_finite() and result == result.quantize(Decimal(1).scaleb(-places)))
    return result


def number(value, digits=8):
    need(type(value) in (int, str) and re.fullmatch(r"[0-9]{1," + str(digits) + "}", str(value)) is not None)
    return int(value)


def pdf(raw):
    need(raw.startswith(b"%PDF-"))
    x = PdfReader(BytesIO(raw))
    need(not x.is_encrypted and 1 <= len(x.pages) <= 8)
    return "\n".join(page.extract_text(extraction_mode="layout") or "" for page in x.pages)


def _declared(raw):
    text=normalized(pdf(raw))
    labels={"debito":"total del debito fiscal del periodo","credito":"total del credito fiscal del periodo",
            "deducciones":"total de retenciones, percepciones y pagos a cuenta neto de restituciones",
            "saldo_pagar":"saldo de impuesto a favor de arca"}
    return {k:Decimal(field(r"^[ \t]*"+v+r"[ \t]*\$[ \t]*([0-9.]+,[0-9]{2})[ \t]*$",text).replace(".","").replace(",",".")) for k,v in labels.items()}


def csv_cols(side):
    first = ["Fecha de Emisión", "Tipo de Comprobante", "Punto de Venta", "Número de Comprobante"]
    first += (["Número de Comprobante Hasta"] if side=="ventas" else [])
    party = "Comprador" if side=="ventas" else "Vendedor"
    first += [f"Tipo Doc. {party}", f"Nro. Doc. {party}", f"Denominación {party}"]
    if side=="ventas": first += ["Fecha de Vencimiento del Pago"]
    first += ["Importe Total", "Moneda Original", "Tipo de Cambio", "Importe No Gravado", "Importe Exento"]
    if side=="compras": first += ["Crédito Fiscal Computable"]
    first += ["Importe de Per. o Pagos a Cta. de Otros Imp. Nac.", "Importe de Percepciones de Ingresos Brutos", "Importe de Impuestos Municipales",
              "Percepción a No Categorizados" if side=="ventas" else "Importe de Percepciones o Pagos a Cuenta de IVA",
              "Importe de Impuestos Internos", "Importe Otros Tributos", "Neto Gravado IVA 0%"]
    return first + [c for rate in RATES for c in ("Neto Gravado IVA "+rate, "Importe IVA "+rate)] + ["Total Neto Gravado", "Total IVA"]


def fresh_cols(side):
    head = ["Fecha", "Tipo", "Punto de Venta", "Número Desde", "Número Hasta", "Cód. Autorización"]
    party = "Emisor" if side=="compras" else "Receptor"
    head += [f"Tipo Doc. {party}", f"Nro. Doc. {party}", f"Denominación {party}"]
    if side=="compras": head += ["Tipo Doc. Receptor", "Nro. Doc. Receptor"]
    return head + ["Tipo Cambio", "Moneda", "Neto Grav. IVA 0%"] + [c for rate in RATES for c in ("IVA "+rate,"Neto Grav. IVA "+rate)] + ["Neto Gravado Total","Neto No Gravado","Op. Exentas","Otros Tributos","Total IVA","Imp. Total"]


def key(day, kind, pv, serial, holder, period):
    need(day[:7]==period and date.fromisoformat(day).isoformat()==day and kind in TYPES)
    return day, kind, number(pv,5), number(serial), validate_cuit(str(holder))


def rate_amounts(row, fresh, fx, sign):
    vals=[]
    for rate in RATES:
        a,b=(row["IVA "+rate],row["Neto Grav. IVA "+rate]) if fresh else (row["Importe IVA "+rate],row["Neto Gravado IVA "+rate])
        need((a in ("",None))==(b in ("",None)))
        for v in (a,b):
            n=amount(v)
            if fresh: need(n>=0)
            else: need(n*sign>=0)
            vals.append((n*fx*sign if fresh else n).quantize(CENT, rounding=ROUND_HALF_UP))
    return tuple(vals)


def accepted_rows(raw, side, period):
    # Observed official export includes an unescaped quote inside one party
    # name. Names are not accounting identifiers. Require exact line width,
    # no embedded delimiters/newlines, exact quotes around the party field,
    # and normal quoting elsewhere; reject instead of guessing column shifts.
    lines=raw.decode("latin1").splitlines()
    cols=csv_cols(side);need(next(csv.reader([lines[0]],delimiter=";",strict=True))==cols)
    out={}
    party="Vendedor" if side=="compras" else "Comprador"
    party_at=cols.index(f"Denominación {party}")
    for line in lines[1:]:
        values=line.split(";")
        need(len(values)==len(cols) and len(out)<20000)
        for i,v in enumerate(values):
            if i==party_at:
                need(v.startswith('"') and v.endswith('"'))
                values[i]=v[1:-1]
            elif '"' in v:
                need(v.startswith('"') and v.endswith('"') and v.count('"')==2)
                values[i]=v[1:-1]
        row=dict(zip(cols,values))
        need(row[f"Tipo Doc. {party}"]=="80")
        k=key(row["Fecha de Emisión"],number(row["Tipo de Comprobante"],3),row["Punto de Venta"],row["Número de Comprobante"],row[f"Nro. Doc. {party}"],period)
        need(k not in out)
        if side=="ventas": need(number(row["Número de Comprobante Hasta"])==k[3])
        fx=amount(row["Tipo de Cambio"],6)
        cur=row["Moneda Original"]
        need((cur=="PES" and fx==1) or (cur=="DOL" and fx>0))
        sign=-1 if k[1]==3 else 1
        parts=rate_amounts(row,False,Decimal(1),sign)
        vat=sum(parts[::2],ZERO)
        # Export components already expressed in ARS, even if Moneda Original=DOL.
        if side=="compras": need(row["Crédito Fiscal Computable"]!="")
        cf=amount(row["Crédito Fiscal Computable"]) if side=="compras" else vat
        need(cf*sign>=0 and abs(cf)<=abs(vat))
        out[k]=(cur,fx,parts,cf)
    need(out)
    return out


def fresh_rows(raw, side, owner, period):
    cols=fresh_cols(side)
    n=inspect_xlsx_envelope(raw,width=len(cols),max_rows=20002,max_bytes=LIMIT,max_unpacked=25*LIMIT,allow_missing_dimension=True,allowed_merge=f"A1:{'AD' if side=='compras' else 'AB'}1",allow_missing_merge=True)
    wb=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    try:
        need(wb.sheetnames==["Sheet1"] and wb.active.sheet_state=="visible")
        s=wb.active; s.reset_dimensions()
        def read(row):
            need(not any(c.data_type in ("f","e") for c in row))
            return tuple(c.value for c in row)
        rows=map(read,s.iter_rows())
        title=next(rows); label="Recibidos" if side=="compras" else "Emitidos"
        need(title[0]==f"Mis Comprobantes {label} - CUIT {owner}" and all(v is None for v in title[1:]))
        need(next(rows)==tuple(cols));out={};holds=0
        for values in rows:
            need(len(values)==len(cols))
            row=dict(zip(cols,values));party="Emisor" if side=="compras" else "Receptor"
            need(row[f"Tipo Doc. {party}"]=="CUIT")
            typ=row["Tipo"];need(typ in [f"{k} - {v}" for k,v in TYPES.items()])
            day=datetime.strptime(row["Fecha"],"%d/%m/%Y").date()
            need(day.strftime("%d/%m/%Y")==row["Fecha"])
            k=key(day.isoformat(),int(typ.split(" - ")[0]),row["Punto de Venta"],row["Número Desde"],row[f"Nro. Doc. {party}"],period)
            need(k not in out and number(row["Número Hasta"])==k[3])
            need((k[1]==81 and row["Cód. Autorización"] is None) or number(row["Cód. Autorización"],14)>0)
            if side=="compras":
                relation=(row["Tipo Doc. Receptor"],str(row["Nro. Doc. Receptor"]))
                if relation==("DNI",owner[2:10]):holds+=1;owner_ok=False
                else:need(relation==("CUIT",owner));owner_ok=True
            else:owner_ok=True
            fx=amount(row["Tipo Cambio"],6);cur=row["Moneda"]
            need((cur=="$" and fx==1) or (cur=="USD" and fx>0))
            sign=-1 if k[1]==3 else 1
            parts=rate_amounts(row,True,fx,sign)
            need(sum((amount(row["IVA "+rate]) for rate in RATES),ZERO)==amount(row["Total IVA"]))
            out[k]=("PES" if cur=="$" else "DOL",fx,parts,owner_ok)
        need(len(out)==n-2 and out)
        return out,holds
    finally:wb.close()


def xml_amount(root,path):
    matches=root.findall("/".join(NS+x for x in path.split("/")))
    need(len(matches)==1 and len(matches[0])==0)
    text=matches[0].text;need(re.fullmatch(r"[0-9]{1,16}\.[0-9]{2}",text or "") is not None)
    return Decimal(text)


def accepted(raw,period):
    with ZipFile(BytesIO(raw)) as z:
        members=z.infolist()
        need(len(members)==len(MEMBERS) and {m.filename for m in members}==MEMBERS and all(not m.flag_bits&1 and not m.is_dir() for m in members))
        need(sum(m.file_size for m in members)<=25*LIMIT)
        data=z.read("libro_iva.xml")
        need(not re.search(br"<!\s*(?:DOCTYPE|ENTITY)",data,re.I))
        root=ET.fromstring(data); need(root.tag==NS+"libro_iva")
        info=root.findall(NS+"info_presentacion");need(len(info)==1)
        need([x.tag for x in info[0]]==[NS+"codigo",NS+"periodo",NS+"secuencia"])
        need(info[0][0].text=="82010025" and info[0][1].text==period.replace("-","") and info[0][2].text=="1")
        p=accepted_rows(z.read("comprobantes_compras.csv"),"compras",period)
        s=accepted_rows(z.read("comprobantes_ventas.csv"),"ventas",period)
    def totals(inv):
        return sum(v[3] for k,v in inv.items() if k[1]!=3),-sum(v[3] for k,v in inv.items() if k[1]==3)
    pc,pnc=totals(p);sd,snc=totals(s)
    other=xml_amount(root,"iva_compras/informacion_consolidada/totales_ajustes_deb_rest_otros/total_liquidado")
    debit=xml_amount(root,"total_debito_fiscal");credit=xml_amount(root,"total_credito_fiscal")
    # Cross-check detailed XML rubrics, not just an offsetting grand total.
    prefix="iva_compras/informacion_consolidada/"
    need(xml_amount(root,prefix+"totales_compras/total_computable")==pc)
    need(xml_amount(root,prefix+"totales_compras_mlcf_restituir/total_computable")==pnc)
    prefix="iva_ventas/informacion_consolidada/"
    need(sum((xml_amount(root,prefix+x+"/total_liquidado") for x in ("totales_ventas_ri","totales_ventas_cons_fin_exento_no_alcanzado")),ZERO)==sd)
    need(sum((xml_amount(root,prefix+x+"/total_liquidado") for x in ("totales_ventas_ri_otros_rest_deb_fiscal","totales_ventas_exentos_no_alcanzado_mono_cons_fin_rest_deb_fiscal")),ZERO)==snc)
    need((sd+pnc+other,pc+snc)==(debit,credit))
    return p,s,dict(sales_debit=sd,purchase_restitution=pnc,other_debit=other,purchase_credit=pc,sales_restitution=snc,debit=debit,credit=credit)


def compare_inventories(accepted_items,fresh_items):
    shared=accepted_items.keys()&fresh_items.keys()
    exact={k for k in shared if accepted_items[k][:3]==fresh_items[k][:3] and fresh_items[k][3]}
    return dict(accepted=len(accepted_items),fresh=len(fresh_items),identity_matches=len(shared),accepted_only=len(accepted_items.keys()-shared),fresh_only=len(fresh_items.keys()-shared),exact_ARS=sum(accepted_items[k][0]=="PES" for k in exact),exact_FX=sum(accepted_items[k][0]=="DOL" for k in exact),components_or_owner_hold=len(shared-exact))


def review_accepted_historical(*,files,pins,reviewed_owner,period,reference,observed_on):
    report=_held()
    stage="scope_pins"
    try:
        owner=validate_cuit(reviewed_owner)
        need(type(observed_on) is date and observed_on<=datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
             and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",period) is not None
             and period<observed_on.isoformat()[:7] and re.fullmatch(r"[0-9]{8,16}",reference) is not None)
        # Capture the two mappings once. The inputs themselves are immutable
        # bytes/strings; all later parsing and hints must use this same pinned
        # snapshot, not a caller's subsequently mutated collection.
        need(type(files) is dict and type(pins) is dict)
        files=dict(files);pins=dict(pins)
        need(set(files)==set(pins)==ROLES and len(set(pins.values()))==len(ROLES))
        need(all(type(v) is bytes and type(pins[k]) is str and 0<len(v)<=LIMIT and sha256(v).hexdigest()==pins[k] for k,v in files.items()))
        stage="filed_pair"; ack=pdf(files["acuse"])
        pair=compare(pdf(files["ddjj"]),ack,expected_cuit=owner,expected_period=period,expected_transaction=reference,expected_sequence="original")
        filed=date.fromisoformat(field(r"^\s*fecha (?:de )?presentacion\s*:\s*(\d{4}-\d{2}-\d{2})(?:[ \t]+(?:hora\s*:\s*)?\d{2}:\d{2}:\d{2})?\s*$",normalized(ack)))
        need(period<filed.isoformat()[:7] and filed<=observed_on)
        need(pair.get("presentacion")=="Acreditada" and pair["controles"]["saldos_en_ddjj"] and pair["controles"].get("huella_declarada_coincide"))
        declared=_declared(files["ddjj"])
        stage="accepted_zip";p,s,bridge=accepted(files["accepted_book"],period)
        need((bridge["debit"],bridge["credit"])==(declared["debito"],declared["credito"]))
        stage="fresh_purchases";fp,dni=fresh_rows(files["fresh_purchases"],"compras",owner,period)
        stage="fresh_sales";fs,_=fresh_rows(files["fresh_sales"],"ventas",owner,period)
        stage="source_perceptions";_,percs=source_perception_inventory(files["perceptions"],period,observed_on)
        total=sum((x[-1] for x in percs),ZERO)
        need(total==declared["deducciones"]) # historical aggregate only, not evidence of prior use
        treatment={"full_positive":0,"full_negative":0,"zero":0,"partial":0}
        for v in p.values():
            cf,vat=v[3],sum(v[2][::2],ZERO)
            treatment["zero" if cf==0 else ("full_positive" if cf>0 else "full_negative") if cf==vat else "partial"]+=1
        return dict(report,purchase_credit_treatment=treatment,disposition="historical_documentary_comparison",filed_pair_match=True,source_owner_authority="contextual_review_not_in_archive",purchase_comparison=compare_inventories(p,fp),sales_comparison=compare_inventories(s,fs),dni_hold=dni,bridge=bridge,perception_count=len(percs),perception_total=total,reported_payable=declared["saldo_pagar"],coverage_holds=["current_source_not_proven","unmatched_or_non_cuit_needs_review","historical_eligibility_not_current","prior_application_not_independently_verified"])
    except Exception:
        result=dict(report,disposition="source_or_scope_unverified",stage=stage)
        # Only after exact source pins and historical filing scope succeeded,
        # distinguish a different export shape without ingesting it. A hint
        # never changes the disposition, mode, monetary output or gates.
        roles={"accepted_zip":"accepted_book","fresh_purchases":"fresh_purchases","fresh_sales":"fresh_sales"}
        if stage in roles:
            try:
                from am_hub_fiscal_iva_source_hints import historical_source_hint
                role=roles[stage]
                result["source_format_hint"]=historical_source_hint(files[role],role,owner,period)
            except Exception:
                # Diagnostics are optional and must never replace the hold or
                # surface raw exception text (including a source identity).
                result["source_format_hint"]={"layout":"unrecognized_or_unverified",
                                              "holds":["review_original_capture_and_exact_format"]}
        return result


def review_accepted_packet(private_dir,source_dir,manifest_bytes):
    """Validate the same archived one-card projection as historical replay.

    A distinct manifest format prevents selecting this parser implicitly. The
    reviewed original case and pins are required even though all actions and
    fiscal calculation remain disabled. Original PDFs must be in the scoped
    case directory; the four export files are read only from source_dir.
    """
    from am_hub_fiscal_iva_historical_replay import read_private
    from am_hub_fiscal_intake import read_unique_json
    from am_hub_fiscal_supervised_intake import decode_scope
    from pathlib import Path
    stage="private_manifest"
    try:
        need(type(manifest_bytes) is bytes and 0<len(manifest_bytes)<=MAX_MANIFEST)
        m=read_unique_json(manifest_bytes)
        need(type(m) is dict and set(m)=={"format","scope_sha256","period","observed_on","files"} and m["format"]==FORMAT)
        digest=lambda x: type(x) is str and re.fullmatch(r"[0-9a-f]{64}",x) is not None
        need(digest(m["scope_sha256"]) and type(m["period"]) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",m["period"]) is not None)
        observed=date.fromisoformat(m["observed_on"])
        need(observed.isoformat()==m["observed_on"] and m["period"]<observed.isoformat()[:7]
             and observed<=datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date())
        specs=m["files"]
        need(type(specs) is dict and set(specs)==ROLES)
        ext={"accepted_book":".zip","fresh_purchases":".xlsx","fresh_sales":".xlsx","perceptions":".xlsx","ddjj":".pdf","acuse":".pdf"}
        for role,spec in specs.items():
            need(type(spec) is dict and set(spec)=={"name","sha256"} and type(spec["name"]) is str
                 and Path(spec["name"]).name==spec["name"] and spec["name"].lower().endswith(ext[role])
                 and digest(spec["sha256"]))
        need(len({v["name"].casefold() for v in specs.values()})==len(ROLES))
        pins={k:v["sha256"] for k,v in specs.items()}
        need(len(set(pins.values())|{m["scope_sha256"]})==len(ROLES)+1)
        stage="private_scope"
        scope=read_private(private_dir,"alcance.json",limit=MAX_MANIFEST)
        need(sha256(scope).hexdigest()==m["scope_sha256"])
        case,_=decode_scope(scope)
        need(case.route==("IVA","NACIONAL") and case.sequence=="original" and case.period==m["period"])
        stage="private_files"
        files={}
        for role,spec in specs.items():
            folder=private_dir if role in {"ddjj","acuse"} else source_dir
            raw=read_private(folder,spec["name"])
            need(sha256(raw).hexdigest()==pins[role])
            files[role]=raw
        result=review_accepted_historical(files=files,pins=pins,reviewed_owner=case.cuit,period=case.period,
                                          reference=case.reference,observed_on=observed)
        if result.get("filed_pair_match") is True:
            result.update(scope="archived_projection_only",file_integrity="pinned_match")
        return result
    except Exception:
        return dict(_held(),disposition="source_or_scope_unverified",stage=stage)
