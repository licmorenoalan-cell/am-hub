"""Read-only extraction of ARBA's public local-IIBB ordinary monthly timetable.
Annual DDJJ/optional regime tables are never mapped to monthly obligations.
"""
from datetime import date
from hashlib import sha256
from html.parser import HTMLParser
from urllib.request import Request,build_opener
import re
import unicodedata

from am_hub_fiscal_calendar_comarb_capture import _NoRedirect
from am_hub_fiscal_calendar_publications import _expand

URL="https://web.arba.gov.ar/vencimientos-contribuyentes-locales"
MAX_HTML=2_000_000
MONTHS=("ene","feb","mar","abr","may","jun","jul","ago","sep","oct","nov","dic")
GROUPS=([0,1],[2,3],[4,5],[6,7],[8,9])


def _text(value):
    return " ".join("".join(c for c in unicodedata.normalize("NFKD",value.casefold()) if not unicodedata.combining(c)).split())


def _need(ok):
    if not ok:raise ValueError("public_table_unverified")


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.title=None;self.heading=None;self.heading_tag=None
        self.head_parts=[];self.titles=[];self.tables=[];self.table=None;self.row=None;self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag in ("h2","h3") and self.table is None:
            self.heading_tag=tag;self.head_parts=[]
        if tag=="table":
            _need(self.table is None);self.table=[]
        elif tag=="tr" and self.table is not None:
            _need(self.row is None);self.row=[]
        elif tag in ("td","th") and self.row is not None:
            _need(self.cell is None);a=dict(attrs);_need(a.get("rowspan","1")=="1" and a.get("colspan","1")=="1");self.cell=[]
    def handle_data(self,data):
        if self.heading_tag:self.head_parts.append(data)
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag==self.heading_tag:
            heading=_text(" ".join(self.head_parts));self.heading_tag=None
            if tag=="h2":self.title=heading;self.titles.append(heading)
            else:self.heading=heading
        if tag in ("td","th") and self.cell is not None:
            self.row.append(_text(" ".join(self.cell)));self.cell=None
        elif tag=="tr" and self.row is not None:
            _need(self.cell is None);self.table.append(self.row);self.row=None
        elif tag=="table" and self.table is not None:
            _need(self.row is None);self.tables.append((self.title,self.heading,self.table));self.table=None


def _due(raw,year,index):
    month=index+1 if index<12 else 1;due_year=year+(index==12)
    m=re.fullmatch(r"(\d{1,2})/(\d{1,2})/(20\d{2})",raw)
    if m:
        d,mon,y=map(int,m.groups());_need(mon==month and y==due_year);return date(y,mon,d).isoformat()
    # ARBA explicitly publishes dd-month under the annual heading. The final
    # rollover needs an explicit four-digit year in the table itself.
    m=re.fullmatch(r"(\d{1,2})-([a-z]{3})",raw)
    _need(bool(m) and index<12 and m.group(2)==MONTHS[month-1]);return date(year,month,int(m.group(1))).isoformat()


def capture_arba(html_bytes,*,as_of):
    base=dict(disposition="HOLD",external_actions=0,writer_enabled=False,requires_independent_review=True)
    try:
        _need(type(html_bytes) is bytes and 0<len(html_bytes)<=MAX_HTML and type(as_of) is date)
        p=_Tables();p.feed(html_bytes.decode("utf-8"));p.close();_need(p.table is None)
        candidates=[(t,h,rows) for t,h,rows in p.tables if t and h and re.fullmatch(r"vencimientos 20\d{2} - iibb contribuyentes locales",t) and re.fullmatch(r"pago mensual 20\d{2}",h)]
        _need(len(candidates)==1);title,heading,rows=candidates[0];year=int(heading[-4:]);_need(str(year) in title and as_of.year-1<=year<=as_of.year+1)
        _need(len(rows)==6 and all(len(r)==13 for r in rows))
        _need(rows[0][0]=="terminacion del cuit" and rows[0][1:]==[f"anticipo {i}o" for i in range(1,13)])
        entries=[]
        for digits,row in zip(GROUPS,rows[1:]):
            _need(row[0]==f"{digits[0]}-{digits[1]}")
            for period,raw in enumerate(row[1:],1):
                entries.append(dict(impuesto="IIBB",obligacion="MENSUAL",jurisdiccion="BUENOS AIRES",regimen="local_general",periodo=f"{year}-{period:02d}",terminaciones=digits.copy(),vencimiento=_due(raw,year,period),replaces={}))
        return dict(base,disposition="extracted_arba_monthly_only",evidence_sha256=sha256(html_bytes).hexdigest(),source_url=URL,period_year=str(year),rows=entries)
    except Exception:return dict(base,reason="arba_table_or_scope_unverified")


def fetch_arba():
    r=Request(URL,headers={"Accept":"text/html","User-Agent":"AMHub-Public-Fiscal-Calendar-Review/1"},method="GET")
    with build_opener(_NoRedirect()).open(r,timeout=30) as response:
        _need(response.status==200 and response.geturl()==URL)
        size=response.headers.get("Content-Length");_need(size is None or 0<int(size)<=MAX_HTML)
        data=response.read(MAX_HTML+1);_need(0<len(data)<=MAX_HTML and (size is None or len(data)==int(size)))
        return data


def compare_arba_capture(catalog,capture):
    base=dict(disposition="HOLD",external_actions=0,writer_enabled=False)
    if capture.get("disposition")!="extracted_arba_monthly_only":return dict(base,reason="arba_capture_unverified")
    try:
        now=_expand(catalog);counts={"matched":0,"new":0,"conflict":0};changes=[]
        for r in capture["rows"]:
            for digit in r["terminaciones"]:
                key=("IIBB","MENSUAL","BUENOS AIRES",r["periodo"],digit);old=now.get(key);prior=old["vencimiento"] if old else None;value=r["vencimiento"]
                label="matched" if prior==value else "new" if old is None else "conflict";counts[label]+=1
                if label!="matched":changes.append(dict(key=key,prior=prior,extracted=value,disposition=label))
        return dict(base,disposition="public_comparison_only",source_url=URL,evidence_sha256=capture["evidence_sha256"],period_year=capture["period_year"],counts=counts,public_differences=changes,requires_independent_review=True)
    except Exception:return dict(base,reason="arba_comparison_unverified")
