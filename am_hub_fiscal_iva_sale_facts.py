"""Build ordinary single-activity sale facts from original native PDF bytes.

This is the source-to-proposal adapter, not a tax writer. Exact current
registration and a durable, scope-approved operation criterion are inputs.
Invoice item concepts and tax components are read, not copied from ARCA raw
or inferred from an amount/supplier. Every output remains a private proposal.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import base64
import json
import re
from urllib.parse import urlsplit, unquote

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_documentary_replay import MONEY_RAW
from am_hub_fiscal_iva_recurrence import (
    PacketFiles, scope, closed_period, iso_day, exact_keys, digest, specimen, require, RecurrenceHold,
    canonical_hash, read_profile, raw_inventory, _objective_exception, _flags, FACTS, RULE, MAX_PACKET,
)
from am_hub_fiscal_drive_purchases import (_pdf_groups, native_pdf_invoice, parse_qr,
                                          printed_qr_conflict, _money_label)
from am_hub_fiscal_onboarding import validate_cuit

FORMAT = "AMHUB-IVA-SALE-FACTS-BUILD-1"
DOCUMENTS = "AMHUB-IVA-SALE-DOCUMENT-SNAPSHOT-1"
POLICY = "AMHUB-IVA-SOLE-ACTIVITY-SALES-POLICY-1"
APPROVAL = "AMHUB-IVA-SOLE-ACTIVITY-SALES-APPROVAL-1"
MAX_DOCS = 5000
CENT=Decimal("0.01")
ZERO=Decimal("0.00")
RATES={"2,5%":Decimal("2.5"),"5%":Decimal(5),"10,5%":Decimal("10.5"),
       "21%":Decimal(21),"27%":Decimal(27)}
MONTHS=("enero","febrero","marzo","abril","mayo","junio","julio","agosto","septiembre",
        "octubre","noviembre","diciembre")
OPERATIONS={"sale_goods","sale_services","sale_rental"}
TEMPLATE_TOKENS={"period","month_year","month_slash_year"}
HEADER=re.compile(r"c[oó]digo producto\s*/\s*servicio cantidad u\. medida precio unit\. % bonif\.? subtotal "
                  r"al[ií]cuota iva subtotal c/iva",re.I)
STOP=re.compile(r"^\s*(?:Importe (?:Otros Tributos|Neto Gravado|Total)\s*:|CAE\s*N[°º]\s*:|"
                r"Fecha de Vto\. de CAE\s*:|Comprobante Autorizado\s*$)",re.I)


def normalize(value):
    require(type(value) is str and 0<len(value)<=240 and not any(ord(c)<32 and c not in "\t" for c in value),
            "concept_text")
    normalized=" ".join(value.casefold().split())
    require(normalized and len(normalized)<=240,"concept_text")
    return normalized


def _period_tokens(period):
    year,month=period.split("-")
    return {"period":period,"month_year":f"{MONTHS[int(month)-1]} {year}",
            "month_slash_year":f"{month}/{year}"}


def template(value,period):
    original=normalize(value)
    parts=re.findall(r"\{([^{}]+)\}",original)
    require(all(x in TEMPLATE_TOKENS for x in parts),"criterion_template")
    expanded=original
    for key,val in _period_tokens(period).items():
        expanded=expanded.replace("{"+key+"}",val)
    require("{" not in expanded and "}" not in expanded and len(expanded)>=4,"criterion_template")
    return original,expanded


def _arg_money(value,places=2):
    require(type(value) is str and
            re.fullmatch(r"(?:0|[1-9][0-9]{0,12}|[1-9][0-9]{0,2}(?:\.[0-9]{3})+),[0-9]{1,"+
                         str(places)+r"}",value) is not None,"invoice_line_format")
    result=Decimal(value.replace(".","").replace(",","."))
    require(result.is_finite() and ZERO<=result<Decimal("10000000000000"),"invoice_line_format")
    return result


def _round(value):
    return value.quantize(CENT,rounding=ROUND_HALF_UP)


def _decimal_string(value):
    return f"{value:.2f}"


@dataclass(frozen=True)
class Line:
    code: str
    concept: str
    qty: Decimal
    unit: str
    price: Decimal
    discount: Decimal
    net: Decimal
    rate: Decimal
    vat: Decimal
    gross: Decimal

    def canonical(self):
        return (self.code,self.concept,str(self.qty.normalize()),self.unit,
                _decimal_string(self.price),_decimal_string(self.discount),_decimal_string(self.net),
                _decimal_string(self.rate),_decimal_string(self.vat),_decimal_string(self.gross))


def _line(text, *, wrapped_otros_unit=False):
    cells=re.split(r"[ \t]{2,}",text.strip())
    # Layout uses separate Code and Product/Service columns. A blank code
    # yields eight non-empty cells in pypdf's layout extraction. No guessing
    # the boundaries of a wrapped or otherwise collapsed description.
    require(len(cells) in (8,9),"invoice_line_layout")
    code=""
    if len(cells)==9:
        code=cells.pop(0)
        require(re.fullmatch(r"[A-Za-z0-9_.-]{1,24}",code),"invoice_item_code")
    concept,qty,unit,price,discount,net,rate,gross=cells
    concept=normalize(concept);unit=normalize(unit)
    if wrapped_otros_unit:
        require(unit=="otras","invoice_unit_continuation")
        unit="otras unidades"
    require(re.fullmatch(r"[a-záéíóúñ0-9²³ /.-]{1,40}",unit),"invoice_unit")
    q=_arg_money(qty,3);p=_arg_money(price);d=_arg_money(discount)
    n=_arg_money(net);g=_arg_money(gross)
    require(q>ZERO and p>ZERO and ZERO<=d<100 and n>ZERO,"invoice_line_arithmetic")
    rate=rate.strip()
    require(re.fullmatch(r"(?:[0-9]{1,2})(?:[,.][0-9]{1,2})?%",rate),"invoice_rate")
    r=Decimal(rate[:-1].replace(",","."))
    require(r in RATES.values(),"invoice_rate")
    vat=_round(n*r/100)
    require(_round(q*p*(Decimal(100)-d)/100)==n and _round(n+vat)==g and vat>ZERO,
            "invoice_line_arithmetic")
    return Line(code,concept,q,unit,p,d,n,r,vat,g)


def invoice_lines(text):
    """Only the explicit native A invoice item-table layout.

    The header may put 'IVA Subtotal c/IVA' on its next line. All intervening
    nonblank lines must parse. Multi-line concept or unknown adjustments are
    exceptions rather than truncation.
    """
    require(type(text) is str and 0<len(text)<=200_000,"invoice_text")
    rows=text.splitlines()
    starts=[]
    for i,row in enumerate(rows):
        normalized=" ".join(row.split())
        if HEADER.fullmatch(normalized):
            starts.append((i,i+1))
        elif i+1<len(rows):
            joined=normalized+" "+" ".join(rows[i+1].split())
            if (normalized.casefold().endswith(("alicuota","alícuota")) and HEADER.fullmatch(joined)):
                starts.append((i,i+2))
    require(len(starts)==1,"invoice_item_header")
    output=[];stopped=False
    index=starts[0][1]
    while index<len(rows):
        row=rows[index];index+=1
        if not row.strip():continue
        if STOP.match(row):
            stopped=True;break
        # The narrow ARCA native layout sometimes wraps the unit "otras
        # unidades" at its own column. Accept only this exact aligned
        # continuation, never arbitrarily join description/amount lines.
        wrapped=False
        cells=list(re.finditer(r"\S(?:.*?\S)?(?=[ \t]{2,}|$)",row))
        if len(cells) in (8,9):
            unit_cell=cells[3 if len(cells)==9 else 2]
            if unit_cell.group().casefold()=="otras":
                look=index
                while look<len(rows) and not rows[look].strip():look+=1
                if look<len(rows):
                    continuation=rows[look]
                    if (continuation.strip().casefold()=="unidades" and
                        abs(len(continuation)-len(continuation.lstrip())-unit_cell.start())<=2):
                        wrapped=True;index=look+1
                require(wrapped,"invoice_unit_continuation")
        output.append(_line(row,wrapped_otros_unit=wrapped))
        require(len(output)<=100,"invoice_item_count")
    require(output and stopped,"invoice_item_table_incomplete")
    return tuple(output)


def _qr_recipient(url):
    """Read only a candidate receiver locally; strict parse_qr validates it."""
    uri=urlsplit(url)
    require(uri.scheme=="https" and uri.netloc in ("www.arca.gob.ar","www.afip.gob.ar") and
            uri.path=="/fe/qr/" and uri.query.startswith("p=") and not uri.fragment,"invoice_qr")
    b64=unquote(uri.query[2:]);require(len(b64)<=4096,"invoice_qr")
    payload=base64.b64decode(b64,validate=True);require(0<len(payload)<=2048,"invoice_qr")
    obj=read_unique_json(payload)
    v=obj.get("nroDocRec")
    require(type(v) is int,"invoice_qr")
    return validate_cuit(str(v))


def _printed_receiver(text):
    hits={x.replace("-","") for x in re.findall(r"CUIT\s+(?:del\s+)?[Rr]eceptor\s*:\s*([0-9-]{11,13})\b",text)}
    if hits:
        require(len(hits)==1,"invoice_receiver")
        return validate_cuit(next(iter(hits)))
    return None


def _serial_hint(text,owner):
    """A conservative hint only to prevent choosing a contradictory copy."""
    values={x.replace("-","") for x in re.findall(r"(?<![0-9])(?:[0-9]{11}|[0-9]{2}-[0-9]{8}-[0-9])(?![0-9])",text)}
    typ=set(re.findall(r"\bCOD\.\s*([0-9]{1,3})\b",text,re.I))
    pvnum=set(re.findall(r"Punto de Venta\s*:\s*([0-9]{1,5})\s+Comp\.\s*Nro\.?\s*:\s*([0-9]{1,8})\b",text,re.I))
    if owner in values and len(typ)==len(pvnum)==1:
        pv,num=next(iter(pvnum))
        return int(next(iter(typ))),int(pv),int(num)
    return None


@dataclass(frozen=True)
class Extracted:
    invoice: object
    lines: tuple
    document: dict
    segment: int
    qr_checked: bool
    def serial(self):
        return self.invoice.key[1:]
    def semantics(self):
        return (self.invoice.basic(),self.invoice.net,self.invoice.vat,self.invoice.other,
                tuple(x.canonical() for x in self.lines))


def _native_invoice(text,urls,available,owner,period,document,segment,*,role):
    require(type(text) is str and text.strip(),"invoice_native_text_missing")
    # A QR disagreement/ambiguous QR is never ignored. No outbound visit.
    require(len(urls)<=1 and available,"invoice_qr_unavailable_or_ambiguous")
    qr=None
    receiver=_printed_receiver(text)
    if urls:
        url=next(iter(urls));candidate=_qr_recipient(url)
        require(receiver is None or receiver==candidate,"invoice_qr_receiver_conflict")
        receiver=candidate;qr=parse_qr(url,owner=receiver,period=period)
        require(not printed_qr_conflict(text,qr),"invoice_qr_print_conflict")
    require(role in ("ventas_raw","compras_raw") and receiver is not None and
            ((receiver!=owner) if role=="ventas_raw" else (receiver==owner)),"invoice_receiver")
    # Existing native parser is oriented around the invoice receiver.
    invoice=native_pdf_invoice(text,owner=receiver,period=period,qr=qr)
    require((invoice.key[0]==owner if role=="ventas_raw" else invoice.key[0]!=owner) and
            invoice.key[1]==1 and invoice.currency=="ARS" and
            invoice.fx==1 and int(invoice.authorization)>0 and invoice.total>ZERO and
            invoice.other==ZERO and invoice.residual==ZERO,"invoice_nonordinary")
    lines=invoice_lines(text)
    require(sum((x.net for x in lines),ZERO)==invoice.net and
            sum((x.vat for x in lines),ZERO)==invoice.vat and
            sum((x.gross for x in lines),ZERO)==invoice.total,"invoice_totals_conflict")
    for label,rate in RATES.items():
        label_pattern=label.replace(",","[.,]")
        require(_money_label(text,"IVA "+label_pattern)==sum((x.vat for x in lines if x.rate==rate),ZERO),
                "invoice_displayed_rate_conflict")
    require(_money_label(text,"IVA 0%")==ZERO,"invoice_zero_rate")
    # Some native layouts omit these labels. Every cent of the gross total
    # has independently been accounted for by positive-rate item lines.
    # If an explicit label is printed it must independently say zero.
    for label in ("Importe Neto No Gravado","Importe Op. Exentas","Importe Exento"):
        if re.search(label+r"\s*:",text,re.I):
            require(_money_label(text,label)==ZERO,"invoice_nontaxed_conflict")
    return Extracted(invoice,lines,document,segment,qr is not None)


def _native_sale(text,urls,available,owner,period,document,segment):
    return _native_invoice(text,urls,available,owner,period,document,segment,role="ventas_raw")


def _raw_agreement(extracted,item,owner):
    i=extracted.invoice
    party=i.receiver if item.classification.role=="ventas_raw" else i.key[0]
    expected=dict(owner=owner,party=party,date=i.date,kind=i.key[1],pv=i.key[2],
                  number=i.key[3],authorization=i.authorization,currency=i.currency,exchange="1")
    require(canonical_hash(expected)==canonical_hash(item.identity),"document_source_identity_conflict")
    expected_tax={k:ZERO for k in MONEY_RAW}
    expected_tax.update({"Imp. Neto Gravado Total":i.net,"Total IVA":i.vat,"Imp. Total":i.total})
    for rate_label,rate in RATES.items():
        expected_tax["IVA "+rate_label]=sum((x.vat for x in extracted.lines if x.rate==rate),ZERO)
        expected_tax["Imp. Neto Gravado IVA "+rate_label]=sum((x.net for x in extracted.lines if x.rate==rate),ZERO)
    # Raw parser already verified presence and native amounts. For VAT
    # buckets only, blank and explicit zero do not add a positive component.
    for k,v in item.tax.items():
        observed=ZERO if v is None else Decimal(v)
        require(observed==expected_tax[k],"document_source_tax_conflict")


def _policy(reader,spec,s,observed,revision,activity):
    doc=reader.json(spec,limit=MAX_PACKET)
    exact_keys(doc,("format","subject","profile_revision","activity","approved_on","valid_from","valid_through",
                   "verification","approval_evidence","criteria"),"sale_policy_schema")
    require(doc["format"]==POLICY and doc["subject"]=={k:s[k] for k in ("owner","client","profile")} and
            doc["profile_revision"]==revision and doc["activity"]==activity and
            iso_day(doc["approved_on"])<=observed and doc["verification"]=="explicit_scope_approved_sole_activity_sales",
            "sale_policy_scope")
    start,end=closed_period(doc["valid_from"]),closed_period(doc["valid_through"])
    require(start<=s["period"]<=end,"sale_policy_period")
    approval=reader.json(doc["approval_evidence"],limit=65536)
    exact_keys(approval,("format","subject","profile_revision","activity","approved_on","valid_from","valid_through",
                         "criteria_sha256","verification","source_evidence"),"sale_approval_schema")
    require(approval["format"]==APPROVAL and approval["verification"]=="explicit_standing_scope_reviewed" and
            all(approval[k]==doc[k] for k in ("subject","profile_revision","activity","approved_on","valid_from","valid_through"))
            and approval["criteria_sha256"]==canonical_hash(doc["criteria"]),"sale_approval_scope_conflict")
    reader.read(approval["source_evidence"])
    require(len({doc["approval_evidence"]["sha256"],approval["source_evidence"]["sha256"],spec["sha256"]})==3,
            "sale_policy_evidence_reused")
    criteria=doc["criteria"]
    require(type(criteria) is list and 0<len(criteria)<=500,"sale_criteria_count")
    output=[];seen=set()
    for c in criteria:
        exact_keys(c,("operation","concept_templates","customer_mode","customers","allowed_rates",
                      "amount_mode","min_total","max_total","treatment_context_sha256"),"sale_criterion_schema")
        require(c["operation"] in OPERATIONS and digest(c["treatment_context_sha256"]),"sale_operation")
        templates=c["concept_templates"]
        require(type(templates) is list and 0<len(templates)<=100,"sale_concept_templates")
        mapping={}
        for value in templates:
            orig,expanded=template(value,s["period"])
            require(expanded not in mapping,"sale_duplicate_template")
            mapping[expanded]=orig
        customers=c["customers"]
        require(c["customer_mode"] in ("all_verified_customer_cuit","listed_customer_cuit") and
                type(customers) is list and len(customers)<=MAX_DOCS,"sale_customer_scope")
        if c["customer_mode"]=="all_verified_customer_cuit":
            require(not customers,"sale_customer_scope")
        else:
            require(customers and all(type(x) is str and validate_cuit(x)==x and x!=s["owner"] for x in customers)
                    and len(set(customers))==len(customers),"sale_customer_scope")
        rates=c["allowed_rates"]
        require(type(rates) is list and 0<len(rates)<=len(RATES) and len(set(rates))==len(rates) and
                all(type(x) is str and x in {_decimal_string(r) for r in RATES.values()} for x in rates),"sale_rate_scope")
        minimum=maximum=None
        if c["amount_mode"]=="explicit_total_range":
            for val in (c["min_total"],c["max_total"]):
                require(type(val) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,15})\.[0-9]{2}",val),
                        "sale_amount_scope")
            minimum,maximum=Decimal(c["min_total"]),Decimal(c["max_total"])
            require(ZERO<=minimum<=maximum,"sale_amount_scope")
        else:
            require(c["amount_mode"]=="explicit_variable_same_structure" and c["min_total"] is None and
                    c["max_total"] is None,"sale_amount_scope")
        rev=canonical_hash(c);require(rev not in seen,"sale_duplicate_criterion");seen.add(rev)
        output.append((c,mapping,set(rates),set(customers),minimum,maximum,rev))
    return doc,output,approval["source_evidence"]["sha256"]


def _criterion(criteria,extracted,*,party=None):
    matches=[]
    party=extracted.invoice.receiver if party is None else party
    for c,mapping,rates,customers,minimum,maximum,rev in criteria:
        if not all(x.concept in mapping for x in extracted.lines):
            continue
        if customers and party not in customers:
            continue
        # Do not allow a concept criterion to silently override a different
        # rate/threshold condition. Gather both eligible and scoped conflicts.
        if any(_decimal_string(x.rate) not in rates for x in extracted.lines):
            matches.append((False,"sale_criterion_rate_changed",None));continue
        if minimum is not None and not minimum<=extracted.invoice.total<=maximum:
            matches.append((False,"sale_criterion_amount_outside_scope",None));continue
        concepts=[mapping[x.concept] for x in extracted.lines]
        matches.append((True,None,(c,concepts,rev)))
    if not matches:return None,"sale_concept_or_customer_not_covered"
    if len(matches)>1:return None,"sale_criterion_ambiguous"
    good,reason,choice=matches[0]
    return (choice,None) if good else (None,reason)


def _document_records(reader,capture_spec,s,observed,*,role="ventas_raw"):
    require(role in ("ventas_raw","compras_raw"),"document_role")
    m=reader.json(capture_spec)
    exact_keys(m,("format","scope","observed_on","coverage","documents"),"sale_document_snapshot_schema")
    expected_format=DOCUMENTS if role=="ventas_raw" else "AMHUB-IVA-PURCHASE-DOCUMENT-SNAPSHOT-1"
    require(m["format"]==expected_format and scope(m["scope"])==s and iso_day(m["observed_on"])==observed and
            m["coverage"] in ("complete","partial") and type(m["documents"]) is list and
            len(m["documents"])<=MAX_DOCS,"sale_document_snapshot_scope")
    records=defaultdict(list);failed_serials=set();exceptions=[];duplicates=0;seen_names=set();seen_pins=set()
    for d in m["documents"]:
        exact_keys(d,("file","mime"),"sale_document_ref")
        specimen(d["file"]);spec=d["file"]
        require(spec["name"] not in seen_names,"sale_document_duplicate_name")
        seen_names.add(spec["name"])
        if spec["sha256"] in seen_pins:
            # Verify duplicate bytes/filename, not mere declared equality.
            reader.read(spec)
            duplicates+=1;continue
        seen_pins.add(spec["sha256"])
        try:raw=reader.read(spec)
        except RecurrenceHold as e:
            if str(e) in {"packet_volume","file_reference_conflict"}:raise
            exceptions.append({"document_sha256":spec["sha256"],"exception":"document_bytes_unverified"});continue
        except Exception:
            exceptions.append({"document_sha256":spec["sha256"],"exception":"document_bytes_unverified"});continue
        if d["mime"]!="application/pdf" or not spec["name"].lower().endswith(".pdf"):
            exceptions.append({"document_sha256":spec["sha256"],"exception":"original_text_pdf_required"});continue
        try:pages=list(_pdf_groups(raw))
        except Exception:
            exceptions.append({"document_sha256":spec["sha256"],"exception":"pdf_envelope_unverified"});continue
        for index,(text,urls,available) in enumerate(pages,1):
            try:
                doc=_native_invoice(text,urls,available,s["owner"],s["period"],spec,index,role=role)
                records[doc.serial() if role=="ventas_raw" else doc.invoice.key].append(doc)
            except RecurrenceHold as e:
                hint=_serial_hint(text,s["owner"])
                if hint is not None:failed_serials.add(hint)
                exceptions.append({"document_sha256":spec["sha256"],"segment":index,"exception":str(e)})
            except Exception:
                hint=_serial_hint(text,s["owner"])
                if hint is not None:failed_serials.add(hint)
                exceptions.append({"document_sha256":spec["sha256"],"segment":index,"exception":"native_document_unverified"})
    return records,failed_serials,exceptions,duplicates,m["coverage"]


def _factor(current,item,doc,choice,s,p,policy,approval_source):
    c,concepts,critrev=choice
    # Stable explicit concept templates, not the varying numeric/date strings.
    concept_sha256=canonical_hash({"operation":c["operation"],"concept_templates":concepts})
    f={"row_pin":item.classification.row_pin,"document":dict(doc.document),"segment":doc.segment,
       "verification":"document_identity_tax_concept_and_link_verified","identity":item.identity,
       "tax":item.tax,"activity":policy["activity"],"operation":c["operation"],"concept_sha256":concept_sha256,
       "business_link":"business","treatment_context_sha256":c["treatment_context_sha256"],"jurisdiction":"NACIONAL"}
    lineage={"basis":"explicit_scope_approved_sole_activity_sales","period":s["period"],"row_pin":f["row_pin"],
             "document_sha256":doc.document["sha256"],"segment":doc.segment,
             "native_document_fields_sha256":canonical_hash(f),
             "line_arithmetic_sha256":canonical_hash([x.canonical() for x in doc.lines]),
             "raw_sha256":current["ventas_raw"],"profile_sha256":p["profile"]["sha256"],
             "document_snapshot_sha256":p["document_snapshot"]["sha256"],"policy_sha256":p["policy"]["sha256"],
             "criterion_sha256":critrev,"approval_sha256":policy["approval_evidence"]["sha256"],
             "approval_source_sha256":approval_source,"qr_corroboration":doc.qr_checked}
    row=item.classification
    proposal={"row_pin":row.row_pin,"role":"ventas_raw","treatment":"sale_debit","reason":"business_sale",
              "source_native_vat":_decimal_string(row.native_vat),"candidate_ars":_decimal_string(row.native_vat),
              "evidence_sha256":canonical_hash(lineage),"exchange_evidence_sha256":None,"linkage_evidence_sha256":None}
    # A normalized *derived* rule can be fed to the recurrence packet after
    # preserving the explicit durable policy as the approval evidence file.
    positive=sorted(k for k,v in item.tax.items() if v is not None and Decimal(v)>ZERO)
    patt={"role":"ventas_raw","party":item.identity["party"],"kind":1,"currency":"ARS",
          "activity":f["activity"],"operation":f["operation"],"concept":concept_sha256,"business":"business",
          "treatment_context":c["treatment_context_sha256"],"positive_tax_components":positive,"jurisdiction":"NACIONAL"}
    derived={"format":RULE,"subject":policy["subject"],"profile_revision":policy["profile_revision"],
             "approved_on":policy["approved_on"],"valid_from":policy["valid_from"],"valid_through":policy["valid_through"],
             "verification":"explicit_standing_criterion_verified","pattern":patt,"treatment":"sale_debit",
             "reason":"business_sale","amount_mode":c["amount_mode"],"min_total":c["min_total"],"max_total":c["max_total"],
             "approval_evidence":p["policy"]}
    return f,{"classification":proposal,"operation":c["operation"],"lineage":lineage},derived


def build_sale_facts(directory,packet_bytes,*,today=None,include_private_facts=False):
    """Discover exact current sales and propose their sole-activity treatment.

    Default output contains opaque pins and no invoice identities/concepts.
    Explicit private-facts mode returns normalized records needed for the
    recurrence reader; never send that artifact as a public result.
    """
    result=dict(_flags(),mode="IVA_SOLE_ACTIVITY_SALE_FACTS_ONLY")
    try:
        today=datetime.now(TZ).date() if today is None else today
        require(type(today) is date and type(packet_bytes) is bytes and 0<len(packet_bytes)<=MAX_PACKET
                and type(include_private_facts) is bool,"sale_packet_input")
        p=read_unique_json(packet_bytes)
        exact_keys(p,("format","role","scope","observed_on","profile","sources","document_snapshot","policy"))
        s=scope(p["scope"]);observed=iso_day(p["observed_on"])
        require(p["format"]==FORMAT and p["role"]=="admin_general" and observed==today and
                s["period"]<today.isoformat()[:7],"sale_packet_scope")
        reader=PacketFiles(directory)
        acts,rev=read_profile(reader,p["profile"],s,observed)
        require(len(acts)==1,"single_current_activity_not_verified")
        activity=next(iter(acts));policy,criteria,approval_source=_policy(reader,p["policy"],s,observed,rev,activity)
        inventory,pins=raw_inventory(reader,p["sources"],s,observed)
        require(len({p["profile"]["sha256"],p["policy"]["sha256"],p["document_snapshot"]["sha256"],*pins.values()})==5,
                "sale_source_reused")
        records,failed,doc_exceptions,duplicates,coverage=_document_records(reader,p["document_snapshot"],s,observed)
        proposals=[];facts=[];rules={};exceptions=[];counts=Counter()
        def hold(row,reason):
            exceptions.append({"row_pin":row.row_pin,"exception":reason});counts[reason]+=1
        for _,item in inventory.items():
            row=item.classification
            if row.role!="ventas_raw":continue
            objective=_objective_exception(item)
            if objective:
                hold(row,objective[1]);continue
            if row.kind!=1 or row.native_vat<=ZERO:
                hold(row,"nonordinary_taxed_sale_requires_review");continue
            serial=(row.kind,item.identity["pv"],item.identity["number"])
            docs=records.pop(serial,[])
            if serial in failed:
                hold(row,"incomplete_or_conflicting_document_copy");continue
            if not docs:
                hold(row,"original_native_sale_document_missing_or_unverified");continue
            semantics={d.semantics() for d in docs}
            if len(semantics)!=1:
                hold(row,"conflicting_native_sale_copies");continue
            duplicates+=len(docs)-1
            # Deterministic preferred copy; equivalent identity and lines.
            doc=sorted(docs,key=lambda d:(d.document["sha256"],d.segment))[0]
            try:_raw_agreement(doc,item,s["owner"])
            except RecurrenceHold as e:
                hold(row,str(e));continue
            choice,reason=_criterion(criteria,doc)
            if choice is None:
                hold(row,reason);continue
            fact,proposal,rule=_factor(pins,item,doc,choice,s,p,policy,approval_source)
            facts.append(fact);proposals.append(proposal)
            rules[canonical_hash(rule)]=rule
        for docs in records.values():
            for d in docs:
                doc_exceptions.append({"document_sha256":d.document["sha256"],"segment":d.segment,
                                       "exception":"native_sale_not_in_official_inventory"})
        result.update(disposition="sole_activity_sale_proposals_with_exceptions" if exceptions or doc_exceptions or coverage!="complete"
                      else "sole_activity_sale_proposals_complete",
                      source_coverage_asserted=coverage,coverage_verified=False,
                      official_sales=sum(i.classification.role=="ventas_raw" for i in inventory.values()),
                      purchases_left_to_independent_flow=sum(i.classification.role=="compras_raw" for i in inventory.values()),
                      proposed_rows=len(proposals),exception_rows=len(exceptions),exception_counts=dict(counts),
                      document_exceptions=doc_exceptions,identical_document_copies_ignored=duplicates,
                      proposals=proposals,exceptions=exceptions,
                      classifications=[v["classification"] for v in proposals],
                      evidence_status="local_native_document_comparison_plus_explicit_policy_not_external_authority")
        if include_private_facts:
            result["facts_document"]={"format":FACTS,"scope":s,"observed_on":observed.isoformat(),"entries":facts}
            result["derived_standing_rules"]=list(rules.values())
        return result
    except RecurrenceHold as e:
        return dict(result,disposition="held_sale_packet",reason=str(e))
    except Exception:
        return dict(result,disposition="held_sale_packet",reason="sale_packet_unverified")


def fill_sale_prefiling(case_directory, source_directory, packet_bytes, prefiling_bytes, *,
                        today=None,drive_manifest_bytes=None,drive_policy_dir=None,drive_source_dir=None):
    """Append only new native sale proposals to a matching private manifest.

    Leave purchases/unresolved rows missing for their independent recurrence
    flow, instead of manufacturing holds that would suppress later proposals.
    A complete *validation-only* manifest with temporary holds is checked for
    compatibility and never returned as the patch.
    """
    from hashlib import sha256
    from am_hub_fiscal_iva_historical_replay import read_private
    from am_hub_fiscal_iva_prefiling_readiness import (
        _read_manifest, SCOPE_NAME, decode_prefiling_scope, review_prefiling_packet,
    )
    from am_hub_fiscal_iva_recurrence import _hold_entry
    out=dict(_flags(),mode="IVA_SOLE_ACTIVITY_SALE_FACTS_ONLY")
    try:
        today=datetime.now(TZ).date() if today is None else today
        require(type(today) is date and (drive_source_dir is None or drive_manifest_bytes is not None),
                "sale_prefiling_input")
        drive_args={}
        if drive_manifest_bytes is not None:
            require(type(drive_manifest_bytes) is bytes and 0<len(drive_manifest_bytes)<=MAX_PACKET,"drive_manifest_input")
            drive_args["drive_manifest_bytes"]=drive_manifest_bytes
            if drive_source_dir is not None:drive_args["drive_source_dir"]=drive_source_dir
        if drive_policy_dir is not None:drive_args["drive_policy_dir"]=drive_policy_dir
        report=build_sale_facts(source_directory,packet_bytes,today=today)
        require(report["disposition"] in {"sole_activity_sale_proposals_complete","sole_activity_sale_proposals_with_exceptions"},
                "sale_facts_unverified")
        p=read_unique_json(packet_bytes);s=scope(p["scope"])
        manifest,_=_read_manifest(prefiling_bytes,today)
        selected_raw=read_private(case_directory,SCOPE_NAME,limit=65536)
        require(sha256(selected_raw).hexdigest()==manifest["scope_sha256"],"prefiling_scope_pin")
        selected=decode_prefiling_scope(selected_raw);fields=read_unique_json(selected_raw)
        require((selected.owner,selected.period,fields["client"],fields["profile"])==
                (s["owner"],s["period"],s["client"],s["profile"]) and manifest["period"]==s["period"] and
                manifest["profile_review_sha256"]==p["profile"]["sha256"],"prefiling_scope_conflict")
        require(all((manifest["files"][role]["name"],manifest["files"][role]["sha256"])==
                    (p["sources"][role]["name"],p["sources"][role]["sha256"]) for role in ("ventas_raw","compras_raw")),
                "prefiling_source_conflict")
        before=review_prefiling_packet(case_directory,source_directory,prefiling_bytes,today=today,**drive_args)
        require(before["disposition"] in {"pending_explicit_classifications","classification_complete_unverified","review_exceptions"},
                "prefiling_packet_unverified")
        gate=before.get("purchase_source_gate","HOLD_policy_not_checked")
        if drive_args:
            require(gate in {"official_only_explicit","documentary_compared_only","HOLD_purchase_source_exceptions"} and
                    "purchase_source_review" in before,"purchase_source_gate_unverified")
        old={e["row_pin"]:e for e in manifest["classifications"]}
        require(len(old)==len(manifest["classifications"]),"prefiling_duplicate_row")
        proposals={e["row_pin"]:e for e in report["classifications"]}
        require(len(proposals)==report["proposed_rows"],"sale_proposal_duplicate")
        conflicts=[]
        for pin,e in old.items():
            new=proposals.get(pin)
            if new and e["treatment"]!="hold" and (e["treatment"],e["reason"])!=(new["treatment"],new["reason"]):
                conflicts.append({"row_pin":pin,"exception":"explicit_current_treatment_conflicts_with_sale_proposal"})
        if conflicts:
            return dict(out,disposition="explicit_current_conflicts",conflicts=conflicts,
                        conflict_count=len(conflicts),purchase_source_gate=gate)
        combined=list(manifest["classifications"])+[e for pin,e in proposals.items() if pin not in old]
        reader=PacketFiles(source_directory)
        inventory,_=raw_inventory(reader,p["sources"],s,today)
        have={e["row_pin"] for e in combined}
        require(len(have)==len(combined) and have<=set(inventory),"prefiling_row_scope")
        temporary=[_hold_entry(i.classification,"pending_business_review") for pin,i in inventory.items() if pin not in have]
        validation=dict(manifest,classifications=combined+temporary)
        checked=review_prefiling_packet(case_directory,source_directory,
                    json.dumps(validation,ensure_ascii=False,separators=(",",":")).encode(),today=today,**drive_args)
        require(checked["disposition"] in {"review_exceptions","classification_complete_unverified"} and
                checked.get("missing_classifications")==0,"sale_prefiling_validation_failed")
        require(checked.get("purchase_source_gate","HOLD_policy_not_checked")==gate and
                (not drive_args or before.get("purchase_source_review")==checked.get("purchase_source_review")),
                "purchase_source_gate_changed")
        lineage=[x for x in report["proposals"] if x["classification"]["row_pin"] not in old]
        return dict(out,disposition="sale_prefiling_partial_classification_patch_only",
                    classifications=combined,existing_retained=len(old),new_proposals=len(lineage),
                    remaining_classifications=len(temporary),proposal_lineage=lineage,
                    sale_exceptions=report["exceptions"],document_exceptions=report["document_exceptions"],
                    purchase_source_gate=gate,structural_validation_only=checked,
                    validation_placeholders_not_in_patch=len(temporary))
    except RecurrenceHold as e:
        return dict(out,disposition="held_sale_prefiling_patch",reason=str(e))
    except Exception:
        return dict(out,disposition="held_sale_prefiling_patch",reason="sale_prefiling_packet_unverified")
