"""One private, closed-month documentary cotejo; never a fiscal write or calculation.

The policy, Drive enumeration and acquisition receipts are operator assertions,
not authentication of ARCA/Drive. Exact bytes and strict identities are checked.
Only source-local PDF text or QR fields read by this module can corroborate
an ARCA entry. A QR is documentary evidence, not authorization validation.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import base64
import json
import re
from urllib.parse import urlsplit, unquote

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_documentary_replay import (
    TYPES, _raw, _raw_rows, _iso_date, _decimal_csv, _integer, _period, _xlsx_type, _date, _decimal_excel, _currency,
)
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_onboarding import validate_cuit

FORMAT = "AMHUB-PURCHASE-DRIVE-1"
POLICY_FORMAT = "AMHUB-PURCHASE-SOURCES-1"
POLICY_NAME = "politica-compras-drive.json"
MAX_MANIFEST = 4 * 1024 * 1024
MAX_FILES = 5000
MAX_DOCUMENTS = 10000
MAX_BYTES = 20_000_000
MAX_PACKET_BYTES = 500_000_000
MAX_PDF_PAGES = 32
MAX_PIXELS = 30_000_000
ZERO = Decimal("0")
FLAGS = dict(calculation="HOLD", presentacion_allowed=False, import_allowed=False,
             vep_allowed=False, draft_allowed=False, payment_allowed=False, external_actions=0)
QR_FIELDS = {"ver","fecha","cuit","ptoVta","tipoCmp","nroCmp","importe","moneda","ctz",
             "tipoDocRec","nroDocRec","tipoCodAut","codAut"}
EXTENSIONS = {"application/pdf":(".pdf",),"image/jpeg":(".jpg",".jpeg"),
              "image/png":(".png",),
              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":(".xlsx",)}
COPY_HEADER=("Fecha","Tipo","Punto de Venta","Número Desde","Número Hasta","Cód. Autorización",
    "Tipo Doc. Emisor","Nro. Doc. Emisor","Denominación Emisor","Tipo Doc. Receptor","Nro. Doc. Receptor",
    "Tipo Cambio","Moneda","Neto Grav. IVA 0%","IVA 2,5%","Neto Grav. IVA 2,5%",
    "IVA 5%","Neto Grav. IVA 5%","IVA 10,5%","Neto Grav. IVA 10,5%","IVA 21%","Neto Grav. IVA 21%",
    "IVA 27%","Neto Grav. IVA 27%","Neto Gravado Total","Neto No Gravado","Op. Exentas","Otros Tributos",
    "Total IVA","Imp. Total")



def require(ok):
    if not ok:
        raise ValueError("Alcance o respaldo de compras no verificable.")


def digest(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}",value) is not None


def pin(raw):
    return sha256(raw).hexdigest()


def token(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",value) is not None


def identifier(value):
    return type(value) is str and 0<len(value)<=180 and value==value.strip() and not any(ord(c)<32 for c in value)


def exact_keys(obj, keys):
    return type(obj) is dict and set(obj)==set(keys)


def day(value):
    require(type(value) is str)
    parsed=date.fromisoformat(value)
    require(parsed.isoformat()==value)
    return parsed


def count(value, maximum=MAX_FILES):
    require(type(value) is int and 0<=value<=maximum)
    return value


def cash(value, decimals=2):
    require(type(value) in (int,Decimal) and type(value) is not bool)
    result=Decimal(value)
    require(result.is_finite() and result>=ZERO and result<Decimal("10000000000000")
            and result.as_tuple().exponent>=-decimals)
    return result


def owner_id(value):
    require(type(value) is str and validate_cuit(value)==value)
    return value


def policy_for_client(policy_bytes, *, client, profile, owner):
    """Unknown never defaults to official-only; explicit negative is required."""
    require(type(policy_bytes) is bytes and 0<len(policy_bytes)<=MAX_MANIFEST)
    require(identifier(client) and identifier(profile) and owner_id(owner))
    data=read_unique_json(policy_bytes)
    require(exact_keys(data,{"format","clients"}) and data["format"]==POLICY_FORMAT
            and type(data["clients"]) is list and len(data["clients"])<=MAX_FILES)
    seen_names=set();seen_profiles=set();seen_cuits=set();seen_folders=set();found=None
    for item in data["clients"]:
        require(exact_keys(item,{"client","profile","cuit","decision","folder_id","review_sha256"})
                and identifier(item["client"]) and identifier(item["profile"]) and owner_id(item["cuit"]))
        name=" ".join(item["client"].casefold().split())
        require(name not in seen_names and item["profile"] not in seen_profiles and item["cuit"] not in seen_cuits)
        seen_names.add(name);seen_profiles.add(item["profile"]);seen_cuits.add(item["cuit"])
        decision=item["decision"]
        require(decision in ("drive","official_only","pending"))
        if decision=="drive":
            require(token(item["folder_id"]) and digest(item["review_sha256"]) and item["folder_id"] not in seen_folders)
            seen_folders.add(item["folder_id"])
        elif decision=="official_only":
            require(item["folder_id"] is None and digest(item["review_sha256"]))
        else:
            require(item["folder_id"] is None and item["review_sha256"] is None)
        if name==" ".join(client.casefold().split()) or item["profile"]==profile or item["cuit"]==owner:
            require((item["client"],item["profile"],item["cuit"])==(client,profile,owner))
            found=item
    return found or dict(decision="pending",folder_id=None)


@dataclass(frozen=True)
class Ref:
    pin: str
    slot: int

    def public(self):
        return {"sha256":self.pin,"slot":self.slot}


@dataclass(frozen=True)
class Invoice:
    key: tuple  # supplier CUIT, type, POS, number (date is checked separately)
    date: str
    receiver: str
    currency: str
    fx: Decimal
    authorization: str
    total: Decimal
    net: Decimal | None = None
    vat: Decimal | None = None
    other: Decimal | None = None
    residual: Decimal | None = None
    untaxed: Decimal | None = None
    exempt: Decimal | None = None

    def basic(self):
        return self.key,self.date,self.receiver,self.currency,self.fx,self.authorization,self.total

    def complete_fields(self):
        return all(getattr(self,k) is not None for k in ("net","vat","other","untaxed","exempt"))


@dataclass(frozen=True)
class Evidence:
    invoice: Invoice
    ref: Ref
    method: str  # official, qr, native; none confers authorization itself


def read_arca(raw,owner,period):
    """Use the established strict native raw ZIP format, not a summary XLSX."""
    records=_raw(raw,"compras",owner,period)
    rows=_raw_rows(raw,"compras",owner)
    require(len(records)==len(rows))
    out=[];file_pin=pin(raw)
    for index,(invoice,row) in enumerate(zip(records,rows),1):
        auth=row["Cód. Autorización"]
        # Malformed or unsupported authorization codes must not silently match.
        require(type(auth) is str and re.fullmatch(r"[0-9]{14}",auth))
        dated,kind,pv,num,_,supplier=invoice.key
        other=_decimal_csv(row["Otros Tributos"],2)
        receiver=owner if invoice.owner_relation=="exact" else ""
        out.append(Evidence(Invoice((supplier,kind,pv,num),dated,receiver,invoice.currency,invoice.exchange,
            auth,invoice.total,invoice.net,invoice.vat,other,invoice.component_residual,
            invoice.untaxed,invoice.exempt),Ref(file_pin,index),"official"))
    return out


def read_arca_drive_copy(raw,owner,period,*,row_issues=None):
    """Observed Mis Comprobantes Recibidos XLSX *copy* layout, review only.

    The real source was a Drive workbook view, not separately obtained from
    ARCA. Never use this adapter to clear a prefiling source gate.
    The documentary reviewer may retain valid rows when a recipient is explicitly
    identified only by DNI, recording each excluded row as an unresolved exception.
    The strict default still rejects a copy containing such a row.
    """
    from openpyxl import load_workbook
    from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope
    row_count=inspect_xlsx_envelope(raw,width=30,max_rows=100_002,max_bytes=10_000_000,
                                  max_unpacked=40_000_000,allow_missing_dimension=True,
                                  allowed_merge="A1:AD1",allow_missing_merge=True)
    workbook=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    try:
        require(len(workbook.sheetnames)==1 and workbook[workbook.sheetnames[0]].sheet_state=="visible")
        sheet=workbook[workbook.sheetnames[0]]
        require((sheet.max_column,sheet.max_row) in ((None,None),(30,row_count)))
        sheet.reset_dimensions();rows=sheet.iter_rows()
        def values(row):
            require(not any(cell.data_type in ("f","e") for cell in row))
            return tuple(cell.value for cell in row)
        title=values(next(rows))
        require(title and title[0]=="Mis Comprobantes Recibidos - CUIT "+owner and all(v is None for v in title[1:]))
        require(values(next(rows))==COPY_HEADER)
        out=[];file_pin=pin(raw);excluded=0
        def cuit_cell(v):
            require(type(v) in (int,str) and re.fullmatch(r"[0-9]{1,11}",str(v)) is not None)
            # Existing 00-prefixed synthetic test fixtures only. Actual
            # taxpayer identities may not be silently padded or guessed.
            digits=str(v).zfill(11) if owner.startswith("00") else str(v)
            return owner_id(digits)
        def amount(v):
            return None if v in (None,"") else _decimal_excel(v,2)
        for idx,row in enumerate(rows,3):
            v=values(row);require(len(v)==30 and any(x is not None for x in v))
            dated,kind,pv,nro,last,auth,doc,supplier,name,rec_doc,rec_id,fx,currency=v[:13]
            require(last is None or _integer(last,8)==_integer(nro,8))
            require(doc in ("CUIT","80",80) and type(name) is str)
            issuer=cuit_cell(supplier)
            if row_issues is not None and rec_doc in ("DNI","96",96):
                require(type(rec_id) in (int,str) and re.fullmatch(r"[0-9]{7,8}",str(rec_id)) is not None
                        and issuer!=owner)
                row_issues.append(("arca_copy_recipient_dni_unverified",Ref(file_pin,idx)))
                excluded+=1
                continue
            require(rec_doc in ("CUIT","80",80))
            receiver=cuit_cell(rec_id)
            require(issuer!=owner and receiver==owner)
            auth=str(auth);require(re.fullmatch(r"[0-9]{14}",auth) is not None)
            fx=_decimal_excel(fx,6)
            # Mis Comprobantes can label USD explicitly rather than the Libro
            # IVA XLSX 002 code. The downstream review still holds foreign FX.
            currency=_currency(currency,fx,"csv" if currency=="USD" else "xlsx")
            net,untaxed,exempt,other,vat,total=(amount(x) for x in v[24:30])
            require(total is not None)
            # Entirely blank VAT/net fields (observed in C) remain unknown.
            # Only present paired buckets may be compared to explicit totals.
            vat_buckets=net_buckets=ZERO
            if amount(v[13]) is not None:net_buckets+=amount(v[13])
            incomplete=False
            for i in (14,16,18,20,22):
                iv,nt=amount(v[i]),amount(v[i+1])
                if (iv is None)!=(nt is None):incomplete=True
                elif iv is not None:vat_buckets+=iv;net_buckets+=nt
            consistent=not incomplete and net is not None and vat is not None and net==net_buckets and vat==vat_buckets
            residual=(total-net-untaxed-exempt-other-vat if consistent and
                      all(x is not None for x in (untaxed,exempt,other)) else None)
            out.append(Evidence(Invoice((issuer,_xlsx_type(kind),_integer(pv,5),_integer(nro,8)),
                                        _date(dated,period),receiver,currency,fx,auth,total,net,vat,other,residual,
                                        untaxed,exempt),Ref(file_pin,idx),"drive_copy"))
        require(len(out)+excluded==row_count-2)
        return out
    finally:workbook.close()


def _json_no_repetition(pairs):
    result={}
    for key,value in pairs:
        require(key not in result)
        result[key]=value
    return result


def parse_qr(value, *, owner, period):
    """Read the offline payload described in ARCA's FE/QR v1 specification."""
    require(type(value) is str and 0<len(value)<=4096 and not any(ord(c)<32 for c in value))
    uri=urlsplit(value)
    require(uri.scheme=="https" and uri.netloc in ("www.arca.gob.ar","www.afip.gob.ar")
            and uri.path=="/fe/qr/" and uri.fragment=="" and uri.query.startswith("p="))
    encoded=unquote(uri.query[2:])
    require(re.fullmatch(r"[A-Za-z0-9+/]+={0,2}",encoded) is not None)
    payload=base64.b64decode(encoded,validate=True)
    require(0<len(payload)<=2048 and base64.b64encode(payload).decode()==encoded)
    obj=json.loads(payload.decode("utf-8"),parse_float=Decimal,object_pairs_hook=_json_no_repetition,
                   parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    require(exact_keys(obj,QR_FIELDS) and type(obj["ver"]) is int and obj["ver"]==1)
    for key in ("cuit","ptoVta","tipoCmp","nroCmp","tipoDocRec","nroDocRec","codAut"):
        require(type(obj[key]) is int)
    require(obj["tipoDocRec"]==80 and str(obj["nroDocRec"])==owner and obj["tipoCodAut"]=="E")
    supplier=owner_id(str(obj["cuit"]));require(supplier!=owner)
    dated=_iso_date(obj["fecha"],period)
    typ=_integer(obj["tipoCmp"],3);require(typ in TYPES)
    pv,num=_integer(obj["ptoVta"],5),_integer(obj["nroCmp"],8)
    auth=str(obj["codAut"]);require(re.fullmatch(r"[0-9]{14}",auth) is not None)
    currency={"PES":"ARS","DOL":"USD"}.get(obj["moneda"]);require(currency is not None)
    fx=cash(obj["ctz"],6);require(fx>ZERO and (currency!="ARS" or fx==1))
    return Invoice((supplier,typ,pv,num),dated,owner,currency,fx,auth,cash(obj["importe"]))


def _money_label(text,label):
    # Every occurrence must agree. Never normalize arbitrary OCR or missing
    # fields into zero. Only this explicit native PDF label and cents format.
    pattern=r"(?m)(?<!\w)"+label+r"\s*:\s*\$\s*((?:0|[1-9][0-9]{0,12}|[1-9][0-9]{0,2}(?:\.[0-9]{3})+),[0-9]{2})(?![0-9.,])"
    values=re.findall(pattern,text)
    require(values)
    amounts={Decimal(v.replace(".","").replace(",",".")) for v in values}
    require(len(amounts)==1)
    return next(iter(amounts))


def native_pdf_invoice(text, *, owner,period,qr=None):
    """Strict text subset of known ARCA A/B/C/NC layouts.

    The printed speaker/recipient roles must be explicit or independently
    encoded in an embedded matching QR. Missing labels/ambiguous date, pesos
    marker or breakdown are not synthesized. QR-only matches remain separate.
    """
    require(type(text) is str and len(text)<=200_000)
    require("Comprobante Autorizado" in text and "Fecha de Vto. de CAE:" in text)
    def unique(pattern):
        matches=set(re.findall(pattern,text,re.I|re.M))
        require(len(matches)==1)
        return next(iter(matches))
    typ=int(unique(r"\bCOD\.\s*([0-9]{1,3})\b"));require(typ in TYPES)
    pv,num=unique(r"Punto de Venta\s*:\s*([0-9]{1,5})\s+Comp\.\s*Nro\.?\s*:\s*([0-9]{1,8})\b")
    dated=unique(r"Fecha de Emisi[oó]n\s*:\s*([0-9]{2}/[0-9]{2}/20[0-9]{2})\b")
    parsed=datetime.strptime(dated,"%d/%m/%Y").date().isoformat();require(parsed[:7]==period)
    auth=unique(r"CAE\s*N[°º]\s*:\s*([0-9]{14})\b")
    if qr is not None:
        supplier=qr.key[0]
        # Document text must contain both exact full CUITs (role from QR).
        cuit_values={x.replace("-","") for x in re.findall(
            r"(?<![0-9])(?:[0-9]{11}|[0-9]{2}-[0-9]{8}-[0-9])(?![0-9])",text)}
        require(owner in cuit_values and supplier in cuit_values)
        currency,fx=qr.currency,qr.fx
    else:
        seller=unique(r"CUIT\s+(?:del\s+)?[Ee]misor\s*:\s*([0-9-]{11,13})\b")
        receiver=unique(r"CUIT\s+(?:del\s+)?[Rr]eceptor\s*:\s*([0-9-]{11,13})\b")
        supplier=owner_id(seller.replace("-",""));require(supplier!=owner and receiver.replace("-","")==owner)
        currency=unique(r"\bMoneda\s*:\s*(ARS|PES|Pesos Argentinos)\b");currency="ARS";fx=Decimal(1)
    total=_money_label(text,"Importe Total");net=_money_label(text,"Importe Neto Gravado")
    other=_money_label(text,"Importe Otros Tributos")
    vat=sum((_money_label(text,"IVA "+r) for r in (r"27%",r"21%",r"10[.,]5%",r"5%",r"2[.,]5%",r"0%")),ZERO)
    # The observed template has explicit gravado, IVA and tributos; it may
    # omit exento/no gravado. Do not pretend those missing two labels are
    # individually proven zero; a zero residual only proves the visible sum.
    residual=total-net-vat-other
    require(residual==ZERO)
    result=Invoice((supplier,typ,_integer(pv,5),_integer(num,8)),parsed,owner,currency,fx,auth,
                   total,net,vat,other,residual)
    if qr is not None:require(result.basic()==qr.basic())
    return result


def printed_qr_conflict(text, qr):
    """Detect a contradictory explicitly printed identifier or total.

    The absence of any label proves nothing. Any parsed contradictory value
    blocks even QR identity/total matching rather than arbitrarily choosing
    between the printed original and the code.
    """
    checks=(
        (r"\bCOD\.\s*([0-9]{1,3})\b",lambda v:int(v),qr.key[1]),
        (r"Punto de Venta\s*:\s*([0-9]{1,5})\b",lambda v:int(v),qr.key[2]),
        (r"Comp\.\s*Nro\.?\s*:\s*([0-9]{1,8})\b",lambda v:int(v),qr.key[3]),
        (r"Fecha de Emisi[oó]n\s*:\s*([0-9]{2}/[0-9]{2}/20[0-9]{2})\b",
         lambda v:datetime.strptime(v,"%d/%m/%Y").date().isoformat(),qr.date),
        (r"CAE\s*N[°º]\s*:\s*([0-9]{14})\b",str,qr.authorization),
        (r"CUIT\s+(?:del\s+)?[Ee]misor\s*:\s*([0-9-]{11,13})\b",lambda v:v.replace("-",""),qr.key[0]),
        (r"CUIT\s+(?:del\s+)?[Rr]eceptor\s*:\s*([0-9-]{11,13})\b",lambda v:v.replace("-",""),qr.receiver),
        (r"\bMoneda\s*:\s*(ARS|PES|USD|DOL|Pesos Argentinos)\b",
         lambda v:"ARS" if v.upper() in ("ARS","PES","PESOS ARGENTINOS") else "USD",qr.currency),
    )
    try:
        for pattern,normal,expected in checks:
            if any(normal(v)!=expected for v in re.findall(pattern,text,re.I|re.M)):
                return True
        # QR total is in original currency, as is printed invoice total.
        if "Importe Total:" in text:
            if _money_label(text,"Importe Total")!=qr.total:return True
    except Exception:
        return True
    return False


def _qr_urls_from_image(image):
    """Optional CPU-only decoder. No outbound URL requests or image storage."""
    require(image.width*image.height<=MAX_PIXELS)
    try:
        import zxingcpp
    except ImportError:
        return None
    values=zxingcpp.read_barcodes(image.convert("RGB"),formats=zxingcpp.BarcodeFormat.QRCode)
    return {v.text for v in values if v.valid and v.text}


def _pdf_groups(raw):
    from pypdf import PdfReader
    require(raw.startswith(b"%PDF-"))
    pdf=PdfReader(BytesIO(raw),strict=True);require(not pdf.is_encrypted and 1<=len(pdf.pages)<=MAX_PDF_PAGES)
    for page in pdf.pages:
        page_text=page.extract_text(extraction_mode="layout") or ""
        require(len(page_text)<=200_000)
        urls=set();decoder_available=True
        # Only direct /URI annotations. Never follow an annotation or open a link.
        for ref in page.get("/Annots",()):
            ann=ref.get_object();action=ann.get("/A",{})
            if action.get("/S")=="/URI":
                value=action.get("/URI")
                if isinstance(value,str) and "/fe/qr/" in value:urls.add(str(value))
        for image in page.images:
            if image.image is None:decoder_available=False;continue
            decoded=_qr_urls_from_image(image.image)
            if decoded is None:decoder_available=False
            else:urls.update(decoded)
        yield page_text,urls,decoder_available


def source_evidence(raw,mime,owner,period):
    """References are hash + page/slot; unreadable or image-only is never absence."""
    file_pin=pin(raw);records=[];issues=[];partial=False
    try:
        if mime=="application/pdf":
            groups=list(_pdf_groups(raw))
        elif mime in ("image/jpeg","image/png"):
            from PIL import Image
            with Image.open(BytesIO(raw)) as image:
                require(image.format=={"image/jpeg":"JPEG","image/png":"PNG"}[mime]
                        and image.width*image.height<=MAX_PIXELS)
                decoded=_qr_urls_from_image(image)
            groups=[("",decoded or set(),decoded is not None)]
            partial=True  # QR scan cannot prove every invoice in a photo was found.
        else:
            return [],[("listing_not_original",Ref(file_pin,0))],True
        for slot,(text,urls,available) in enumerate(groups,1):
            ref=Ref(file_pin,slot)
            accepted=[];invalid=0
            for url in sorted(urls):
                try:accepted.append(parse_qr(url,owner=owner,period=period))
                except Exception:invalid+=1
            if invalid:
                partial=True;issues.append(("qr_invalid_or_outside_scope",ref))
            if len(accepted)>1:
                # Multiple codes may be multiple invoices in a photo/PDF. Keep
                # exact QR candidates without claiming complete extraction.
                partial=True;issues.append(("multiple_qr_review_coverage",ref))
                if not text:
                    for invoice in accepted:records.append(Evidence(invoice,ref,"qr"))
                continue
            qr=accepted[0] if accepted else None
            if qr is not None and text and printed_qr_conflict(text,qr):
                partial=True;issues.append(("qr_vs_printed_fields_conflict",ref))
                continue
            if text:
                try:
                    native=native_pdf_invoice(text,owner=owner,period=period,qr=qr)
                    records.append(Evidence(native,ref,"native"))
                    if not available:partial=True;issues.append(("qr_decoder_unavailable",ref))
                    continue
                except Exception:
                    # A QR still corroborates the identifier/total, but a
                    # contradictory or unparsed visible breakdown is not auto-cleared.
                    partial=True;issues.append(("native_text_unverified",ref))
            if qr is not None:
                records.append(Evidence(qr,ref,"qr"))
                partial=True;issues.append(("qr_only_components_unverified",ref))
            else:
                partial=True
                issues.append(("unreadable_or_unsupported_document" if available else "qr_decoder_unavailable",ref))
        return records,issues,partial
    except Exception:
        return [],[("unreadable_or_unsupported_document",Ref(file_pin,0))],True


def _spec(x,extension=None):
    require(exact_keys(x,{"name","sha256"}) and identifier(x["name"]) and digest(x["sha256"])
            and (extension is None or x["name"].lower().endswith(extension)))


def _read_bytes(directory,spec,limit=MAX_BYTES):
    data=read_private(directory,spec["name"],limit=limit)
    require(pin(data)==spec["sha256"])
    return data


def _capture(obj,period,today):
    require(exact_keys(obj,{"file","observed_on","coverage","review_sha256","provenance"}))
    require(obj["provenance"] in ("official_zip","drive_copy_xlsx"))
    _spec(obj["file"],".zip" if obj["provenance"]=="official_zip" else ".xlsx")
    require(obj["provenance"]=="official_zip" or obj["coverage"]=="partial")
    observed=day(obj["observed_on"])
    require(period<observed.strftime("%Y-%m") and observed<=today
            and obj["coverage"] in ("complete","partial") and digest(obj["review_sha256"]))
    return observed,obj["provenance"]


def _drive_capture(obj,policy_folder,period,today):
    fields={"folder_id","parent_id","period","observed_on","coverage","enumeration_sha256",
            "expected_count","folders","files"}
    require(type(obj) is dict and set(obj) in (fields,fields|{"acquisition_evidence"}))
    if "acquisition_evidence" in obj:_spec(obj["acquisition_evidence"],".json")
    fid=obj["folder_id"]
    require(token(fid) and ((fid==policy_folder and obj["parent_id"] is None)
                            or (fid!=policy_folder and obj["parent_id"]==policy_folder))
            and obj["period"]==period and digest(obj["enumeration_sha256"]))
    observed=day(obj["observed_on"])
    require(period<observed.strftime("%Y-%m") and observed<=today and obj["coverage"] in ("complete","partial"))
    require(type(obj["folders"]) is list and type(obj["files"]) is list
            and len(obj["folders"])+len(obj["files"])<=MAX_FILES)
    folders={fid:(None,count(obj["expected_count"]),obj["coverage"])}
    for folder in obj["folders"]:
        require(exact_keys(folder,{"id","parent_id","expected_count","coverage"})
                and token(folder["id"]) and token(folder["parent_id"]) and folder["id"] not in folders
                and folder["id"]!=policy_folder and folder["coverage"] in ("complete","partial"))
        folders[folder["id"]]=(folder["parent_id"],count(folder["expected_count"]),folder["coverage"])
    children=Counter()
    for key,(parent,_,_) in folders.items():
        if parent is None:continue
        visited={key}
        while parent!=fid:
            require(parent in folders and parent not in visited)
            visited.add(parent);parent=folders[parent][0]
        children[folders[key][0]]+=1
    ids=set(folders);names=set()
    for item in obj["files"]:
        require(exact_keys(item,{"id","parent_id","mime","file"}) and token(item["id"])
                and item["id"] not in ids and item["id"]!=policy_folder and item["parent_id"] in folders)
        require(item["mime"] in EXTENSIONS)
        _spec(item["file"],EXTENSIONS[item["mime"]])
        name=item["file"]["name"].casefold();require(name not in names)
        names.add(name);ids.add(item["id"]);children[item["parent_id"]]+=1
    for key,(_,expected,coverage) in folders.items():
        require(children[key]<=expected and (coverage!="complete" or children[key]==expected))
    return (observed,all(coverage=="complete" for _,_,coverage in folders.values()),
            sum(expected-children[key] for key,(_,expected,_) in folders.items()))


def reconcile(arca,drive, *, arca_complete,drive_complete):
    official=defaultdict(list);other=defaultdict(list);exceptions=[];matches=[];summary=Counter()
    for record in arca:official[record.invoice.key].append(record)
    for record in drive:other[record.invoice.key].append(record)
    def finding(reason,records,fields=()):
        summary[reason]+=1
        exceptions.append(dict(reason=reason,refs=[r.ref.public() for r in records],fields=list(fields)))
    def fields(a,b,names):
        return tuple(name for name in names if getattr(a,name)!=getattr(b,name))
    for key in sorted(set(official)|set(other)):
        # A union lookup must not insert empty keys into either inventory.
        left,right=official.get(key,[]),other.get(key,[])
        if len(left)>1:
            finding("duplicate_arca_identity",left+right);continue
        # Identical copies are counted once. A contradiction in *any* shared
        # field of copies (even two QR scans) blocks the whole identity.
        if right:
            basics={r.invoice.basic() for r in right}
            detailed=[r for r in right if r.method=="native"]
            values={(r.invoice.net,r.invoice.vat,r.invoice.other,r.invoice.residual) for r in detailed}
            if len(basics)!=1 or len(values)>1:
                finding("conflicting_drive_copies",left+right);continue
            if len(right)>1:
                summary["identical_drive_copies_ignored"]+=len(right)-1
            best=detailed[0] if detailed else right[0]
        if not left:
            finding("drive_only" if arca_complete else "drive_not_corroborated",right);continue
        if not right:
            # Drive supplements ARCA; routine official purchases need not be
            # duplicated there. A partial capture is one global coverage
            # issue, not a request to inspect every already-valid ARCA row.
            a=left[0].invoice
            if a.receiver=="":finding("receiver_not_verified",left)
            elif a.residual!=ZERO:finding("arca_components_unreconciled",left)
            elif arca_complete and drive_complete:summary["arca_only_official"]+=1
            else:summary["arca_not_corroborated"]+=1
            continue
        a,b=left[0].invoice,best.invoice
        if a.receiver=="":
            finding("receiver_not_verified",left+right);continue
        if a.currency!="ARS" or b.currency!="ARS":
            finding("foreign_currency_basis_requires_review",left+right);continue
        differences=fields(a,b,("date","receiver","currency","fx","authorization","total"))
        if differences:
            finding("identity_amount_conflict",left+right,differences);continue
        if a.residual!=ZERO:
            finding("arca_components_unreconciled",left+right);continue
        if best.method=="native":
            differences=fields(a,b,("net","vat","other"))
            if differences or a.untaxed!=ZERO or a.exempt!=ZERO:
                finding("component_conflict_or_unverified",left+right,differences);continue
            state="native_fields_matched"
        else:
            state="qr_identity_total_matched"
        summary[state]+=1
        matches.append(dict(state=state,arca=left[0].ref.public(),drive=[r.ref.public() for r in right]))
    return dict(counts=dict(sorted(summary.items())),exceptions=exceptions,matched_refs=matches,
                matched_documentary=summary["native_fields_matched"]+summary["qr_identity_total_matched"],
                unique_arca=len(official),unique_drive_candidates=len(other))


def review_packet(private_dir,source_dir,manifest_bytes,*,today=None,expected_scope=None,expected_arca_sha256=None,policy_dir=None):
    if today is None:today=datetime.now(TZ).date()
    out=dict(mode="PURCHASE_DRIVE_DOCUMENTARY_ONLY",disposition="source_or_scope_unverified",
             policy="pending",coverage_verified=False,authority_verified=False,**FLAGS)
    try:
        require(type(manifest_bytes) is bytes and 0<len(manifest_bytes)<=MAX_MANIFEST and type(today) is date)
        m=read_unique_json(manifest_bytes)
        require(exact_keys(m,{"format","client","profile","cuit","period","policy_sha256","arca","drive"})
                and m["format"]==FORMAT and digest(m["policy_sha256"]))
        owner=owner_id(m["cuit"]);period=_period(m["period"]);require(period<today.strftime("%Y-%m"))
        if expected_scope is not None:
            require((m["client"],m["profile"],owner,period)==expected_scope)
        if expected_arca_sha256 is not None:require(digest(expected_arca_sha256))
        registry_dir=policy_dir if policy_dir is not None else private_dir
        policy_bytes=read_private(registry_dir,POLICY_NAME,limit=MAX_MANIFEST)
        require(pin(policy_bytes)==m["policy_sha256"])
        policy=policy_for_client(policy_bytes,client=m["client"],profile=m["profile"],owner=owner)
        out["policy"]=policy["decision"];out["policy_sha256"]=pin(policy_bytes)
        if policy["decision"]=="pending":
            return dict(out,disposition="confirm_client_source_policy")
        if policy["decision"]=="official_only":
            require(m["arca"] is None and m["drive"] is None)
            return dict(out,disposition="drive_not_required_explicit")
        if m["arca"] is None or m["drive"] is None:
            return dict(out,disposition="missing_source_capture")
        a_day,provenance=_capture(m["arca"],period,today)
        if expected_arca_sha256 is not None:
            require(provenance=="official_zip" and m["arca"]["file"]["sha256"]==expected_arca_sha256)
        d_day,folder_complete,missing_items=_drive_capture(m["drive"],policy["folder_id"],period,today)
        acquisition_transport=None
        if "acquisition_evidence" in m["drive"]:
            from am_hub_fiscal_drive_acquisition import verify_acquisition_evidence
            proof=_read_bytes(source_dir,m["drive"]["acquisition_evidence"],limit=MAX_MANIFEST)
            acquisition_transport=verify_acquisition_evidence(proof,m,policy["folder_id"])
        arca_bytes=_read_bytes(source_dir,m["arca"]["file"],limit=10_000_000)
        # Original filename capture timestamp must match asserted day.
        from am_hub_fiscal_iva_raw_classification import _capture_date
        copy_issues=[]
        if provenance=="official_zip":
            _capture_date(arca_bytes,period,a_day)
            arca=read_arca(arca_bytes,owner,period)
        else:
            arca=read_arca_drive_copy(arca_bytes,owner,period,row_issues=copy_issues)
        require(len(arca)+len(copy_issues)<=MAX_DOCUMENTS)
        drive=[];issues=[dict(reason=reason,refs=[ref.public()],fields=[]) for reason,ref in copy_issues];partial=not folder_complete;packet_bytes=len(arca_bytes)
        if missing_items:
            issues.append(dict(reason="enumerated_files_not_captured",
                               refs=[Ref(m["drive"]["enumeration_sha256"],0).public()],fields=[]))
        per_file_names={m["arca"]["file"]["name"].casefold()}
        for file in m["drive"]["files"]:
            spec=file["file"]
            if provenance=="drive_copy_xlsx" and spec==m["arca"]["file"]:
                require(file["mime"]=="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                issues.append(dict(reason="arca_copy_not_independent",refs=[Ref(pin(arca_bytes),0).public()],fields=[]))
                continue
            require(spec["name"].casefold() not in per_file_names)
            per_file_names.add(spec["name"].casefold())
            data=_read_bytes(source_dir,spec)
            packet_bytes+=len(data);require(packet_bytes<=MAX_PACKET_BYTES)
            if provenance=="drive_copy_xlsx" and pin(data)==pin(arca_bytes):
                require(file["mime"]=="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                issues.append(dict(reason="arca_copy_not_independent",refs=[Ref(pin(arca_bytes),0).public()],fields=[]))
                continue
            require(pin(data)!=pin(arca_bytes))
            docs,errors,incomplete=source_evidence(data,file["mime"],owner,period)
            drive.extend(docs);require(len(drive)<=MAX_DOCUMENTS)
            issues.extend(dict(reason=reason,refs=[ref.public()],fields=[]) for reason,ref in errors)
            partial|=incomplete
        comparable_cutoff=a_day==d_day
        arca_complete=provenance=="official_zip" and m["arca"]["coverage"]=="complete" and comparable_cutoff
        drive_complete=not partial and comparable_cutoff
        report=reconcile(arca,drive,arca_complete=arca_complete,drive_complete=drive_complete)
        if not comparable_cutoff:
            issues.append(dict(reason="capture_cutoff_mismatch",refs=[Ref(m["drive"]["enumeration_sha256"],0).public()],fields=[]))
        if not arca_complete:
            issues.append(dict(reason="arca_coverage_not_independent_or_partial",refs=[Ref(pin(arca_bytes),0).public()],fields=[]))
        if not drive_complete:
            issues.append(dict(reason="drive_coverage_partial",refs=[Ref(m["drive"]["enumeration_sha256"],0).public()],fields=[]))
        report["exceptions"].extend(issues)
        issues_by=Counter(i["reason"] for i in issues)
        report["counts"].update({k:report["counts"].get(k,0)+v for k,v in sorted(issues_by.items())})
        # Re-read policy, not merely metadata, before giving even the local
        # review result; do not persist or infer new permissions.
        require(read_private(registry_dir,POLICY_NAME,limit=MAX_MANIFEST)==policy_bytes)
        return dict(out,disposition="review_exceptions" if report["exceptions"] or not arca_complete or not drive_complete
                    else "documentary_comparison_only",period=period,policy_sha256=pin(policy_bytes),
                    same_capture_day=comparable_cutoff,acquisition_transport=acquisition_transport,arca_provenance=provenance,arca_sha256=pin(arca_bytes),source_covers_arca_asserted=arca_complete,
                    source_covers_drive_asserted=drive_complete,enumerated_files=len(m["drive"]["files"]),missing_captured_items=missing_items,
                    **report)
    except Exception:
        # No actual file names, fiscal IDs, amounts, OCR/PDF text or reason
        # exceptions are written into logs or returned from malformed packets.
        return out
