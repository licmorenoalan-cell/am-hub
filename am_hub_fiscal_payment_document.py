"""Exact observed VEP print identities; an issued VEP never proves payment."""
from dataclasses import dataclass
from datetime import date,datetime
from decimal import Decimal
from typing import Optional
import re

from am_hub_fiscal_iva_local_check import field,normalized
from am_hub_fiscal_onboarding import validate_cuit

MONEY=r"(?:0|[1-9][0-9]{0,15}|[1-9][0-9]{0,2}(?:\.[0-9]{3})+),[0-9]{2}"
ID=r"\d{2}-?\d{8}-?\d"
# Only two explicitly observed native line-item codes. Do not infer other
# provincial tax codes from the jurisdiction name or settlement amount.
TYPES={
    ("IVA","NACIONAL"):("ARCA","arca - otros pagos","arca","30","iva","NACIONAL"),
    ("IIBB","COMARB"):("SIFERE CONVENIO MULTILATERAL","convenio multilateral - solo pago","cm-sop","5825","cm gcba","901"),
}


@dataclass(frozen=True)
class PrintedVep:
    cuit:str
    period:str
    ref:str
    tax_code:str
    jurisdiction:str
    concept:str
    subconcept:str
    amount:Decimal
    generated_at:datetime
    expires:date
    printed_pending:bool=True


def _need(ok):
    if not ok:raise ValueError("native_vep_unverified")


def _one(label,pattern,text,*,colon=True):
    # Count labels before matching value; malformed duplicates cannot be
    # ignored just because their value is invalid.
    ending=r"[ \t]*:" if colon else r"(?:[ \t]*:|[ \t]+)"
    _need(len(re.findall(r"(?m)^[ \t]*"+label+ending,text))==1)
    return field(r"^[ \t]*"+label+r"[ \t]*"+(":" if colon else ":?")+r"[ \t]*"+pattern+r"[ \t]*$",text)


def obligation_code(text,label):
    """Native VEP/acuse code, allowing the actually observed wrapped label."""
    t=normalized(text)
    _need(len(re.findall(r"(?m)^[ \t]*"+label+r"[ \t]*:",t))==1)
    code=field(r"^[ \t]*"+label+r"[ \t]*:[ \t]*(\d{1,3})[ \t]*(?:-[ \t]*)?obligacion(?:[ \t]+|[ \t]*\n[ \t]*)mensual/anual[ \t]*$",t)
    _need(code=="19")
    return code


def parse_native_vep(text,route,*,observed_on):
    """Read the native ARCA IVA / SIFERE GCBA single-item print only.

    The "pendiente de pago" wording is the print's state, not a live
    account query. Expiry is distinct from the legal tax deadline.
    """
    _need(route in TYPES and type(observed_on) is date and isinstance(text,str) and 0<len(text)<=100_000)
    issuer,payment_type,prefix,code,tax_label,juris=TYPES[route]
    value=normalized(text)
    _need(bool(re.search(r"(?m)^[ \t]*(?:vep|volante electronico de pago)[ \t]*$",value)))
    warning=field(r"^[ \t]*atencion[ \t]*:[ \t]*este vep esta pendiente de pago y expira (hoy|en[ \t]+\d{1,4}[ \t]+dia(?:s|/s)?)[ \t]*\.?[ \t]*$",value)
    # No new supported paid-receipt layout: ambiguous payment language
    # or state statements cannot be mistaken for the observed VEP print.
    _need(not re.search(r"(?m)^[ \t]*(?:estado de pago|pago acreditado|comprobante de pago|fecha de pago|imputacion de pago)\b",value))
    reference=_one(r"nro\.[ \t]*vep",r"([0-9]{7,24})",value)
    actual_issuer=_one("organismo recaudador",r"([^\n]+?)",value)
    _need(actual_issuer.strip()==issuer.casefold())
    actual_type=_one("tipo de pago",r"([^\n]+?)",value)
    _need(actual_type.strip()==payment_type)
    reduced=_one("descripcion reducida",r"([^\n]+?)",value).strip()
    holder=validate_cuit(_one("cuit",r"("+ID+r")",value))
    period=_one("periodo",r"(20\d{2}-(?:0[1-9]|1[0-2]))",value)
    _need(re.fullmatch(re.escape(prefix)+r"[ \t]*"+period[5:]+"/"+period[2:4],reduced) is not None)
    concept=obligation_code(value,"concepto");subconcept=obligation_code(value,"subconcepto")
    _one("generado por el usuario",r"([^\n]{1,128})",value)
    day,clock=_one("fecha generacion",r"(20\d{2}-\d{2}-\d{2})[ \t]+hora[ \t]*:[ \t]*(\d{2}:\d{2}:\d{2})",value)
    generated=datetime.fromisoformat(day+"T"+clock)
    expires=date.fromisoformat(_one("dia de expiracion",r"(20\d{2}-\d{2}-\d{2})",value))
    _need(period<generated.date().isoformat()[:7] and generated.date()<=observed_on and expires>=generated.date())
    # The exact observed same-day print uses 'expira hoy'; bind that
    # wording to the printed generation date, never the review date or a
    # live payment/debt state. Do not infer from other relative phrases.
    if warning=="hoy":_need(expires==generated.date())
    if route==("IIBB","COMARB"):
        _one("nro inscripcion",r"([^\n]{1,128})",value)
        # Native case has a second label TIPO PAGO without 'de'; never
        # use it as the previously validated semantic Tipo de Pago.
        _need(_one("tipo pago",r"(\d{3})",value)=="000")
    elif re.search(r"(?m)^[ \t]*(?:nro inscripcion|tipo pago)\s*:",value):
        raise ValueError("unexpected_provincial_fields")
    # Only one item and a separately labelled total; the observed line
    # may contain monetary symbol/spacing but other amounts are excluded.
    raw_line=field(r"^[ \t]*"+re.escape(tax_label)+r"[ \t]*\("+code+r"\)[ \t]+\$?[ \t]*("+MONEY+r")[ \t]*$",value)
    raw_total=_one("importe total a pagar",r"\$?[ \t]*("+MONEY+r")",value,colon=False)
    _need(len(re.findall(r"(?<![0-9.,])"+MONEY+r"(?![0-9.,])",value))==2)
    amount=Decimal(raw_total.replace(".","").replace(",","."))
    _need(Decimal(raw_line.replace(".","").replace(",","."))==amount and amount>0)
    return PrintedVep(holder,period,reference,code,juris,concept,subconcept,amount,generated,expires)


@dataclass(frozen=True)
class NativePaidReceipt:
    cuit:str
    period:str
    vep_ref:str
    tax_code:str
    jurisdiction:str
    concept:str
    subconcept:str
    amount:Decimal
    filing_ref:Optional[str]
    payment_ref:str
    paid_at:datetime


def parse_native_paid_receipt(text,route,*,observed_on):
    """Observed single-tax ARCA/SIFERE bank receipt, not current imputation.

    Distinct from a generated VEP print, and intentionally rejects consolidated
    receipts which do not identify the sub-VEP's period and amount. The receipt
    document must subsequently be matched to the exact prior filing and VEP.
    No bank-account or control-code value is retained in the parsed object.
    """
    _need(route in TYPES and type(observed_on) is date and isinstance(text,str) and 0<len(text)<=100_000)
    issuer,_,prefix,code,tax_label,juris=TYPES[route]
    value=normalized(text)
    _need(not re.search(r"\b(?:vep consolidado|subveps|vcon#|volante electronico de pago|este vep esta pendiente de pago)\b",value)
          and not re.search(r"(?m)^[ \t]*(?:fecha generacion|dia de expiracion|importe total a pagar|acuse de recibo|estado de pago|imputacion de pago)\b",value)
          and not re.search(r"(?m)^[ \t]*(?:(?:estado|resultado)[ \t]*:[ \t]*)?(?:anulad[oa]|rechazad[oa]|revertid[oa]|reversad[oa]|pendiente(?: de pago)?)[ \t]*$",value))
    headers=(r"^[ \t]*vep[ \t]*$",r"^[ \t]*comprobante de pago[ \t]*$",r"^[ \t]*datos del vep[ \t]*:[ \t]*$",r"^[ \t]*datos del comprobante de pago[ \t]*:[ \t]*$")
    ordered=[]
    for label in headers:
        matches=list(re.finditer(label,value,re.M));_need(len(matches)==1);ordered.append(matches[0].start())
    _need(ordered==sorted(ordered) and len(set(ordered))==4)
    # Required labels must occur once globally and in their native section.
    vep_section=value[ordered[2]:ordered[3]];payment_section=value[ordered[3]:]
    def checked(section,label,pattern,**kw):
        actual=_one(label,pattern,value,**kw)
        _need(_one(label,pattern,section,**kw)==actual)
        return actual
    reference=checked(vep_section,r"nro\.[ \t]*vep",r"([0-9]{7,24})")
    _need(checked(vep_section,"organismo recaudador",r"([^\n]+?)")==issuer.casefold())
    iva=route==("IVA","NACIONAL")
    _need(checked(vep_section,"tipo de pago",r"([^\n]+?)")==("iva - saldo dj" if iva else "convenio multilateral - solo pago"))
    reduced=checked(vep_section,"descripcion reducida",r"([^\n]+?)")
    holder=validate_cuit(checked(vep_section,"cuit",r"("+ID+r")"))
    period=checked(vep_section,"periodo",r"(20\d{2}-(?:0[1-9]|1[0-2]))")
    _need(reduced==("iva dj" if iva else prefix)+period[5:]+"/"+period[2:4])
    concept=obligation_code(value,"concepto");subconcept=obligation_code(value,"subconcepto")
    _need(obligation_code(vep_section,"concepto")==concept and obligation_code(vep_section,"subconcepto")==subconcept)
    filing_ref=None
    if iva:
        # Exact real PDF line break: the transaction appears on the FIRST
        # line, with the wrapped 'nro:' label on the next line, after it.
        label=r"^[ \t]*generado desde la presentacion de dj[ \t]+([0-9]{7,24})[ \t]*\n[ \t]*nro:[ \t]*$"
        filing_ref=field(label,value);_need(field(label,vep_section)==filing_ref)
        _need(len(re.findall(r"(?m)^[ \t]*generado desde la presentacion de dj\b",value))==1
              and not re.search(r"(?m)^[ \t]*(?:nro inscripcion|tipo pago)[ \t]*:",value))
    else:
        _need(not re.search(r"(?m)^[ \t]*generado desde la presentacion de dj\b",value))
        checked(vep_section,"nro inscripcion",r"([^\n]{1,128})")
        _need(checked(vep_section,"tipo pago",r"(\d{3})")=="000")
    checked(vep_section,"generado por el usuario",r"([^\n]{1,128})")
    line=r"^[ \t]*"+re.escape(tax_label)+r"[ \t]*\("+code+r"\)[ \t]+\$[ \t]*("+MONEY+r")[ \t]*$"
    raw_line=field(line,value);_need(field(line,vep_section)==raw_line)
    _need(checked(payment_section,"entidad de pago",r"(interbanking|banelco)") in {"interbanking","banelco"})
    _need(checked(payment_section,"medio de pago",r"(homebanking-efectivo)")=="homebanking-efectivo")
    checked(payment_section,"debito en cuenta del banco",r"([^\n]{1,128})")
    ref=checked(payment_section,r"nro\.[ \t]*de transaccion",r"([0-9]{10,12})")
    checked(payment_section,"codigo de control",r"([0-9]{6})")
    day,clock=checked(payment_section,"fecha de pago",r"(20\d{2}-\d{2}-\d{2})[ \t]+hora[ \t]*:[ \t]*(\d{2}:\d{2}:\d{2})")
    paid=datetime.fromisoformat(day+"T"+clock)
    raw_total=checked(payment_section,"importe pagado",r"\$[ \t]*("+MONEY+r")",colon=False)
    _need(len(re.findall(r"(?<![0-9.,])"+MONEY+r"(?![0-9.,])",value))==2)
    amount=Decimal(raw_total.replace(".","").replace(",","."))
    distinct={reference.lstrip('0'),ref.lstrip('0')}
    _need(len(distinct)==2 and '' not in distinct and (filing_ref is None or
          (filing_ref.lstrip('0') not in distinct and bool(filing_ref.lstrip('0')))))
    _need(Decimal(raw_line.replace(".","").replace(",","."))==amount and amount>0
          and period<paid.date().isoformat()[:7] and paid.date()<=observed_on)
    return NativePaidReceipt(holder,period,reference,code,juris,concept,subconcept,amount,filing_ref,ref,paid)
