"""Read-only exact public INDEC monthly report adapter. No credentials or projections."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
import io
import re
import ssl
import urllib.request

MONTHS = ("enero","febrero","marzo","abril","mayo","junio","julio","agosto","septiembre","octubre","noviembre","diciembre")
URL = re.compile(r"https://www\.indec\.gob\.ar/uploads/informesdeprensa/ipc_(\d{2})_(\d{2})[A-F0-9]{10}\.pdf")
MAX = 15_000_000

@dataclass(frozen=True)
class OfficialIPC:
    period: str
    percent: Decimal
    published: date
    source: str
    digest: str

class IPCUnavailable(ValueError):
    pass

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):
        return None

def _period(month,year):
    return f"{int(year):04d}-{MONTHS.index(month.casefold())+1:02d}"

def _parse_report(content, url, today):
    """Accept only the observed current report layout and independent reference date."""
    from pypdf import PdfReader
    try:
        filename=URL.fullmatch(url)
        if not filename or not isinstance(content,bytes) or len(content)>MAX or not content.startswith(b"%PDF-"):
            raise ValueError
        reader=PdfReader(io.BytesIO(content))
        if not 5<=len(reader.pages)<=50 or reader.is_encrypted:raise ValueError
        def text(i):
            return " ".join((reader.pages[i].extract_text() or "").split())
        m="|".join(MONTHS)
        title=re.findall(r"Índice de precios al consumidor \(IPC\) ("+m+r") de (20\d{2})",text(0),re.I)
        coverage=re.findall(r"Índice de precios al consumidor\. Cobertura nacional ("+m+r") de (20\d{2})",text(1),re.I)
        if len(title)!=1 or len(coverage)!=1 or _period(*title[0])!=_period(*coverage[0]):raise ValueError
        release=re.findall(r"Buenos Aires, (\d{1,2}) de ("+m+r") de (20\d{2})",text(2),re.I)
        if len(release)!=1:raise ValueError
        d,month,y=release[0]; published=date(int(y),MONTHS.index(month.casefold())+1,int(d))
        period=_period(*title[0])
        if published>today or published.strftime("%Y-%m")<=period or (published.month,published.year%100)!=(int(filename[1]),int(filename[2])):raise ValueError
        figures=re.findall(r"El nivel general del Índice de precios al consumidor \(IPC\) representativo del total de hogares del país registró en ("+m+r") una variación de (-?\d{1,3},\d{1,2})% con relación al mes anterior",text(4),re.I)
        if len(figures)!=1 or figures[0][0].casefold()!=title[0][0].casefold():raise ValueError
        percent=Decimal(figures[0][1].replace(",","."))
        if not Decimal("-100")<percent<=Decimal("100"):raise ValueError
        return OfficialIPC(period,percent,published,url,sha256(content).hexdigest())
    except Exception:
        raise IPCUnavailable("IPC oficial no verificable en el informe.") from None

def fetch_report(url,today):
    """One explicit read of an exact report URL; no redirects, tokens or private data."""
    if not isinstance(url,str) or not URL.fullmatch(url):raise IPCUnavailable("Fuente INDEC no admitida.")
    try:
        # Public documents only: use the host's normal HTTPS trust/proxy
        # configuration, never attach customer metadata or authorization.
        opener=urllib.request.build_opener(_NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        with opener.open(urllib.request.Request(url,headers={"Accept":"application/pdf","Cache-Control":"no-store"}),timeout=8) as r:
            if r.geturl()!=url:raise ValueError
            raw=r.read(MAX+1)
        return _parse_report(raw,url,today)
    except Exception:
        raise IPCUnavailable("IPC oficial no disponible o formato no verificable.") from None
