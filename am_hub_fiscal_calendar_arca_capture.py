"""Anonymous official Agenda General de Vencimientos month-only observation.

The public query form is not a fiscal portal transaction. Exact observed
response regime/layout only; no revisions inferred, cards, or writes.
"""
from calendar import monthrange
from datetime import date, datetime
from hashlib import sha256
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import re
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPCookieProcessor

from am_hub_fiscal_calendar_comarb_capture import _NoRedirect
from am_hub_fiscal_calendar_publications import _expand, _sha, _day
from am_hub_tax_calendar import shift_period

FORM = "https://seti.afip.gob.ar/av/seleccionVencimientos.do"
RESULT = "https://seti.afip.gob.ar/av/viewVencimientos.do"
LIMIT = 2_000_000
MONTHS = ("Enero","Febrero","Marzo","Abril","Mayo","Junio","Julio","Agosto","Septiembre","Octubre","Noviembre","Diciembre")
TAXES = ("IMPUESTO AL VALOR AGREGADO", "REGIMENES NACIONALES DE LA SEGURIDAD SOCIAL Y OBRAS SOCIALES",
         "REGIMEN SIMPLIFICADO PARA PEQUEÑOS CONTRIBUYENTES - MONOTRIBUTO")
IVA = ("IVA","MENSUAL","NACIONAL")
AUTONOMOS = ("AUTONOMOS","MENSUAL","NACIONAL")
MONO = ("MONOTRIBUTO","MENSUAL","NACIONAL")
TARGETS = {IVA:(TAXES[0],"Sujetos pasivos del impuesto.","iva_ri",("0-1","2-3","4-5","6-7","8-9")),
           AUTONOMOS:(TAXES[1],"Trabajadores autónomos.","autonomos_general",("0-1-2-3","4-5-6","7-8-9")),
           MONO:(TAXES[2],"Personas físicas y sucesiones indivisas.","monotributo_general",("todos",))}
HEADER_ROWS = {
    IVA:[["Impuesto",TAXES[0],"Ley N° 23.349"],
         ["Sujeto",TARGETS[IVA][1],"R.G. N° 715, art.1° Ley N° 23.349, art.4°"],
         ["Tipo de Régimen","Régimen General","R.G. N° 715"],
         ["Aplicativo/s",'Servicio web "PORTAL IVA"',"R.G. N° 3711, art.3° R.G. N° 2210, art. 5°"],
         ["Formulario/s","F. 2051",""]],
    AUTONOMOS:[["Impuesto",TAXES[1],"Ley N° 24.241"],
         ["Descripción del Régimen","SISTEMA INTEGRADO DE JUBILACIONES Y PENSIONES - TRABAJADORES AUTONOMOS","R.G. N° 2217"],
         ["Sujeto",TARGETS[AUTONOMOS][1],"R.G. N° 2217, art.1°"],
         ["Tipo de Régimen","Régimen General","R.G. N° 2217, art.1°"]],
    MONO:[["Impuesto",TAXES[2],"Ley N° 24.977"],
          ["Sujeto",TARGETS[MONO][1],"R.G. N° 4309"],
          ["Tipo de Régimen","Régimen General",""]],
}
OBLIGATION = {
    IVA:("Presentación del formulario de declaración jurada y el respectivo disquete e ingreso del saldo resultante, correspondiente a:","R.G. N° 715, art.7°"),
    AUTONOMOS:("Determinación e ingreso de aportes y contribuciones al Régimen Nacional de la Seguridad Social, correspondientes a:","R.G. N° 2217, Capítulo E R.G. N° 1307, Anexo"),
    MONO:("Ingreso del impuesto y, de corresponder, las cotizaciones personales fijas de la obligación mensual de:",""),
}


def _need(ok):
    if not ok:raise ValueError("arca_public_response_unverified")


def _month(period):
    _need(type(period) is str and re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])",period))
    y,m=map(int,period.split("-"))
    return date(y,m,1),date(y,m,monthrange(y,m)[1])


def _period_label(period):
    d,_=_month(period)
    return f"{MONTHS[d.month-1]}/{d.year}"


def _text(parts):
    return " ".join(" ".join(parts).split())


class _Tables(HTMLParser):
    """Preserve immediate nested date table in its parent cell (never adjacency)."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[];self.tables=[];self.title=[];self.title_parts=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if self.stack or (tag=="table" and a.get("class") in ("tabla-form","tabla-form-vencimientos")) or (tag=="td" and a.get("class")=="tit"):
            _need(len(a)==len(attrs) and not any(k in a for k in ("hidden","style","aria-hidden")))
        if tag=="td" and a.get("class")=="tit" and not self.stack:
            _need(self.title_parts is None);self.title_parts=[]
        if tag=="table":
            cls=a.get("class")
            if not self.stack and cls not in ("tabla-form","tabla-form-vencimientos"):return
            _need(cls=="tabla-fecha" if self.stack else cls in ("tabla-form","tabla-form-vencimientos"))
            child=dict(cls=cls,rows=[],row=None,cell=None)
            if self.stack:
                parent=self.stack[-1]
                _need(parent["cell"] is not None)
                parent["cell"]["tables"].append(child)
            self.stack.append(child)
        elif self.stack:
            t=self.stack[-1]
            if tag=="tr":
                _need(t["row"] is None and t["cell"] is None);t["row"]=[]
            elif tag in ("td","th"):
                _need(t["row"] is not None and t["cell"] is None)
                t["cell"]=dict(parts=[],tables=[],cls=a.get("class"),span=a.get("rowspan","1"))
            elif tag in ("script","style","iframe","object","template","noscript","svg") and any(t["cls"] in ("tabla-form-vencimientos","tabla-form","tabla-fecha") for t in self.stack):
                raise ValueError()
    def handle_data(self,data):
        if self.title_parts is not None:self.title_parts.append(data)
        if self.stack and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"]["parts"].append(data)
    def handle_endtag(self,tag):
        if not self.stack:
            if tag=="td" and self.title_parts is not None:
                title=_text(self.title_parts);self.title_parts=None
                if title.startswith("Vencimientos Seleccionados"):self.title.append(title)
            return
        t=self.stack[-1]
        if tag in ("td","th"):
            _need(t["cell"] is not None and t["row"] is not None)
            cell=t["cell"];cell["text"]=_text(cell.pop("parts"));t["row"].append(cell);t["cell"]=None
        elif tag=="tr":
            _need(t["cell"] is None and t["row"] is not None);t["rows"].append(t["row"]);t["row"]=None
        elif tag=="table":
            _need(t["cell"] is None and t["row"] is None);self.tables.append(self.stack.pop())


def _rows(table):
    return [[c["text"] for c in row] for row in table["rows"]]


def _plain(row):
    return all(not c["tables"] for c in row)


def _date_rows(cell, groups, first, last):
    _need(cell["text"]=="" and len(cell["tables"])==1)
    t=cell["tables"][0];r=_rows(t)
    _need(t["cls"]=="tabla-fecha" and all(_plain(row) for row in t["rows"]) and
          len(r)==len(groups)+1 and r[0]==["Terminación de CUIT","Fecha de Vencimiento"] and
          all(len(row)==2 and all(c["cls"]==("titulo-fecha" if i==0 else "td-fecha") and c["span"]=="1" for c in row)
              for i,row in enumerate(t["rows"])))
    out=[]
    for group,row in zip(groups,r[1:]):
        _need(len(row)==2 and row[0]==group and re.fullmatch(r"[0-9]{2}/[0-9]{2}/20[0-9]{2}",row[1]))
        d=datetime.strptime(row[1],"%d/%m/%Y").date()
        _need(first<=d<=last and d.strftime("%d/%m/%Y")==row[1])
        out.append((list(range(10)) if group=="todos" else [int(x) for x in group.split("-")],d.isoformat()))
    return out


def _target(table,route,due_month,first,last):
    header=HEADER_ROWS[route];rows=table["rows"];texts=_rows(table)
    _need(texts[:len(header)]==header and all(_plain(r) for r in rows[:len(header)]) and
          all([c["cls"] for c in r]==["grilla-titulo","grilla-dato-titulo" if i==0 else "grilla-dato","grilla-dato-norma"] and
              all(c["span"]=="1" for c in r) for i,r in enumerate(rows[:len(header)])))
    body=rows[len(header):]
    # February/August recategorization may precede the ordinary monthly row.
    # Only the observed exact label/semester context is recognized; never map
    # recategorization to a monthly date.
    if route==MONO and len(body)==4:
        _need(first.month in (2,8))
        semester=f"2º semestre del año {first.year-1}" if first.month==2 else f"1º semestre del año {first.year}"
        _need([c["text"] for c in body[0]]==["Tipo de obligación","Recategorización semestral en el Régimen Simplificado: "+semester,"Ley N° 24.977,Anexo, art.9°"]
               and body[0][0]["span"]=="4" and _plain(body[0]) and len(body[1])==2 and body[1][1]["text"]=="" and _plain(body[1][1:]))
        _date_rows(body[1][0],("todos",),first,last)
        body=body[2:];expected_label=[]
    else:
        expected_label=["Tipo de obligación"]
    _need(len(body)==2 and len(body[0])==2+len(expected_label) and len(body[1])==2
          and _plain(body[0]) and _plain(body[1][1:]) and body[1][1]["text"]=="")
    if expected_label:_need(body[0][0]["span"]=="2")
    fiscal_period=due_month if route==MONO else shift_period(due_month,-1)
    label,norm=OBLIGATION[route]
    _need([c["text"] for c in body[0]]==expected_label+[label+" "+_period_label(fiscal_period),norm])
    values=_date_rows(body[1][0],TARGETS[route][3],first,last)
    return [dict(impuesto=route[0],obligacion=route[1],jurisdiccion=route[2],regimen=TARGETS[route][2],
                 periodo=fiscal_period,terminaciones=digits,vencimiento=due,replaces={}) for digits,due in values]


def capture_arca(raw,*,due_month,as_of):
    """Return exact three ordinary regime rows, or HOLD (no partial dates)."""
    base=dict(disposition="HOLD",writer_enabled=False,requires_independent_review=True,revision_effect_verified=False,source_authority_verified=False)
    try:
        _need(type(raw) is bytes and 0<len(raw)<=LIMIT and type(as_of) is date)
        first,last=_month(due_month)
        _need(as_of.year-1<=first.year<=as_of.year+1)
        p=_Tables();p.feed(raw.decode("iso-8859-1"));p.close();_need(not p.stack and len(p.title)==1)
        # Actual response declares Latin-1 but renders one replacement char in
        # the update title. Accept only the exact observed variants.
        stamp=re.fullmatch(r"Vencimientos Seleccionados - Informaci(?:ó|ï¿½)n actualizada al ([A-Z][a-z]{2} [A-Z][a-z]{2} [ 0-9][0-9]? [0-9]{2}:[0-9]{2}:[0-9]{2} ART 20[0-9]{2})",p.title[0])
        _need(stamp is not None)
        # Locale-independent English server stamp; check weekday and date.
        weekday,month,day,clock,zone,year=stamp[1].split()
        months=("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec")
        h,m,s=map(int,clock.split(":"))
        published=datetime(int(year),months.index(month)+1,int(day),h,m,s)
        _need(("Mon","Tue","Wed","Thu","Fri","Sat","Sun")[published.weekday()]==weekday and published.date()<=as_of)
        criteria=[t for t in p.tables if t["cls"]=="tabla-form" and _rows(t) and _rows(t)[0]==["Criterios de Selección"]]
        _need(len(criteria)==1 and all(_plain(r) for r in criteria[0]["rows"]))
        _need(_rows(criteria[0])==[["Criterios de Selección"],["Fecha de vencimiento","Desde "+first.strftime("%d/%m/%Y"),"Hasta "+last.strftime("%d/%m/%Y")],
                                 ["Terminación de CUIT","Todos"],["Impuesto"," ".join(TAXES)]])
        rows=[]
        for route,(tax,subject,regime,groups) in TARGETS.items():
            targets=[t for t in p.tables if t["cls"]=="tabla-form-vencimientos" and
                     any(len(r)>=2 and r[:2]==["Impuesto",tax] for r in _rows(t)) and
                     any(len(r)>=2 and r[:2]==["Sujeto",subject] for r in _rows(t))]
            _need(len(targets)==1)
            rows.extend(_target(targets[0],route,due_month,first,last))
        return dict(base,disposition="extracted_arca_ordinary_monthly_only",source_url=RESULT,form_url=FORM,
                    due_month=due_month,agenda_updated_at_art=published.isoformat(),observed_on=as_of.isoformat(),
                    evidence_sha256=sha256(raw).hexdigest(),rows=rows)
    except Exception:return dict(base,reason="arca_response_layout_or_scope_unverified")


class _Form(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.forms=[];self.inputs=[];self.selects={};self.current=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="form" and a.get("name")=="consultaVencimientoForm":self.forms.append((a.get("method"),a.get("action")))
        elif tag=="input":self.inputs.append(a.get("name"))
        elif tag=="select":self.current=a.get("name")
        elif tag=="option" and self.current:self.selects.setdefault(self.current,[]).append(a.get("value"))
    def handle_endtag(self,tag):
        if tag=="select":self.current=None


def fetch_arca_month(due_month):
    """One anonymous month query using the observed public form, no redirect."""
    first,last=_month(due_month)
    opener=build_opener(_NoRedirect(),HTTPCookieProcessor(CookieJar()))
    def read(url,data=None):
        request=Request(url,data=data,headers={"User-Agent":"AMHub-Public-Fiscal-Calendar-Review/1","Accept":"text/html",
                                               **({"Referer":FORM} if data else {})})
        with opener.open(request,timeout=30) as response:
            _need(response.status==200 and response.geturl()==url and response.headers.get_content_type()=="text/html"
                  and response.headers.get_content_charset()=="iso-8859-1")
            length=response.headers.get("Content-Length")
            _need(length is None or 0<int(length)<=LIMIT)
            raw=response.read(LIMIT+1)
            _need(0<len(raw)<=LIMIT and (length is None or len(raw)==int(length)))
            return raw
    p=_Form();p.feed(read(FORM).decode("iso-8859-1"));p.close()
    _need(len(p.forms)==1 and p.forms[0][0]=="post" and re.fullmatch(r"/av/viewVencimientos.do(?:;jsessionid=[A-Za-z0-9._-]+)?",p.forms[0][1])
          and p.inputs.count("fechaVDesde")==p.inputs.count("fechaVHasta")==1 and
          p.selects.get("terminacionCuit")==["Todos",*map(str,range(10))]
          and all(p.selects.get("impuestosASeleccionar",[]).count(x)==1 for x in ("1","2","14")))
    query=urlencode([("fechaVDesde",first.strftime("%d/%m/%Y")),("fechaVHasta",last.strftime("%d/%m/%Y")),
                     ("terminacionCuit","Todos"),*(("impuestosSeleccionados",x) for x in ("1","2","14"))]).encode()
    return read(RESULT,query)


def compare_arca_capture(catalog,capture):
    """Compare exact extracted digit slots, no catalog application."""
    base=dict(disposition="HOLD",writer_enabled=False,requires_independent_review=True,source_authority_verified=False,revision_effect_verified=False)
    try:
        _need(capture["disposition"]=="extracted_arca_ordinary_monthly_only" and capture["source_url"]==RESULT
              and capture["form_url"]==FORM and _sha(capture["evidence_sha256"]))
        first,last=_month(capture["due_month"])
        current=_expand(catalog);counts=dict(matched=0,new=0,conflict=0);changes=[];seen=set()
        _need(type(capture["rows"]) is list and len(capture["rows"])==9)
        for row in capture["rows"]:
            route=tuple(row[k] for k in ("impuesto","obligacion","jurisdiccion"))
            _,_,regime,groups=TARGETS[route]
            expected_period=capture["due_month"] if route==MONO else shift_period(capture["due_month"],-1)
            allowed=[list(range(10)) if g=="todos" else [int(x) for x in g.split("-")] for g in groups]
            _need(row["periodo"]==expected_period and row["regimen"]==regime and
                  type(row["terminaciones"]) is list and all(type(d) is int for d in row["terminaciones"])
                  and row["terminaciones"] in allowed and first<=_day(row["vencimiento"])<=last)
            for digit in row["terminaciones"]:
                key=(*route,expected_period,digit)
                _need(key not in seen);seen.add(key)
                before=current[key]["vencimiento"] if key in current else None
                after=row["vencimiento"];label="matched" if before==after else "new" if before is None else "conflict"
                counts[label]+=1
                if label!="matched":changes.append(dict(key=key,prior=before,extracted=after,disposition=label))
        _need(sum(counts.values())==30)
        return dict(base,disposition="public_comparison_only",counts=counts,public_differences=changes,
                    source_url=RESULT,evidence_sha256=capture["evidence_sha256"],due_month=capture["due_month"],
                    agenda_updated_at_art=capture["agenda_updated_at_art"])
    except Exception:return dict(base,reason="arca_comparison_unverified")
