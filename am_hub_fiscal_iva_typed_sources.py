"""Private typed original IVA sources; no conversion into a purported ARCA ZIP.

A reviewed capture observation is documentary provenance, not authenticated
portal authority. Empty is only a supported native header-only export plus
exact zero-row query evidence, never a missing file or a partial download.
"""
from datetime import date,datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import re
from openpyxl import load_workbook

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope
from am_hub_fiscal_iva_accepted_book_replay import fresh_cols,amount,number,TYPES,RATES,LIMIT
from am_hub_fiscal_iva_documentary_replay import Invoice,MONEY_RAW,_raw,_raw_rows,_index
from am_hub_fiscal_iva_raw_classification import ClassificationRow,_capture_date,rate_check
from am_hub_fiscal_iva_recurrence import Native,tax_vector

ZIP="mis_comprobantes_csv_zip"
XLSX="mis_comprobantes_native_xlsx"
FORMAT="AMHUB-IVA-TYPED-SOURCE-REVIEW-1"
ZERO=Decimal("0.00")
MAX_REVIEW=65536


def _need(ok):
    if not ok:raise ValueError("typed_source_unverified")


def _pin(data):return sha256(data).hexdigest()


def _canonical(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def _money_cell(value,*,required=False):
    if value is None or value=="":
        _need(not required);return ""
    a=amount(value);_need(a>=ZERO and a<Decimal("10000000000000000"));return format(a,".2f").replace(".",",")


def _native_xlsx(raw,side,owner,period,*,reviewed_count):
    # The v2.2.7 zero-result native export may include one exact physical
    # trailing row (r=3, no cells). Reuse the already reviewed Mis
    # Comprobantes guard ONLY for an explicit, reviewed zero-row count.
    # This is not a fallback for a nonempty, partial or malformed ledger.
    _need(type(reviewed_count) is int and 0<=reviewed_count<=20000)
    cols=fresh_cols(side);n=inspect_xlsx_envelope(raw,width=len(cols),max_rows=20002,max_bytes=LIMIT,max_unpacked=25*LIMIT,allow_missing_dimension=True,allowed_merge=f"A1:{'AD' if side=='compras' else 'AB'}1",allow_missing_merge=True,
        allow_mc_empty_trailing_row=(reviewed_count==0))
    observed_native_empty_row=reviewed_count==0 and n==3
    _need(n==reviewed_count+2 or observed_native_empty_row)
    w=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    try:
        _need(w.sheetnames==["Sheet1"] and w.active.sheet_state=="visible");s=w.active;s.reset_dimensions()
        def cells(r):
            _need(not any(c.data_type in ("f","e") for c in r));return tuple(c.value for c in r)
        rows=map(cells,s.iter_rows(min_col=1,max_col=len(cols)) if observed_native_empty_row else s.iter_rows());title=next(rows);label="Recibidos" if side=="compras" else "Emitidos"
        _need(title[0]==f"Mis Comprobantes {label} - CUIT {owner}" and all(v is None for v in title[1:]) and next(rows)==tuple(cols))
        if observed_native_empty_row:
            blank=next(rows)
            _need(len(blank)==len(cols) and all(v is None for v in blank) and next(rows,None) is None)
            # The envelope has already proved the sole empty physical row.
            # Keep original bytes/pins; do not invent data or an invoice.
            return []
        results=[]
        for vals in rows:
            _need(len(vals)==len(cols));r=dict(zip(cols,vals));p="Emisor" if side=="compras" else "Receptor"
            _need(r["Tipo"] in [f"{k} - {v}" for k,v in TYPES.items()] and r[f"Tipo Doc. {p}"]=="CUIT")
            kind=int(r["Tipo"].split(" - ")[0]);party=validate_cuit(str(r[f"Nro. Doc. {p}"]));_need(party!=owner)
            day=datetime.strptime(r["Fecha"],"%d/%m/%Y").date();_need(day.strftime("%d/%m/%Y")==r["Fecha"] and day.strftime("%Y-%m")==period)
            pv=number(r["Punto de Venta"],5);serial=number(r["Número Desde"]);_need(serial==number(r["Número Hasta"]) and pv>0 and serial>0)
            auth=r["Cód. Autorización"];_need((kind==81 and auth is None) or (number(auth,14)>0 and len(str(auth))==14))
            relation="exact"
            if side=="compras":
                recv=(r["Tipo Doc. Receptor"],str(r["Nro. Doc. Receptor"]))
                if recv==("DNI",owner[2:10]):relation="unverified_type_96_embedded_digits"
                else:_need(recv==("CUIT",owner))
            fx=amount(r["Tipo Cambio"],6);cur=r["Moneda"];_need((cur=="$" and fx==1) or (cur=="USD" and fx>0))
            # Explicit field mapping for the shared semantic tax vector; do
            # not create CSV text, zip envelope or pretend its headers existed.
            vector={"Imp. Neto Gravado IVA 0%":_money_cell(r["Neto Grav. IVA 0%"])}
            net=amount(r["Neto Grav. IVA 0%"]);vat=ZERO
            for rate in RATES:
                iv=r["IVA "+rate];nt=r["Neto Grav. IVA "+rate];_need((iv in (None,""))==(nt in (None,"")))
                vector["IVA "+rate]=_money_cell(iv);vector["Imp. Neto Gravado IVA "+rate]=_money_cell(nt)
                net+=amount(nt);vat+=amount(iv)
            for target,source in (("Imp. Neto Gravado Total","Neto Gravado Total"),("Imp. Neto No Gravado","Neto No Gravado"),("Imp. Op. Exentas","Op. Exentas"),("Otros Tributos","Otros Tributos"),("Total IVA","Total IVA"),("Imp. Total","Imp. Total")):
                vector[target]=_money_cell(r[source],required=source in ("Neto Gravado Total","Total IVA","Imp. Total"))
            _need(set(vector)==set(MONEY_RAW) and net==amount(r["Neto Gravado Total"]) and vat==amount(r["Total IVA"]))
            # Preserve missing ancillary amounts separately: absence is not proof of zero.
            missing_ancillary=any(vector[k]=="" for k in ("Imp. Neto No Gravado","Imp. Op. Exentas","Otros Tributos"))
            untaxed=amount(r["Neto No Gravado"]);exempt=amount(r["Op. Exentas"]);total=amount(r["Imp. Total"])
            residual=total-net-vat-untaxed-exempt-amount(r["Otros Tributos"])
            invoice=Invoice((day.isoformat(),kind,pv,serial,"CUIT",party),"ARS" if cur=="$" else "USD",fx,net,untaxed,exempt,vat,total,relation,residual)
            results.append((r,invoice,vector,"" if auth is None else str(auth),missing_ancillary))
        _need(len(results)==n-2);_index([r[1] for r in results],side);return results
    finally:w.close()


def review_typed_ledger(*,raw,source_kind,role,owner,period,observed_on,review_bytes,query_evidence_bytes,include_private_native=False):
    out=dict(disposition="HOLD",calculation="HOLD",external_actions=0,writer_enabled=False,authority_verified=False)
    try:
        _need(role in ("ventas_raw","compras_raw") and source_kind in (ZIP,XLSX) and type(include_private_native) is bool and type(observed_on) is date and type(period) is str and re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])",period) and period<observed_on.strftime("%Y-%m"))
        _need(validate_cuit(owner)==owner and type(raw) is bytes and 0<len(raw)<=LIMIT and type(review_bytes) is bytes and 0<len(review_bytes)<=MAX_REVIEW and type(query_evidence_bytes) is bytes and 0<len(query_evidence_bytes)<=LIMIT and len({_pin(raw),_pin(review_bytes),_pin(query_evidence_bytes)})==3)
        review=read_unique_json(review_bytes);_need(type(review) is dict and set(review)=={"format","source_kind","role","owner","period","observed_on","source_sha256","query_evidence_sha256","coverage","row_count"})
        _need(review==dict(format=FORMAT,source_kind=source_kind,role=role,owner=owner,period=period,observed_on=observed_on.isoformat(),source_sha256=_pin(raw),query_evidence_sha256=_pin(query_evidence_bytes),coverage="complete_exact_filter_reviewed",row_count=review["row_count"]) and type(review["row_count"]) is int and 0<=review["row_count"]<=20000)
        side=role.split("_")[0]
        if source_kind==XLSX:rows=_native_xlsx(raw,side,owner,period,reviewed_count=review["row_count"])
        else:
            _capture_date(raw,period,observed_on);cells=_raw_rows(raw,side,owner);invoices=_raw(raw,side,owner,period);_index(invoices,side);_need(len(cells)==len(invoices))
            rows=[(r,i,r,r["Cód. Autorización"],False) for r,i in zip(cells,invoices)]
        _need(review["row_count"]==len(rows))
        items={};held=0
        for original,i,vector,auth,missing in rows:
            day,kind,pv,num,_,party=i.key
            pin=_pin(_canonical(dict(role=role,source_kind=source_kind,source=_pin(raw),review=_pin(review_bytes),query_evidence=_pin(query_evidence_bytes),raw_cells=original)))
            # Missing ancillary evidence is held even when the displayed total
            # mathematically balances. Do not assign a fictitious operation.
            item=ClassificationRow(pin,role,kind,i.currency,i.exchange,i.net,i.vat,i.total,i.component_residual,i.owner_relation,rate_check(vector) and not missing)
            identity=dict(owner=owner,party=party,date=day,kind=kind,pv=pv,number=num,authorization=auth,currency=i.currency,exchange=str(i.exchange.normalize()))
            _need(pin not in items);items[pin]=Native(item,identity,tax_vector(vector))
            held+=bool(missing or i.owner_relation!="exact" or i.currency!="ARS" or i.component_residual!=ZERO or not item.rates_consistent or kind!=1)
        result=dict(out,disposition="typed_inventory_review_only" if items else "empty_export_and_observation_review_only",count=len(items),document_exceptions=held,source_kind=source_kind)
        if include_private_native:result["private_native"]=items
        return result
    except Exception:return dict(out,reason="typed_original_or_capture_unverified")
