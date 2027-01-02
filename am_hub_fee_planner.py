"""Read-only monthly professional fee preview. No writer, invoice or transmission API."""
from collections import defaultdict
from dataclasses import dataclass, asdict
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from hashlib import sha256
import json
import re
import unicodedata

from am_hub_fee_ipc import OfficialIPC, URL

@dataclass(frozen=True)
class Terms:
    client: str
    billing_from: str
    base_month: str
    base_amount: str
    currency: str
    adjustment: str
    first_adjustment: str
    lag_months: int
    rounding: str
    full_first_month: bool
    verified: bool
    reference: str
    active: bool
    billing_to: str

@dataclass(frozen=True)
class InvoiceCheck:
    client: str
    period: str
    status: str
    observed: date
    reference: str
    proof: str

class Hold(ValueError):
    pass

def _name(v):
    return " ".join(unicodedata.normalize("NFKC",v).casefold().split()) if isinstance(v,str) else ""

def _month(v):
    if not isinstance(v,str) or not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])",v):raise Hold("Período no verificable.")
    y,m=map(int,v.split("-"));return y*12+m-1

def _month_text(n):
    return f"{n//12:04d}-{n%12+1:02d}"

def _reference(s):
    return isinstance(s,str) and 4<=len(s.strip())<=240 and all(c.isprintable() for c in s)

def _amount(s):
    if not isinstance(s,str) or not re.fullmatch(r"[0-9]{1,10}(\.\d{1,2})?",s):raise Hold("Importe contractual no verificado.")
    value=Decimal(s)
    if value<=0:raise Hold("Importe contractual no verificado.")
    return value

def _job(client,period):
    return sha256(json.dumps(["AMHUB_OWN_FEES_MONTH_V1",client,period],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

def _quoted(terms, target, ipc, today):
    if terms.verified is not True or terms.active is not True or not _reference(terms.reference):
        raise Hold("Falta abono activo y acuerdo contractual revisado.")
    if terms.currency not in ("ARS","USD") or terms.rounding not in ("CENTAVO","PESO") or (terms.currency=="USD" and terms.rounding!="CENTAVO"):
        raise Hold("Moneda o redondeo contractual pendiente.")
    base=_month(terms.base_month)
    begin=_month(terms.billing_from)
    end=_month(terms.billing_to) if terms.billing_to else None
    if begin>target or base>target or (end is not None and (end<begin or target>end)):
        raise Hold("Fuera del período contractual aprobado.")
    amount=_amount(terms.base_amount)
    quantum=Decimal("0.01") if terms.rounding=="CENTAVO" else Decimal("1")
    if amount.quantize(quantum,rounding=ROUND_HALF_UP)!=amount:
        raise Hold("Importe base no coincide con redondeo contractual.")
    if terms.adjustment=="FIJO":
        if terms.first_adjustment or terms.lag_months!=0:raise Hold("Regla fija contradictoria.")
        return amount,(),()
    if terms.adjustment!="IPC_TRIMESTRAL_COMPUESTO" or terms.currency!="ARS" or type(terms.lag_months) is not int or terms.lag_months not in (1,2):
        raise Hold("Ajuste contractual no admitido o no verificado.")
    first=_month(terms.first_adjustment)
    if first!=base+3:raise Hold("Trimestre base/primer ajuste no coincide.")
    if (target-base)>36:raise Hold("Revisar vigencia del importe base.")
    used=[]; sources=[]
    with localcontext() as ctx:
        ctx.prec=40
        for effective in range(first,target+1,3):
            last=effective-terms.lag_months
            entries=[]
            for month in range(last-2,last+1):
                p=_month_text(month)
                matches=[x for x in ipc if type(x) is OfficialIPC and x.period==p]
                if len(matches)!=1:raise Hold("IPC oficial de trimestre incompleto o duplicado.")
                x=matches[0]
                if (not URL.fullmatch(x.source) or not re.fullmatch(r"[a-f0-9]{64}",x.digest)
                    or type(x.published) is not date or x.published>today or x.published.strftime("%Y-%m")<=p
                    or not isinstance(x.percent,Decimal) or not x.percent.is_finite() or not Decimal("-100")<x.percent<=Decimal("100")):
                    raise Hold("IPC oficial de trimestre no verificable.")
                entries.append(x);used.append(p);sources.append(x.source)
            for x in entries:amount*=Decimal(1)+x.percent/100
            amount=amount.quantize(quantum,rounding=ROUND_HALF_UP)
        if not amount.is_finite() or amount<=0 or amount>Decimal("999999999999"):raise Hold("Importe ajustado fuera de límite.")
    return amount,tuple(used),tuple(sources)

def preview_batch(*,role,allowed,clients,ledger,terms,checks,ipc,period,today,inventory_complete=False):
    """Only explicit master/terms/evidence; deterministic read-only plan, no issuer."""
    if role!="admin_general" or inventory_complete is not True:raise PermissionError("Previsión reservada a administración general.")
    if type(today) is not date:raise Hold("Reloj no verificable.")
    target=_month(period)
    current=_month(today.strftime("%Y-%m"))
    if any(not isinstance(r,dict) or not _name(r.get("cliente")) for r in (*clients,*ledger)):
        raise Hold("Inventario con cliente sin identidad verificable.")
    master=defaultdict(list)
    for row in clients:
        name=row.get("cliente")
        if isinstance(name,str) and name in allowed:master[_name(name)].append(row)
    result=[]; revisions={}
    for normalized,rows in sorted(master.items()):
        names=sorted({r["cliente"] for r in rows})
        name=names[0]
        entry={"Cliente":name,"Mes servicio":period,"Fecha emisión propuesta":today.isoformat(),
               "Honorario previsto":None,"Moneda":"","Estado":"HOLD","Motivo":"","Comprobante":"No verificado",
               "IPC períodos":"","Fuente IPC":""}
        # Never infer candidates from historical fees or alias. A single
        # batch key per exact client/service period across service rows.
        if len(rows)!=1 or not normalized or name.strip()!=name or any(_name(r.get("cliente"))==normalized and r.get("cliente")!=name for r in clients):
            entry["Motivo"]="Cuenta duplicada o alias ambiguo.";result.append(entry);continue
        if _name(rows[0].get("estado")) not in ("activo","activa"):
            entry["Estado"]="No corresponde";entry["Motivo"]="Cliente no activo.";result.append(entry);continue
        if target>=current:
            entry["Motivo"]="Mes de servicio aún no cerrado.";result.append(entry);continue
        try:
            start=date.fromisoformat(rows[0].get("fecha_inicio",""))
            if start.isoformat()!=rows[0]["fecha_inicio"]:raise ValueError
            start_month=_month(start.strftime("%Y-%m"))
        except (ValueError,TypeError,KeyError):
            entry["Motivo"]="Alta del cliente no verificada.";result.append(entry);continue
        if start_month>target:
            entry["Estado"]="No corresponde";entry["Motivo"]="El alta es posterior al mes de servicio.";result.append(entry);continue
        # Existing account entries are conservative duplicate evidence,
        # regardless of payment status, concept spelling, issue month or currency.
        same=[r for r in ledger if _name(r.get("cliente"))==normalized]
        if any(r.get("cliente")!=name for r in same):
            entry["Motivo"]="Alias en cuenta corriente; conciliar.";result.append(entry);continue
        if any(not isinstance(r.get("mes"),str) or not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])",r["mes"]) for r in same):
            entry["Motivo"]="Movimiento con período no verificable; conciliar.";result.append(entry);continue
        existing=[r for r in same if r["mes"]==period]
        cv=[c for c in checks if type(c) is InvoiceCheck and _name(c.client)==normalized and c.period==period]
        checked=None
        if len(cv)==1 and cv[0].client==name and cv[0].observed==today and _reference(cv[0].reference):
            c=cv[0]
            if (c.status in ("EMITIDA","NC") and _reference(c.proof)) or (c.status=="NO_EMITIDA" and not c.proof):
                checked=c
        if checked is not None and checked.status=="EMITIDA":
            entry["Estado"]="Ya emitida · declaración revisada";entry["Comprobante"]="Original declarado";entry["Motivo"]="No repetir la emisión.";result.append(entry);continue
        if checked is not None and checked.status=="NC":
            entry["Comprobante"]="Nota de crédito declarada";entry["Motivo"]="Conciliar original y NC; no emitir automáticamente.";result.append(entry);continue
        if existing:
            entry["Comprobante"]="Registro en cuenta corriente (no prueba oficial)";entry["Motivo"]="Ya existe movimiento del mes; conciliar antes de emitir.";result.append(entry);continue
        tt=[x for x in terms if type(x) is Terms and _name(x.client)==normalized]
        if len(tt)!=1 or tt[0].client!=name:
            entry["Motivo"]="Acuerdo de abono ausente, duplicado o alias.";result.append(entry);continue
        t=tt[0]
        try:
            if _month(t.billing_from)<start_month:raise Hold("Inicio contractual anterior al alta.")
            if target==start_month and start.day!=1 and t.full_first_month is not True:raise Hold("Primer mes parcial sin importe completo confirmado.")
            amount,months,sources=_quoted(t,target,ipc,today)
            entry.update({"Honorario previsto":str(amount),"Moneda":t.currency,"IPC períodos":", ".join(months),
                          "Fuente IPC":"; ".join(sources)})
        except (Hold,InvalidOperation,TypeError,ValueError) as exc:
            entry["Motivo"]=str(exc) if isinstance(exc,Hold) else "Acuerdo o importe no verificable.";result.append(entry);continue
        if checked is None or checked.status!="NO_EMITIDA":
            entry["Motivo"]="Falta consulta actual de comprobantes propios para descartar emisión previa."
        else:
            entry["Comprobante"]="No emitida · consulta declarada"
            entry["Estado"]="Lista para revisión"
            entry["Motivo"]="Requiere aprobación humana y verificación oficial antes de emitir."
            # Separate identity from revision. Changing terms/evidence never
            # generates a second period key, but requires a fresh approval.
            key=_job(name,period)
            bound=[asdict(x) for x in sorted((v for v in ipc if type(v) is OfficialIPC and v.period in months),key=lambda v:v.period)]
            payload=["AMHUB_OWN_FEES_REVIEW_V1",key,rows[0],asdict(t),asdict(checked),bound,str(amount)]
            revisions[key]=sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),default=str).encode()).hexdigest()
        result.append(entry)
    # Private deterministic identifiers retained only for review, never rendered.
    return {"rows":result,"keys":tuple(revisions),"revisions":revisions,"execution":False}
