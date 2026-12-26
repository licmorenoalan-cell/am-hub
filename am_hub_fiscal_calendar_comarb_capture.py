"""Read-only public COMARB annual SIFERE annex extraction.

No implicit enrollment, interpretation of amendments, private inputs or writes.
First supported source: official annual PDF. Corrections and changed layout HOLD.
"""
from datetime import date
from hashlib import sha256
from io import BytesIO
import re
import unicodedata
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from pypdf import PdfReader

from am_hub_fiscal_calendar_publications import MAX_EVIDENCE,FORMAT,compile_publications,_expand
import json

MONTHS=("enero","febrero","marzo","abril","mayo","junio","julio","agosto","septiembre","octubre","noviembre","diciembre")
GROUPS=([0,1,2],[3,4,5],[6,7],[8,9])


def _text(value):
    norm=unicodedata.normalize("NFKD",value.casefold())
    return " ".join("".join(c for c in norm if not unicodedata.combining(c)).replace("–","-").split())


def _require(value,reason):
    if not value:raise ValueError(reason)


def _date(value):
    day,month,year=map(int,value.split("/"));return date(year,month,day).isoformat()


def _parse_pages(pages):
    _require(type(pages) is list and 2<=len(pages)<=8 and all(type(x) is str and len(x)<100000 for x in pages),"pdf_pages")
    text=_text("\n".join(pages[:-1])); annex=_text(pages[-1]);
    def matches(pattern,value,reason):
        found=re.findall(pattern,value);_require(len(found)==1,reason);return found[0]
    number,decision_year=matches(r"resolucion general ca n\.?[\s°o]* (\d{1,3})/(20\d{2})",text,"resolution_identity")
    annual_year=matches(r"articulo 1o?\.?-? establecese para el periodo fiscal (20\d{2})",text,"annual_scope")
    _require("formularios cm03 y cm04" in text and "sistema sifere" in annex,"form_scope")
    _require(f"anexo resolucion general ca n.° {number}/{decision_year}" in annex or re.search(rf"anexo resolucion general ca n\.?[\s°o]* {number}/{decision_year}",annex),"annex_identity")
    _require(f"vencimientos {annual_year}" in annex and "0 a 2 3 a 5 6 a 7 8 a 9" in annex,"annex_header")
    pattern=r"\b(\d{1,2})o?\s+([a-z]+)\s+(\d{2}/\d{2}/20\d{2})\s+(\d{2}/\d{2}/20\d{2})\s+(\d{2}/\d{2}/20\d{2})\s+(\d{2}/\d{2}/20\d{2})"
    records=re.findall(pattern,annex);_require(len(records)==12,"annex_rows")
    result=[]
    for i,(index,name,*dates) in enumerate(records,1):
        _require(int(index)==i and name==MONTHS[i-1],"month_identity")
        period=f"{annual_year}-{i:02d}"
        expected_due_month=i+1 if i<12 else 1;expected_due_year=int(annual_year)+(i==12)
        for digits,raw in zip(GROUPS,dates):
            parsed=_date(raw);calendar_date=date.fromisoformat(parsed)
            _require(calendar_date.year==expected_due_year and calendar_date.month==expected_due_month,"due_month_context")
            result.append(dict(impuesto="IIBB",obligacion="CM03",jurisdiccion="COMARB",regimen="convenio_multilateral",periodo=period,terminaciones=digits.copy(),vencimiento=parsed,replaces={}))
    cyear,day,month,year=matches(r"formulario cm05-? correspondiente al periodo fiscal (20\d{2}) operara el (\d{1,2}) de ([a-z]+) de (20\d{2})",text,"annual_cm05_scope")
    _require(int(cyear)==int(annual_year)-1 and int(year)==int(annual_year) and month in MONTHS,"cm05_year")
    cm05=dict(impuesto="IIBB",obligacion="CM05",jurisdiccion="COMARB",regimen="convenio_multilateral_anual",periodo=cyear,terminaciones=list(range(10)),vencimiento=date(int(year),MONTHS.index(month)+1,int(day)).isoformat(),replaces={})
    return dict(resolution=f"{number}/{decision_year}",period_year=annual_year,rows=result,cm05=cm05,cm04_supported_by_norm=True)


def _official_pdf_url(source_url):
    _require(type(source_url) is str,"input_shape")
    u=urlsplit(source_url)
    _require(u.scheme=="https" and u.hostname in {"www.ca.gob.ar","ca.gob.ar"} and not u.username and not u.password and u.port in (None,443) and not u.query and not u.fragment and re.fullmatch(r"/resoluciones-comarb/send/\d+-20\d{2}/\d+-rg-\d+-vencimientos-sifere-20\d{2}",u.path,re.I),"official_annex_url")
    return u


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def fetch_annual_comarb(source_url):
    """One bounded GET to an exact public annex URL; never follows redirects."""
    _official_pdf_url(source_url)
    request=Request(source_url,headers={"Accept":"application/pdf","User-Agent":"AMHub-Public-Fiscal-Calendar-Review/1"},method="GET")
    with build_opener(_NoRedirect()).open(request,timeout=30) as response:
        _require(response.status==200 and response.geturl()==source_url,"public_fetch_identity")
        size=response.headers.get("Content-Length")
        _require(size is None or 0<int(size)<=MAX_EVIDENCE,"public_fetch_size")
        data=response.read(MAX_EVIDENCE+1)
        _require(0<len(data)<=MAX_EVIDENCE and (size is None or len(data)==int(size)),"public_fetch_size")
        _require(data.startswith(b"%PDF-"),"public_pdf_format")
        return data


def compare_public_capture(catalog,capture):
    """Compare extracted rows to catalog without certifying or applying them."""
    base=dict(disposition="HOLD",external_actions=0,writer_enabled=False)
    if capture.get("disposition")!="extracted_annual_schedule_only":return dict(base,reason="annual_capture_unverified")
    try:
        current=_expand(catalog);counts={"matched":0,"new":0,"conflict":0};details=[]
        for row in capture["rows"]+[capture["cm05"]]:
            for digit in row["terminaciones"]:
                key=tuple(row[k] for k in ("impuesto","obligacion","jurisdiccion","periodo"))+(digit,)
                old=current.get(key);before=old.get("vencimiento") if old else None;after=row["vencimiento"]
                disposition="matched" if before==after else "new" if old is None else "conflict"
                counts[disposition]+=1
                if disposition!="matched":details.append(dict(key=key,prior=before,extracted=after,disposition=disposition))
        return dict(base,disposition="public_comparison_only",evidence_sha256=capture["evidence_sha256"],source_url=capture["source_url"],resolution=capture["resolution"],counts=counts,public_differences=details,requires_independent_review=True)
    except Exception:return dict(base,reason="catalog_comparison_unverified")


def capture_annual_comarb(pdf_bytes,*,source_url,as_of):
    """Extract public dates from exact bytes, not certify enactment/publication."""
    base=dict(disposition="HOLD",external_actions=0,writer_enabled=False,requires_independent_review=True)
    try:
        _require(type(pdf_bytes) is bytes and 0<len(pdf_bytes)<=MAX_EVIDENCE and pdf_bytes.startswith(b"%PDF-"),"pdf_bytes")
        _require(type(source_url) is str and type(as_of) is date,"input_shape")
        u=_official_pdf_url(source_url)
        reader=PdfReader(BytesIO(pdf_bytes),strict=True)
        _require(not reader.is_encrypted and 2<=len(reader.pages)<=8,"pdf_pages")
        parsed=_parse_pages([p.extract_text(extraction_mode="layout") for p in reader.pages])
        _require(u.path.lower().endswith(f"-vencimientos-sifere-{parsed['period_year']}") and 0<=int(parsed['period_year'])-as_of.year<=1,"annex_year")
        return dict(base,disposition="extracted_annual_schedule_only",source_url=source_url,evidence_sha256=sha256(pdf_bytes).hexdigest(),**parsed)
    except ValueError as e:
        # Never return source-derived exceptions as diagnostic output.
        return dict(base,reason="annual_layout_or_scope_unverified")
    except Exception:return dict(base,reason="annual_pdf_unverified")


def propose_reviewed_comarb_publication(catalog,pdf_bytes,*,source_url,as_of,published_on,verified_evidence_sha256,include_cm05=False):
    """Use independent exact evidence review to compile public candidate, never write.

    `published_on` is the separately corroborated official publication date,
    not the resolution signature date printed in the PDF.
    """
    base=dict(disposition="HOLD",external_actions=0,writer_enabled=False)
    capture=capture_annual_comarb(pdf_bytes,source_url=source_url,as_of=as_of)
    if capture["disposition"]!="extracted_annual_schedule_only":return dict(base,reason=capture.get("reason"))
    if type(include_cm05) is not bool or type(verified_evidence_sha256) is not str or verified_evidence_sha256!=capture["evidence_sha256"]:
        return dict(base,reason="independent_publication_review_required")
    manifest=dict(format=FORMAT,source_id="comarb",publication_id="COMARB-RG-"+capture["resolution"].replace("/","-"),kind="annual",url=source_url,norma="RG CA "+capture["resolution"],published_on=published_on,reviewed_on=as_of.isoformat(),evidence_sha256=capture["evidence_sha256"],entries=capture["rows"]+([capture["cm05"]] if include_cm05 else []))
    return compile_publications(catalog,[(json.dumps(manifest).encode(),pdf_bytes)],as_of=as_of)
