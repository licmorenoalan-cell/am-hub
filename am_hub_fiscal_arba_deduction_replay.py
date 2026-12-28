"""Read-only reconciliation of observed ARBA local monthly historical exports.

Official download TXT (no operation suffix) vs closed-original SpreadsheetML
details, not a generated import. A strict subset: P/R/B only, other three
sheets must explicitly contain headers and no rows. A pin is not issuer proof.
No rows, identifiers or paths are returned; no financial operation or authority.
"""
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from am_hub_fiscal_onboarding import validate_cuit

SOURCE = "https://www.arba.gov.ar/archivos/Publicaciones/DISENIODEREGISTROiibbddjjweb.pdf"
MAX_BYTES=4_000_000
MAX_ROWS=10_000
ZERO=Decimal("0.00")
NS="{urn:schemas-microsoft-com:office:spreadsheet}"
EX="{urn:schemas-microsoft-com:office:excel}"
O="{urn:schemas-microsoft-com:office:office}"
HEADERS={
    "Percepciones": ("Tipo comprobante","Letra comprobante","Sucursal","Emision","CUIT Agente",
                     "Fecha Percepcion Agente","Importe percepcion agente","Fecha Percepcion contrib.","Importe contrib.","Estado"),
    "Retenciones": ("Sucursal","Emision","CUIT Agente","Fecha Retencion agente","Importe retencion agente",
                    "Fecha Retencion contrib.","Importe retencion contrib.","Estado"),
    "Retenciones bancarias": ("CUIT Banco","CBU","Fecha Retencion","Tipo de cuenta agente","Tipo de moneda agente",
                              "Importe retencion agente","Tipo de cuenta contrib.","Tipo de moneda contrib.","Importe retencion contrib.","Estado"),
    "Devoluciones bancarias": ("CUIT Banco","CBU","Fecha Retencion","Tipo de cuenta agente","Tipo de moneda agente",
                               "Importe devolucion agente","Tipo de cuenta contrib.","Tipo de moneda contrib.","Importe devolucion contrib.","Estado"),
    "Percepciones aduaneras": ("Fecha depacho","Despacho","Importe agente","Importe contrib.","Estado"),
    "Retenciones Sirtac": ("CUIT Agente","Fecha Retencion agente","Importe retencion agente","Fecha Retencion contrib.",
                         "Importe retencion contrib.","Estado"),
}
SHEETS={"P":"Percepciones","R":"Retenciones","B":"Retenciones bancarias"}
WIDTH={"P":52,"R":50,"B":61}
NUMERIC={"P":{2,3,4},"R":{0,1,2},"B":{0,3,4,6,7}}


class Hold(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise Hold(reason)


def _cuit(s, *, dashed=False):
    need(type(s) is str and re.fullmatch(r"[0-9]{2}-[0-9]{8}-[0-9]" if dashed else r"[0-9]{11}",s),"cuit_shape")
    return validate_cuit(s)


def _date(s, period):
    d=datetime.strptime(s,"%d/%m/%Y").date()
    need(d.strftime("%d/%m/%Y")==s and d.strftime("%Y-%m")==period,"period_mismatch")
    return d


def _cbu(s):
    need(re.fullmatch(r"[0-9]{22}",s) is not None,"cbu_shape")
    for payload, weights, check in ((s[:7],(7,1,3,9,7,1,3),s[7]),(s[8:21],(3,9,7,1,3,9,7,1,3,9,7,1,3),s[21])):
        need((10-sum(int(a)*b for a,b in zip(payload,weights))%10)%10==int(check),"cbu_checksum")
    return s  # Leading zeros are significant.


def _txt_money(s):
    need(re.fullmatch(r"(?:[0-9]{11}|-[0-9]{10}),[0-9]{2}",s),"txt_amount_shape")
    d=Decimal(s.replace(",","."))
    need(d!=ZERO,"zero_unsupported")
    return d


def _xls_money(s):
    need(re.fullmatch(r"-?(?:0|[1-9][0-9]{0,10}|[1-9][0-9]{0,2}(?:\.[0-9]{3}){1,3}),[0-9]{2}",s),"xls_amount_shape")
    d=Decimal(s.replace(".","").replace(",","."))
    need(ZERO<abs(d)<Decimal("100000000000"),"zero_or_bound")
    return d


def _serials(branch, serial, code, *, xls=False):
    # Observed missing-document record: both kind/letter blank, both refs
    # absent in XML and all-zero in TXT. Never map an actual numeric
    # document to this key or infer a document identity.
    if code=="  ":
        need((branch,serial)==("","") if xls else (branch,serial)==("00000","00000000"),"blank_document_conflict")
        return None,None
    if xls:
        need(re.fullmatch(r"(?:0|[1-9][0-9]{0,4})",branch) and re.fullmatch(r"[1-9][0-9]{0,7}",serial),"xls_document_shape")
    else:
        need(re.fullmatch(r"[0-9]{5}",branch) and re.fullmatch(r"[0-9]{8}",serial) and int(serial)>0,"txt_document_shape")
    return int(branch),int(serial)


def _document(code, amount):
    need(code=="  " or re.fullmatch(r"[FRCDVEHIO][ABCF ]",code),"document_kind")
    need((amount<ZERO)==(code[0] in "CH"),"document_sign")


def _bank_codes(currency, account):
    need(currency in ("1","2") and account in ("1","2"),"bank_codes")
    return currency,account


def _txt_row(kind, line, period):
    need(len(line)==WIDTH[kind],"txt_width")
    if kind=="B":
        amt=_txt_money(line[47:])
        need(amt>ZERO,"bank_sign")
        currency,account=_bank_codes(line[45],line[46])
        return (_cuit(line[22:35],dashed=True),_cbu(line[:22]),_date(line[35:45],period),currency,account,amt)
    who,when=_cuit(line[:13],dashed=True),_date(line[13:23],period)
    if kind=="P":
        code=line[23:25];amt=_txt_money(line[38:]);_document(code,amt)
        return (who,when,code,*_serials(line[25:30],line[30:38],code),amt)
    amt=_txt_money(line[36:]);need(amt>ZERO,"retention_sign")
    return (who,when,*_serials(line[23:28],line[28:36],"R"),amt)


def _source(raw, owner, period):
    need(type(raw) is bytes and 0<len(raw)<=MAX_BYTES,"zip_bound")
    stem=owner+"-"+period.replace("-","")+"M-"
    expected={stem+k+".txt":k for k in WIDTH}
    with ZipFile(BytesIO(raw)) as z:
        infos=z.infolist()
        need(len(infos)==len(expected) and {i.filename for i in infos}==set(expected)
             and all(not i.flag_bits&1 and not i.is_dir() and i.compress_type in (0,8)
                     and 0<i.file_size<=MAX_BYTES for i in infos)
             and sum(i.file_size for i in infos)<=MAX_BYTES,"zip_members")
        result={}
        for info in infos:
            kind=expected[info.filename]; data=z.read(info)
            need(len(data)==info.file_size and data.endswith(b"\r\n"),"txt_termination")
            lines=data.decode("ascii").split("\r\n")[:-1]
            need(0<len(lines)<=MAX_ROWS,"txt_count")
            rows=[_txt_row(kind,l,period) for l in lines]
            need(len(set(rows))==len(rows),"duplicate_source_row")
            result[kind]=rows
    return result


def _xls_rows(raw):
    # Actual export is UTF-8 XML rather than BIFF or XLSX. Decoding before
    # rejecting declarations also prevents alternate-encoding DTD bypasses.
    need(type(raw) is bytes and 0<len(raw)<=MAX_BYTES,"xls_bound")
    text=raw.decode("utf-8")
    need("\x00" not in text and not re.search(r"<!\s*(?:DOCTYPE|ENTITY)",text,re.I),"xml_forbidden")
    root=ET.fromstring(text)
    meta={O+"DocumentProperties",O+"OfficeDocumentSettings",EX+"ExcelWorkbook",NS+"Styles"}
    need(root.tag==NS+"Workbook" and not root.attrib and
         all(n.tag in meta|{NS+"Worksheet"} for n in root),"workbook_layout")
    sheets=root.findall(NS+"Worksheet")
    need(len(sheets)==len(HEADERS) and {w.get(NS+"Name") for w in sheets}==set(HEADERS),"sheet_inventory")
    result={}
    for ws in sheets:
        name=ws.get(NS+"Name")
        need(set(ws.attrib)=={NS+"Name"} and len(ws)==2 and ws[0].tag==NS+"Table" and ws[1].tag==EX+"WorksheetOptions","sheet_layout")
        # Do not accept hidden worksheet/row/data, filters or external links.
        need(not any(n.tag.split("}")[-1] in {"Visible","AutoFilter","NamedRange","ExternalLink","QueryTable"}
                     for n in ws.iter()),"sheet_visibility")
        table=ws[0]; expected=HEADERS[name]
        need(all(n.tag==NS+"Row" for n in table) and 1<=len(table)<=MAX_ROWS+1,"physical_rows")
        # Real export declares full grid expansion, not an actual row count.
        # Enforce observed expansion only and physical enumeration of all rows.
        need(table.get(NS+"ExpandedColumnCount")=="1000" and table.get(NS+"ExpandedRowCount")=="10000000"
             and table.get(EX+"FullColumns")=="1" and table.get(EX+"FullRows")=="1"
             and set(table.attrib)<={NS+"ExpandedColumnCount",NS+"ExpandedRowCount",EX+"FullColumns",EX+"FullRows",
                                     NS+"DefaultColumnWidth",NS+"DefaultRowHeight"},"table_extent")
        values=[]
        kind=next((k for k,v in SHEETS.items() if v==name),None)
        for i,row in enumerate(table):
            need((row.attrib in ({},{NS+"Index":"1"}) if i==0 else not row.attrib)
                 and len(row)==len(expected),"row_index_or_width")
            vals=[]
            for j,cell in enumerate(row):
                need(cell.tag==NS+"Cell" and set(cell.attrib)<={NS+"StyleID"} and len(cell)==1 and cell[0].tag==NS+"Data","cell_layout")
                data=cell[0]; typ="Number" if i>0 and kind in NUMERIC and j in NUMERIC[kind] else "String"
                need(data.attrib=={NS+"Type":typ} and len(data)==0,"cell_type")
                vals.append(data.text or "")
            values.append(tuple(vals))
        need(values[0]==expected,"sheet_header")
        if kind is None:
            need(len(values)==1,"additional_deduction_type")
        else:
            need(len(values)>1,"empty_kind_unsupported")
            result[kind]=values[1:]
    return result


def _applied(raw, period):
    result={}; shortened=set()
    for kind, rows in _xls_rows(raw).items():
        parsed=[]
        for r in rows:
            need(r[-1]=="Alta","applied_operation")
            if kind=="P":
                code=r[0]+r[1];amount=_xls_money(r[6]);_document(code,amount)
                need(r[5]==r[7] and amount==_xls_money(r[8]),"agent_contributor_difference")
                parsed.append((_cuit(r[4]),_date(r[5],period),code,*_serials(r[2],r[3],code,xls=True),amount))
            elif kind=="R":
                amount=_xls_money(r[4]);need(amount>ZERO and r[3]==r[5] and amount==_xls_money(r[6]),"agent_contributor_difference")
                parsed.append((_cuit(r[2]),_date(r[3],period),*_serials(r[0],r[1],"R",xls=True),amount))
            else:
                amount=_xls_money(r[5]);need(amount>ZERO and amount==_xls_money(r[8])
                                           and r[3:5]==r[6:8],"agent_contributor_difference")
                currency,account=_bank_codes(r[4],r[3])
                # Official width is 22. The observed SpreadsheetML string
                # sometimes lost leading zeros. Padding only for a candidate
                # comparison, with checksum and ambiguity retained explicitly.
                need(re.fullmatch(r"[0-9]{1,22}",r[1]),"cbu_shape")
                key=(_cuit(r[0]),_cbu(r[1].zfill(22)),_date(r[2],period),currency,account,amount)
                if len(r[1])!=22: shortened.add(key)
                parsed.append(key)
        need(len(set(parsed))==len(parsed),"duplicate_applied_row")
        result[kind]=parsed
    return result,shortened


def _aggregate(source, applied, total, shortened):
    summary={}
    for k in ("P","R","B"):
        src,app=Counter(source[k]),Counter(applied[k]);matched=src&app
        def sums(rows):
            gross=sum((r[-1]*n for r,n in rows.items() if r[-1]>0),ZERO)
            refunds=-sum((r[-1]*n for r,n in rows.items() if r[-1]<0),ZERO)
            return dict(gross=str(gross),refunds=str(refunds.quantize(Decimal(".01"))),net=str(gross-refunds))
        summary[k]=dict(source_records=sum(src.values()),applied_records=sum(app.values()),matched_records=sum(matched.values()),
                        source_unmatched=sum((src-app).values()),applied_unmatched=sum((app-src).values()),source=sums(src),applied=sums(app))
        if k=="P":
            summary[k]["blank_document_matches"]=sum(n for r,n in matched.items() if r[2]=="  ")
        # A full multiset is documentary equality, not unique legal identity.
        summary[k]["source_identity_groups_repeated"]=sum(n>1 for n in Counter(r[:-1] for r in source[k]).values())
        summary[k]["applied_identity_groups_repeated"]=sum(n>1 for n in Counter(r[:-1] for r in applied[k]).values())
        if k=="B":
            # Diagnostic only: on unmatched records, compare reversed code
            # positions. Never replace official mapping or count these matches.
            rev=Counter({(r[0],r[1],r[2],r[4],r[3],r[5]):n for r,n in (src-matched).items()})
            summary[k]["reversed_code_candidate_only"]=sum((rev&(app-matched)).values())
            summary[k]["applied_cbu_leftpadding_candidates"]=len(shortened)
            summary[k]["positional_matches_requiring_cbu_padding"]=sum(n for r,n in matched.items() if r in shortened)
            summary[k]["literal_cbu_and_positional_matches"]=sum(n for r,n in matched.items() if r not in shortened)
            summary[k]["source_non_peso_records"]=sum(n for r,n in src.items() if r[3]!="1")
            summary[k]["applied_non_peso_records"]=sum(n for r,n in app.items() if r[3]!="1")
    source_net=sum((r[-1] for records in source.values() for r in records),ZERO)
    applied_net=sum((r[-1] for records in applied.values() for r in records),ZERO)
    return dict(roles=summary,amount_totals_match=source_net==applied_net==total,
                source_net=str(source_net),applied_net=str(applied_net),
                all_positional_rows_match=all(v["source_unmatched"]==v["applied_unmatched"]==0 for v in summary.values()),
                bank_foreign_currency_or_positional_ambiguity=bool(summary["B"]["source_non_peso_records"] or
                    summary["B"]["applied_non_peso_records"] or summary["B"]["reversed_code_candidate_only"]))


def review_historical_deductions(source_zip, applied_xml, *, owner, period, observed_on, pins, reported_total):
    """Compare exact selected official files; expected aggregate is external input.

    XML contains no owner/period/transaction header. Operator must separately
    bind the actual selected original DDJJ and exports. Reported total from
    an independently reviewed R606M is checked, not a claim of issuer proof.
    """
    base=dict(mode="ARBA_HISTORICAL_DEDUCTIONS_ONLY",disposition="HOLD",calculation="HOLD",
              presentacion_allowed=False,import_allowed=False,vep_allowed=False,draft_allowed=False,payment_allowed=False,
              eligibility_verified=False,authority_verified=False,external_actions=0)
    try:
        owner=_cuit(owner)
        need(type(observed_on) is date and type(period) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",period)
             and period<observed_on.strftime("%Y-%m"),"period_not_closed")
        need(type(pins) is dict and set(pins)=={"source","applied"} and len(set(pins.values()))==2
             and all(type(v) is str and re.fullmatch(r"[0-9a-f]{64}",v) for v in pins.values()),"pins")
        need(type(source_zip) is bytes and type(applied_xml) is bytes and
             0<len(source_zip)<=MAX_BYTES and 0<len(applied_xml)<=MAX_BYTES and
             sha256(source_zip).hexdigest()==pins["source"] and sha256(applied_xml).hexdigest()==pins["applied"],"pin_mismatch")
        need(type(reported_total) is Decimal and reported_total.is_finite() and reported_total>=ZERO
             and reported_total==reported_total.quantize(Decimal(".01")),"reported_total")
        applied,shortened=_applied(applied_xml,period)
        result=_aggregate(_source(source_zip,owner,period),applied,reported_total,shortened)
        holds=["applied_xml_owner_and_transaction_not_embedded","external_documentary_scope_only","current_eligibility_not_proven"]
        if not result["amount_totals_match"]:holds.append("reported_total_mismatch")
        if not result["all_positional_rows_match"]:holds.append("unmatched_positional_rows")
        if result["bank_foreign_currency_or_positional_ambiguity"]:holds.append("bank_currency_account_position_unverified_no_fx")
        if any(v["source_identity_groups_repeated"] or v["applied_identity_groups_repeated"] for v in result["roles"].values()):holds.append("repeated_document_or_bank_identity_requires_review")
        if shortened:holds.append("bank_cbu_leftpadding_candidate_not_exact_raw_identity")
        if result["roles"]["P"]["blank_document_matches"]:holds.append("blank_document_identity_not_proven")
        return dict(base,disposition="documentary_comparison_only",**result,holds=holds)
    except Hold as e:
        return dict(base,reason=str(e))
    except Exception:
        return dict(base,reason="source_or_scope_unverified")


def review_historical_packet(source_zip, applied_xml, ddjj, acuse, *, owner, period,
                             expected_reference, expected_due, observed_on, pins):
    """Independent exact modern R606M+acuse control, no inferred identity.

    Four original bytes pinned separately, pair validated with existing full
    strict parser, then compare row-level independent exports to per-role
    reported deductions. Legacy/other layouts remain retained.
    """
    base=dict(mode="ARBA_HISTORICAL_DEDUCTIONS_ONLY",disposition="HOLD",calculation="HOLD",
              presentacion_allowed=False,import_allowed=False,vep_allowed=False,draft_allowed=False,payment_allowed=False,
              eligibility_verified=False,authority_verified=False,external_actions=0)
    try:
        import am_hub_fiscal_iibb_local_check as check
        from pypdf import PdfReader
        raws={"source":source_zip,"applied":applied_xml,"ddjj":ddjj,"acuse":acuse}
        need(type(pins) is dict and set(pins)==set(raws) and len(set(pins.values()))==4
             and all(type(v) is str and re.fullmatch(r"[0-9a-f]{64}",v) and type(raws[k]) is bytes
                     and 0<len(raws[k])<=10_000_000 and sha256(raws[k]).hexdigest()==v for k,v in pins.items()),"packet_pins")
        need(type(expected_reference) is str and re.fullmatch(r"[0-9]{9,11}",expected_reference)
             and type(expected_due) is date and type(observed_on) is date,"packet_scope")
        def pdf_text(raw, maximum):
            pdf=PdfReader(BytesIO(raw))
            need(not pdf.is_encrypted and 1<=len(pdf.pages)<=maximum,"pdf_pages")
            pages=[p.extract_text() or "" for p in pdf.pages]
            need(all(p and "\f" not in p for p in pages),"pdf_extract")
            return "\f".join(pages)
        detail,receipt=pdf_text(ddjj,2),pdf_text(acuse,1)
        reviewed=check.arba(detail,receipt,expected_cuit=_cuit(owner),expected_period=period,
                            expected_transaction=expected_reference,expected_legal_due=expected_due,observed_on=observed_on)
        need(reviewed[2]=="Conciliado","pair_not_reconciled")
        summary,modern=check.arba_detail_summary(detail,observed_on=observed_on)
        need(modern is not None,"legacy_deduction_rubric")
        header=check._ARBA_HEADER.search(summary)
        tail=summary[header.end():].strip().splitlines()
        i=5 if "\f" in detail else 6
        rows=[]
        for line in tail[i:i+5]:
            found=re.fullmatch((check._ARBA_MONEY+r"[ \t]+")*3+check._ARBA_MONEY,line)
            need(found is not None,"deduction_rubric")
            rows.append(tuple(check.money(v) for v in found.groups()))
        need(len(rows)==5,"deduction_rubric")
        # Source rows reflect net original-agent values; additions/removals
        # and other types are not covered by these exact two export formats.
        need(all(r[1]==r[2]==ZERO for r in rows) and all(v==ZERO for v in rows[4]),"deduction_adjustment_or_aduana")
        reported_total=rows[0][3]
        v=review_historical_deductions(source_zip,applied_xml,owner=owner,period=period,observed_on=observed_on,
                                      reported_total=reported_total,pins={k:pins[k] for k in ("source","applied")})
        if v["disposition"]=="HOLD":return v
        reported={"R":rows[1][3],"B":rows[2][3],"P":rows[3][3]}
        role_match={k:Decimal(v["roles"][k]["source"]["net"])==Decimal(v["roles"][k]["applied"]["net"])==r
                    for k,r in reported.items()}
        if not all(role_match.values()):v["holds"].append("reported_role_totals_mismatch")
        return dict(v,paired_original_and_ack_match=True,reported_role_totals_match=role_match)
    except Hold as e:
        return dict(base,reason=str(e))
    except Exception:
        return dict(base,reason="pair_or_scope_unverified")


CURRENT_FORMAT="AMHUB-ARBA-CURRENT-DEDUCTIONS-1"
CURRENT_MAX_MANIFEST=65536


def _current_held(**extra):
    return dict(mode="ARBA_LOCAL_CURRENT_SOURCE_INVENTORY_ONLY",disposition="HOLD",calculation="HOLD",
                presentacion_allowed=False,import_allowed=False,vep_allowed=False,draft_allowed=False,payment_allowed=False,
                eligibility_verified=False,authority_verified=False,source_completeness_verified=False,
                independent_availability_verified=False,prior_applied_usage_verified=False,
                current_no_rows_verified=False,external_actions=0,**extra)


def review_current_source_inventory(source_zip,*,owner,period,observed_on,source_sha256,today=None):
    """Inventory current ARBA local deduction *download*, before any DDJJ.

    The exact observed native source ZIP is the same download consumed by
    historical reconciliation. Do not require a future R606M or applied XML
    or manufacture either. Owner/period are embedded in its member filenames,
    not issuer authentication or prefiling status. Counts and monetary amounts
    are diagnostic raw source inventory only, never allowable deductions.
    """
    from am_hub_fiscal_card_schedule import TZ
    try:
        today=datetime.now(TZ).date() if today is None else today
        owner=_cuit(owner)
        need(type(today) is date and type(observed_on) is date and observed_on==today and
             type(period) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",period) and
             period<today.strftime("%Y-%m"),"closed_period_and_current_observation_required")
        if source_zip is None:
            need(source_sha256 is None,"missing_source_with_pin")
            return _current_held(source_state="missing_original_not_zero")
        need(type(source_zip) is bytes and 0<len(source_zip)<=MAX_BYTES and type(source_sha256) is str
             and re.fullmatch(r"[a-f0-9]{64}",source_sha256) and sha256(source_zip).hexdigest()==source_sha256,"source_pin")
        # Keep the existing historical reader's exact inventory boundary.
        # An absent or empty member may indicate a different download layout
        # or failed filter, never zero. No observed native empty ZIP exists.
        inventory=_source(source_zip,owner,period)
        def amounts(rows):
            gross=sum((r[-1] for r in rows if r[-1]>ZERO),ZERO)
            reversals=-sum((r[-1] for r in rows if r[-1]<ZERO),ZERO)
            return dict(gross=f"{gross:.2f}",refunds=f"{reversals:.2f}",net=f"{gross-reversals:.2f}")
        roles={}
        holds=["source_query_and_current_issuer_authority_not_verified","other_deduction_schemes_not_covered",
               "prior_applied_usage_and_current_eligibility_not_verified","no_automatic_inclusion"]
        for role,rows in inventory.items():
            groups=Counter(r[:-1] for r in rows)
            result=dict(records=len(rows),repeated_identity_groups=sum(n>1 for n in groups.values()))
            if result["repeated_identity_groups"]:holds.append("repeated_source_identity_requires_review_"+role)
            if role=="B":
                # Never add unlike reported currency codes into a supposed
                # single local-credit amount. No FX, allocation or reverse
                # code position inference, even if another period matched.
                result.update(by_reported_currency_code={code:dict(records=len(selected),**amounts(selected))
                    for code in sorted({r[3] for r in rows}) for selected in ([r for r in rows if r[3]==code],)},
                    account_code_counts=dict(sorted(Counter(r[4] for r in rows).items())),
                    non_peso_records=sum(r[3]!="1" for r in rows))
                if result["non_peso_records"]:holds.append("bank_foreign_currency_no_conversion_or_inclusion")
            else:
                result["reported_amounts"]=amounts(rows)
                if role=="P":
                    result["blank_document_records"]=sum(r[2]=="  " for r in rows)
                    if result["blank_document_records"]:holds.append("blank_document_identity_not_proven")
                # A reference can recur at distinct dates even when all
                # literal rows are unique. Hold that candidate separately;
                # no rule assumes equivalent legal certificates.
                document_groups=Counter((r[0],*r[2:-1]) for r in rows
                    if role=="R" or r[2]!="  ")
                result["repeated_document_reference_groups"]=sum(n>1 for n in document_groups.values())
                if result["repeated_document_reference_groups"]:holds.append("repeated_document_reference_requires_review_"+role)
            roles[role]=result
        return dict(_current_held(),disposition="current_source_inventory_review_only",source_state="native_p_r_b_nonempty_original",
                    roles=roles,holds=holds,unreported_roles="unknown_not_zero",allowable_deductions=None)
    except Hold as e:
        return _current_held(source_state="unverified_original_or_unsupported_layout_not_zero",reason=str(e))
    except Exception:
        return _current_held(source_state="unverified_original_or_scope_not_zero",reason="source_or_scope_unverified")


def review_current_source_packet(directory,manifest_bytes,*,today=None):
    """Operator-local read-only wrapper; explicit manual scope, not AM Hub grant.

    Same private-file reader as historical IVA replay; the only supported
    external input is a pinned ZIP from a selected ARBA local account. The
    supplied observation date selects this review, but does not authenticate
    portal provenance or verify completeness of any independent deduction.
    """
    from am_hub_fiscal_intake import read_unique_json
    from am_hub_fiscal_iva_historical_replay import read_private
    from am_hub_fiscal_iva_recurrence import specimen
    try:
        need(type(manifest_bytes) is bytes and 0<len(manifest_bytes)<=CURRENT_MAX_MANIFEST,"manifest_bound")
        doc=read_unique_json(manifest_bytes)
        need(type(doc) is dict and set(doc)=={"format","route","owner_cuit","period","observed_on","source"}
             and doc["format"]==CURRENT_FORMAT and doc["route"]==["IIBB","BUENOS AIRES"],"manifest_scope")
        observed=date.fromisoformat(doc["observed_on"])
        need(observed.isoformat()==doc["observed_on"],"observation_date")
        spec=doc["source"]
        preflight=review_current_source_inventory(None,owner=doc["owner_cuit"],period=doc["period"],
                                                      observed_on=observed,source_sha256=None,today=today)
        if preflight.get("source_state")!="missing_original_not_zero":return preflight
        if spec is None:return preflight
        else:
            specimen(spec);need(spec["name"].casefold().endswith(".zip"),"source_extension")
            pin=spec["sha256"];raw=read_private(directory,spec["name"],limit=MAX_BYTES)
        result=review_current_source_inventory(raw,owner=doc["owner_cuit"],period=doc["period"],
                                                observed_on=observed,source_sha256=pin,today=today)
        if result["disposition"]=="current_source_inventory_review_only":
            need(sha256(read_private(directory,spec["name"],limit=MAX_BYTES)).hexdigest()==pin,"source_changed")
        return result
    except Exception:
        return _current_held(source_state="unverified_manifest_or_private_file_not_zero")
