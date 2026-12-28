"""Independent diagnostic for the legacy CM05 extractor and stored inventory.

This is NOT a reader of the newly observed native CM05 layout. It only
checks whether the existing regex can be attributed to the explicit unified
coefficient section, using exactly the existing pypdf extraction. Unsupported
native PDFs, ambiguous tables, and absent efficacy/authority stay held.
No app storage, calculation, parser expansion, data writes or network.
"""
from datetime import date,datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import re

from pypdf import PdfReader
from am_hub_fiscal import CM05_LEGACY_ROW_PATTERN,extraer_cm05_pdf,periodo_aplicacion_cm05
from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_comarb_review import code_for
from am_hub_fiscal_iva_local_check import normalized
from am_hub_fiscal_onboarding import validate_cuit

MAX_BYTES=10_000_000
CODES={str(n) for n in range(901,925)}
FIELDS=("coeficiente_ingresos","coeficiente_gastos","coeficiente_unificado")
UNIFIED="determinacion del coeficiente unificado"
SUMMARY="resumen del periodo fiscal"
ACTIVITIES="declaracion de actividades"


class Hold(ValueError):pass


def need(ok,reason):
    if not ok:raise Hold(reason)


def _held(**extra):
    return dict(mode="CM05_LEGACY_INVENTORY_REVIEW_ONLY",disposition="HOLD",calculation="HOLD",
                effective_coefficient_verified=False,issuer_acceptance_verified=False,authority_verified=False,
                legal_application_verified=False,source_authenticity_verified=False,calculation_allowed=False,
                storage_allowed=False,presentacion_allowed=False,import_allowed=False,vep_allowed=False,
                draft_allowed=False,payment_allowed=False,external_actions=0,**extra)


def _year(value):
    need(type(value) is str and re.fullmatch(r"20\d{2}",value),"exercise_invalid")
    return value


def _coefficient(value):
    # Existing legacy parser returns 4-decimal strings, not binary floats
    # or permissively normalized financial values. No silent rounding.
    need(type(value) is str and re.fullmatch(r"(?:0\.[0-9]{4}|1\.0000)",value),"coefficient_not_exact_four_decimals")
    return Decimal(value)


def _name(value,code):
    need(type(value) is str and value.strip(),"jurisdiction_name")
    key=" ".join(normalized(value).split())
    try:need(code_for(key)==code,"jurisdiction_name_code_mismatch")
    except ValueError:raise Hold("jurisdiction_name_code_unverified")
    return key


def _rows(rows):
    """Recheck the exact 24-row layout observed, not a rule for all CM05s."""
    need(type(rows) is list and len(rows)==24 and all(type(r) is dict for r in rows),"roster_count")
    result={}
    for row in rows:
        code=row.get("codigo")
        need(type(code) is str and code in CODES and code not in result,"roster_duplicate_or_unknown_code")
        label=_name(row.get("jurisdiccion"),code)
        amounts=tuple(_coefficient(row.get(k)) for k in FIELDS)
        result[code]=(label,*amounts)
    need(set(result)==CODES,"roster_missing_code")
    sums=tuple(sum((r[i] for r in result.values()),Decimal("0.0000")) for i in (1,2,3))
    need(sums==(Decimal("1.0000"),)*3,"coefficient_sums_not_exact")
    return result


def _inspect_legacy(raw,*,expected_owner,exercise,pin,observed_on,today):
    """Local structural proof only, reuse the unchanged legacy regex."""
    owner=validate_cuit(expected_owner);_year(exercise)
    need(type(today) is date and type(observed_on) is date and observed_on<=today and int(exercise)<observed_on.year,"observation_or_exercise")
    need(type(raw) is bytes and 0<len(raw)<=MAX_BYTES and raw.startswith(b"%PDF-") and
         type(pin) is str and re.fullmatch(r"[a-f0-9]{64}",pin) and sha256(raw).hexdigest()==pin,"source_pin")
    reader=PdfReader(BytesIO(raw));need(not reader.is_encrypted and 1<=len(reader.pages)<=8,"pdf_pages")
    pages=[p.extract_text() or "" for p in reader.pages]
    need(all(p.strip() for p in pages),"legacy_pypdf_text_unavailable_no_new_layout_parser")
    text="\n".join(pages)
    # Same extraction shape supported by the current legacy routine only;
    # no new native row grammar, date layout or PyMuPDF dependency.
    years=re.findall(r"\b(20\d{2})00\s+(Original|Rectificativa)\b",text,re.I)
    need(bool(years) and all(y==exercise and seq.casefold()=="original" for y,seq in years),"exercise_or_sequence_ambiguous")
    owners=re.findall(r"\b(\d{2}-\d{8}-\d)\b",text)
    need(bool(owners) and all(validate_cuit(v)==owner for v in owners),"owner_ambiguous")
    headings={h:[] for h in (SUMMARY,UNIFIED,ACTIVITIES)}
    for i,page in enumerate(pages):
        for j,line in enumerate(page.splitlines()):
            label=" ".join(normalized(line).split())
            if label in headings:headings[label].append((i,j))
    need(len(headings[UNIFIED])==len(headings[SUMMARY])==1,"unified_or_summary_heading_missing_or_ambiguous")
    page,line=headings[UNIFIED][0];summary_page,_=headings[SUMMARY][0]
    need(summary_page<page and all(i!=page for i,_ in headings[ACTIVITIES]),"mixed_tables")
    selected=pages[page].splitlines()[line+1:]
    # Require literal whole rows and exactly 24 available code-labelled rows.
    # Reuse the already deployed row regex; do not interpret native table
    # headers, dates or other cells which that regex cannot identify.
    code_lines=[l for l in selected if re.match(r"^[ \t]*9\d{2}\b",l)]
    matches=[CM05_LEGACY_ROW_PATTERN.fullmatch(l) for l in code_lines]
    need(len(code_lines)==24 and all(m is not None for m in matches),"unified_rows_not_exact_legacy_shape")
    chosen=[m.groups() for m in matches]
    need(CM05_LEGACY_ROW_PATTERN.findall(text)==chosen,"legacy_rows_outside_unified_table")
    legacy=extraer_cm05_pdf(raw)
    need(legacy.get("ejercicio")==exercise and legacy.get("periodo_aplicacion")==str(int(exercise)+1)
         and validate_cuit(legacy.get("cuit"))==owner,"legacy_scope_mismatch")
    # The legacy monetary-rounded total is deliberately ignored; all three
    # source columns must reconcile exactly to four decimal places.
    result=_rows(legacy.get("coeficientes"))
    return result


def review_legacy_pdf(raw,*,expected_owner,exercise,pin,observed_on,today=None):
    """Read-only diagnostic, never a CM05 accepted-source or effective proof."""
    try:
        today=datetime.now(TZ).date() if today is None else today
        result=_inspect_legacy(raw,expected_owner=expected_owner,exercise=exercise,pin=pin,observed_on=observed_on,today=today)
        return dict(_held(),disposition="legacy_unified_section_structural_review_only",jurisdiction_count=len(result),
                    source_table_attribution_checked=True,all_three_sums_exact=True,
                    next_step="recover_native_original_effective_sequence_and_accepted_receipt_before_application")
    except Hold as e:return _held(reason=str(e))
    except Exception:return _held(reason="legacy_source_or_scope_unverified")


def review_saved_inventory(rows,*,expected_client,expected_owner,expected_file_id,target_period,
                           raw=None,pin=None,observed_on=None,today=None):
    """Audit rows captured elsewhere; never query DB or make the paper of work.

    Optional independent PDF pin compares exact normalized row inventory.
    Rows by themselves, even with valid scope and sums, are never evidence
    of the underlying native table, legal application or latest sequence.
    """
    try:
        owner=validate_cuit(expected_owner)
        app=periodo_aplicacion_cm05(target_period);_year(app);exercise=str(int(app)-1);_year(exercise)
        need(type(expected_client) is str and bool(expected_client.strip()) and
             type(expected_file_id) is str and bool(expected_file_id.strip()),"expected_scope_missing")
        need(type(rows) is list and len(rows)==24 and all(type(r) is dict for r in rows),"roster_count")
        needed={"cliente","cuit","ejercicio","periodo_aplicacion","archivo_id","codigo","jurisdiccion",*FIELDS,"id"}
        seen=set()
        for r in rows:
            need(needed<=set(r) and (r["cliente"],validate_cuit(r["cuit"]),r["ejercicio"],r["periodo_aplicacion"],r["archivo_id"])==
                 (expected_client,owner,exercise,app,expected_file_id),"stored_scope_or_file_mismatch")
            need(type(r["id"]) is str and bool(r["id"].strip()) and r["id"] not in seen,"stored_unique_id")
            seen.add(r["id"])
        result=_rows(rows)
        source_checked=False
        if raw is not None or pin is not None or observed_on is not None:
            today=datetime.now(TZ).date() if today is None else today
            expected=_inspect_legacy(raw,expected_owner=owner,exercise=exercise,pin=pin,observed_on=observed_on,today=today)
            need(result==expected,"stored_rows_do_not_match_legacy_unified_section")
            source_checked=True
        return dict(_held(),disposition="stored_inventory_structural_review_only",jurisdiction_count=len(result),
                    source_table_attribution_checked=source_checked,all_three_sums_exact=True,
                    next_step="verify_native_original_acceptance_and_effective_period_before_application")
    except Hold as e:return _held(reason=str(e))
    except Exception:return _held(reason="stored_inventory_or_scope_unverified")


# Exact labels and headers observed in a single four-page OSIRIS F5867
# original, externally extracted with PyMuPDF sort=True. The only truncated
# label in that observed text is 922; no aliases or alternative layouts.
_TRANSCRIPT_LABELS=("caba","buenos aires","catamarca","cordoba","corrientes","chaco","chubut","entre rios",
    "formosa","jujuy","la pampa","la rioja","mendoza","misiones","neuquen","rio negro","salta","san juan",
    "san luis","santa cruz","santa fe","santiago del","tierra del fuego","tucuman")
_TRANSCRIPT_HEADER=("osiris","impuesto sobre los ingresos brutos","n° de formulario","convenio multilateral",
                    "5867","n° verificador","solo presentacion")
_SUMMARY_HEADER="jurisdiccion coeficiente base imponible ant. liquidado retenciones percepciones s. f. contribuyente"
_UNIFIED_HEADER="jurisdiccion fecha inicio fecha cese coeficiente ingresos coeficiente gastos coeficiente unificado"
_MONEY=r"(?:0|[1-9][0-9]{0,15}|[1-9][0-9]{0,2}(?:\.[0-9]{3})+),[0-9]{2}"
_COEF=r"(?:0,[0-9]{4}|1,0000)"
_DATE=r"[0-9]{2}/[0-9]{2}/[0-9]{4}"


def _extracted_lines(page):
    need(type(page) is str and 0<len(page)<=100_000 and "\x00" not in page,"transcript_page_bound")
    return [" ".join(normalized(line).split()) for line in page.splitlines() if line.strip()]


def _transcript_header(lines,owner,exercise,reference,observed):
    need(len(lines)>11 and tuple(lines[:7])==_TRANSCRIPT_HEADER,"transcript_common_header")
    verifier=re.fullmatch(r"cm 05 ([0-9]{6})",lines[7])
    holder=re.fullmatch(r"cuit: ([0-9]{2}-[0-9]{8}-[0-9]) contribuyente: (.{1,200}) sede: (9[0-9]{2})",lines[8])
    filed=re.fullmatch(r"datos ddjj presentada el ("+_DATE+r") - (\d{2}:\d{2}:\d{2}) ante arca, nº de transaccion ([0-9]{10})",lines[10])
    need(verifier is not None and holder is not None and validate_cuit(holder[1])==owner and holder[3] in CODES
         and lines[9]=="anticipo: "+exercise+"00 secuencia: original tipo: resto" and filed is not None
         and filed[3]==reference,"transcript_scope_identity_or_sequence")
    date_time=datetime.strptime(filed[1]+" "+filed[2],"%d/%m/%Y %H:%M:%S")
    need(date_time.strftime("%d/%m/%Y %H:%M:%S")==filed[1]+" "+filed[2]
         and date_time.year>int(exercise) and date_time.date()<=observed,"transcript_filing_date")
    # Opaque values used only to corroborate all four page contexts; no
    # name/verifier/transaction details appear in the report.
    return (verifier[1],holder[2],holder[3],date_time)


def _summary_footer(lines):
    # Observed page 1 ends with exactly three legal attestation lines (not
    # a total or a new table). Do not retain or authenticate name/DNI.
    need(len(lines)==3 and re.fullmatch(r"el que suscribe .{1,200} , dni nro\.: [0-9]{11} en caracter de titular declara que los datos consignados en este formulario son correctos y",lines[0]) is not None
         and lines[1]=="completos, y que esta declaracion se ha realizado utilizando el software/aplicativo aprobado por la comision arbitral/arca, sin omitir ni falsear dato alguno que deba"
         and lines[2]=="contener siendo fiel expresion de la verdad.","transcript_summary_footer_unverified")


def _table_values(summary,unified,observed,*,native):
    # Same exact source tables from two observed extraction methods. pypdf
    # places the start date immediately after the third coefficient; the
    # sorted operator transcript puts it before the three coefficients.
    header=_NATIVE_UNIFIED_HEADER if native else _UNIFIED_HEADER
    need(summary[:2]==[SUMMARY,_SUMMARY_HEADER] and unified[:2]==[UNIFIED,header]
         and len(summary)==29 and len(unified)==26,"transcript_table_headers_or_count")
    _summary_footer(summary[26:])
    old={};new={}
    for i,label in enumerate(_TRANSCRIPT_LABELS):
        code=str(901+i);prefix=re.escape(code+" "+label)+" "
        a=re.fullmatch(prefix+"("+_COEF+")"+(r" ("+_MONEY+")")*5,summary[i+2])
        if native:
            shape=prefix+"("+_COEF+")"+(r" ("+_COEF+")")*2+"("+_DATE+")"
        else:shape=prefix+"("+_DATE+")"+(r" ("+_COEF+")")*3
        b=re.fullmatch(shape,unified[i+2])
        need(a is not None and b is not None,"transcript_row_shape_or_roster")
        date_text,coefs=(b[4],b.groups()[:3]) if native else (b[1],b.groups()[1:])
        day=datetime.strptime(date_text,"%d/%m/%Y").date()
        need(day.strftime("%d/%m/%Y")==date_text and day<=observed,"transcript_start_date")
        # Preserve exact cents and all four coefficient columns in memory,
        # not just aggregate sums, for the two-extractor comparison.
        old[code]=tuple(Decimal(v.replace(".","").replace(",",".")) for v in a.groups())
        new[code]=(day,*tuple(Decimal(v.replace(",",".")) for v in coefs))
    need(sum((v[0] for v in old.values()),Decimal("0.0000"))==Decimal("1.0000") and
         all(sum((v[i] for v in new.values()),Decimal("0.0000"))==Decimal("1.0000") for i in (1,2,3)),
         "transcript_exact_four_decimal_sums")
    return old,new


def _transcript_tables(pages,observed):
    need(all(sum(page.count(h) for page in pages)==1 for h in (SUMMARY,UNIFIED)),"transcript_table_ambiguity")
    return _table_values(pages[0][11:],pages[1][11:],observed,native=False)


_NATIVE_HEADER=("impuesto sobre los ingresos brutos","convenio multilateral","osiris","cm 05",
                "n° de formulario","n° verificador","cuit:","anticipo:","contribuyente:","secuencia:",
                "sede:","tipo:","solo presentacion")
_NATIVE_UNIFIED_HEADER="jurisdiccion coeficiente ingresos coeficiente gastos coeficiente unificadofecha cesefecha inicio"


def _native_context(lines,owner,exercise,reference,observed):
    # Exact pypdf plain text extraction confirmed on the real original;
    # no generic alternative header, inferred dates or merged pages.
    need(len(lines)>19 and tuple(lines[:13])==_NATIVE_HEADER and lines[14]=="5867", "native_pdf_header")
    verifier=re.fullmatch(r"[0-9]{6}",lines[15])
    holder=re.fullmatch(r"(.{1,200}) (9[0-9]{2})",lines[16])
    filed=re.fullmatch(r"datos ddjj presentada el ("+_DATE+r") - (\d{2}:\d{2}:\d{2}) ante arca, nº de transaccion ([0-9]{10})",lines[18])
    need(re.fullmatch(r"[0-9]{2}-[0-9]{8}-[0-9]",lines[13]) is not None and validate_cuit(lines[13])==owner
         and verifier is not None and holder is not None and holder[2] in CODES
         and lines[17]==exercise+"00 original resto" and filed is not None and filed[3]==reference,"native_pdf_scope_identity_or_sequence")
    date_time=datetime.strptime(filed[1]+" "+filed[2],"%d/%m/%Y %H:%M:%S")
    need(date_time.strftime("%d/%m/%Y %H:%M:%S")==filed[1]+" "+filed[2]
         and date_time.year>int(exercise) and date_time.date()<=observed,"native_pdf_filing_date")
    return (verifier[0],holder[1],holder[2],date_time)


def _native_tables(pages,observed):
    need(all(sum(page.count(h) for page in pages)==1 for h in (SUMMARY,UNIFIED)),"native_pdf_table_ambiguity")
    return _table_values(pages[0][19:],pages[1][19:],observed,native=True)


def review_operator_transcript(pdf_bytes,transcript_bytes,*,expected_owner,exercise,expected_reference,
                               pdf_sha256,transcript_sha256,observed_on,today=None):
    """Strict independent review of the exact observed operator-extracted text.

    Transcript input is a JSON list of four page strings from PyMuPDF
    get_text(sort=True), independently pinned alongside the original PDF.
    The original's four-page container is checked with pypdf. When pages 1
    and 3 have extractable text, require the exact independently observed
    native pypdf layout and exact row-by-row comparison to the transcript.
    Empty text remains an external-only structural review. Two SHA256s and
    even concordant extraction do NOT authenticate the issuer or receipt.
    No coefficient values, identity, money, dates or references returned.
    """
    from am_hub_fiscal_intake import read_unique_json
    try:
        today=datetime.now(TZ).date() if today is None else today
        owner=validate_cuit(expected_owner);_year(exercise)
        need(type(today) is date and type(observed_on) is date and observed_on<=today and int(exercise)<observed_on.year
             and type(expected_reference) is str and re.fullmatch(r"[0-9]{10}",expected_reference),"transcript_expected_scope")
        need(type(pdf_bytes) is bytes and 0<len(pdf_bytes)<=MAX_BYTES and pdf_bytes.startswith(b"%PDF-")
             and type(transcript_bytes) is bytes and 0<len(transcript_bytes)<=500_000 and
             all(type(v) is str and re.fullmatch(r"[a-f0-9]{64}",v) for v in (pdf_sha256,transcript_sha256))
             and pdf_sha256!=transcript_sha256 and sha256(pdf_bytes).hexdigest()==pdf_sha256
             and sha256(transcript_bytes).hexdigest()==transcript_sha256,"transcript_pins")
        reader=PdfReader(BytesIO(pdf_bytes));need(not reader.is_encrypted and len(reader.pages)==4,"transcript_pdf_container")
        # Do not ignore readable native text. The observed pypdf extraction
        # has a distinct reordered header and fused date/last coefficient.
        # Partial extraction or any unexpected readable family stays held.
        native_text=[reader.pages[i].extract_text() or "" for i in (0,2)]
        has_native=[bool(t.strip()) for t in native_text]
        need(all(has_native) or not any(has_native),"native_pdf_partial_text")
        native_contexts=None;native_values=None
        if all(has_native):
            native_pages=[_extracted_lines(p) for p in native_text]
            native_contexts=[_native_context(p,owner,exercise,expected_reference,observed_on) for p in native_pages]
            need(native_contexts[0]==native_contexts[1],"native_pdf_cross_page_scope")
            native_values=_native_tables(native_pages,observed_on)
        doc=read_unique_json(transcript_bytes);need(type(doc) is list and len(doc)==4 and all(type(p) is str and len(p)<=100_000 for p in doc),"transcript_page_count")
        # The other two page strings are retained only as part of the
        # pinned four-page capture. Their contents/headers/layout have not
        # been validated, and no conclusions are drawn from them.
        pages=[_extracted_lines(doc[i]) for i in (0,2)]
        contexts=[_transcript_header(page,owner,exercise,expected_reference,observed_on) for page in pages]
        need(all(c==contexts[0] for c in contexts),"transcript_cross_page_scope")
        values=_transcript_tables(pages,observed_on)
        if native_values is not None:
            need(contexts==native_contexts,"native_transcript_context_mismatch")
            need(values==native_values,"native_transcript_exact_row_mismatch")
        old,new=values;count=len(old);changed=sum(old[code][0]!=new[code][3] for code in old)
        # The prior-period summary coefficient is not the newly declared
        # unified coefficient. No effective-period calculation or inference.
        return dict(_held(),disposition="operator_transcript_archived_original_structural_review_only",
                    archived_original_observed=True,transcript_external_binding_verified=False,
                    native_pdf_exact_rows_matched=native_values is not None,
                    source_table_attribution_checked=True,all_four_sums_exact=True,jurisdiction_count=count,
                    reviewed_transcript_pages=[1,3],unreviewed_transcript_pages=[2,4],
                    summary_vs_unified_difference_count=changed,
                    next_step="recover_accepted_acuse_effective_sequence_and_independent_applicable_period_review")
    except Hold as e:return _held(reason=str(e),transcript_external_binding_verified=False)
    except Exception:return _held(reason="transcript_or_scope_unverified",transcript_external_binding_verified=False)
