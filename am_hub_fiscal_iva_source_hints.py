"""Conservative layout hints for already-pinned historical evidence failures.

No format inference is authorization, ingestion, calculation or alternate
parser dispatch. Hints never carry owner, rows, amounts, paths or hashes.
"""
from io import BytesIO
from zipfile import ZipFile
import csv
import re
import xml.etree.ElementTree as ET

from openpyxl import load_workbook

from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope
from am_hub_fiscal_iva_documentary_replay import _raw_rows, _xlsx_values


def _unknown():
    return {"layout":"unrecognized_or_unverified",
            "holds":["review_original_capture_and_exact_format"]}


def _need(condition):
    if not condition:
        raise ValueError("source_hint_unverified")


def _fresh(raw,side,owner,*,cols,types,limit):
    # This is intentionally an independent shape check; the real invoice
    # reader still enforces dates, owner relations, monetary components,
    # currency, identity, authorization and complete inventories.
    rows_count=inspect_xlsx_envelope(raw,width=len(cols),max_rows=20002,max_bytes=limit,
               max_unpacked=25*limit,allow_missing_dimension=True,
               allowed_merge=f"A1:{'AD' if side=='compras' else 'AB'}1",allow_missing_merge=True)
    w=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    try:
        _need(w.sheetnames==["Sheet1"] and w.active.sheet_state=="visible")
        s=w.active;s.reset_dimensions()
        def values(row):
            _need(not any(c.data_type in ("e","f") for c in row))
            return tuple(c.value for c in row)
        rows=map(values,s.iter_rows())
        title=next(rows);label="Recibidos" if side=="compras" else "Emitidos"
        _need(title[0]==f"Mis Comprobantes {label} - CUIT {owner}" and all(v is None for v in title[1:]))
        _need(next(rows)==tuple(cols))
        kinds={f"{k} - {v}" for k,v in types.items()}
        unsupported=False;missing_range=False;count=0
        for row in rows:
            _need(len(row)==len(cols) and any(v is not None for v in row));count+=1
            record=dict(zip(cols,row))
            unsupported |= record["Tipo"] not in kinds
            missing_range |= record["Número Hasta"] in ("",None)
        _need(count>0 and count==rows_count-2)
        holds=[]
        if unsupported:holds.append("unsupported_document_type")
        if missing_range:holds.append("missing_required_document_range")
        if not holds:holds.append("review_exact_scope_identity_or_components")
        return {"layout":"mis_comprobantes_xlsx_layout_candidate","holds":holds}
    finally:w.close()


def _accepted(raw,period,*,members,ns,csv_cols,types,limit):
    with ZipFile(BytesIO(raw)) as z:
        info=z.infolist()
        _need(len(info)==len(members) and {m.filename for m in info}==members
              and all(not m.flag_bits&1 and not m.is_dir() for m in info)
              and sum(m.file_size for m in info)<=25*limit)
        raw_xml=z.read("libro_iva.xml")
        _need(not re.search(br"<!\s*(?:DOCTYPE|ENTITY)",raw_xml,re.I))
        root=ET.fromstring(raw_xml);_need(root.tag==ns+"libro_iva")
        nodes=root.findall(ns+"info_presentacion");_need(len(nodes)==1)
        meta=nodes[0]
        _need([n.tag for n in meta]==[ns+"codigo",ns+"periodo",ns+"secuencia"]
              and [n.text for n in meta]==["82010025",period.replace("-",""),"1"])
        unsupported=False
        for side in ("compras","ventas"):
            lines=z.read("comprobantes_"+side+".csv").decode("latin1").splitlines()
            cols=csv_cols(side)
            _need(len(lines)>1 and len(lines)<=20001)
            _need(next(csv.reader([lines[0]],delimiter=";",strict=True))==cols)
            for line in lines[1:]:
                # Do not interpret names, invoice identifiers or monetary
                # values. An exact field count and plain numeric type only
                # identify a shape; shifted/ambiguous input stays unknown.
                values=line.split(";");_need(len(values)==len(cols))
                kind=values[1]
                if kind.startswith('"') and kind.endswith('"') and kind.count('"')==2:kind=kind[1:-1]
                _need(re.fullmatch(r"[0-9]{1,3}",kind) is not None)
                unsupported |= int(kind) not in types
        return {"layout":"accepted_liva_zip_layout_candidate",
                "holds":["unsupported_document_type"] if unsupported else ["review_accepted_components_and_declared_rubrics"]}


def historical_source_hint(raw,role,owner,period):
    """Return fixed aggregate hints only, never a parser recommendation as permission."""
    from am_hub_fiscal_iva_accepted_book_replay import csv_cols,fresh_cols,TYPES,MEMBERS,NS,LIMIT
    try:
        _need(type(raw) is bytes and 0<len(raw)<=LIMIT)
        if role=="accepted_book":
            return _accepted(raw,period,members=MEMBERS,ns=NS,csv_cols=csv_cols,types=TYPES,limit=LIMIT)
        if role not in ("fresh_purchases","fresh_sales"):
            return _unknown()
        side="compras" if role=="fresh_purchases" else "ventas"
        try:
            return _fresh(raw,side,owner,cols=fresh_cols(side),types=TYPES,limit=LIMIT)
        except Exception:
            pass
        try:
            # The other existing reader already checks a distinct F2083
            # envelope, title, columns and every physical row. Only a shape
            # hint: no acceptance by this mode.
            rows=_xlsx_values(raw,side,owner)
            _need(bool(rows))
            return {"layout":"f2083_book_xlsx_layout_candidate",
                    "holds":["not_fresh_mis_comprobantes_xlsx","obtain_exact_original_source_or_separate_review"]}
        except Exception:
            pass
        try:
            rows=_raw_rows(raw,side,owner)
            _need(bool(rows))
            return {"layout":"mis_comprobantes_csv_zip_layout_candidate",
                    "holds":["not_fresh_mis_comprobantes_xlsx","separate_legacy_replay_requires_complete_scoped_packet"]}
        except Exception:
            return _unknown()
    except Exception:
        return _unknown()
