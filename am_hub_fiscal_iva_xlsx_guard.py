"""Pure ZIP/worksheet physical-envelope validation for observed IVA exports."""
from io import BytesIO
import re
from zipfile import ZipFile
import xml.etree.ElementTree as ET


def _require(condition):
    if not condition:
        raise ValueError("xlsx_physical_layout")


def _xml(raw):
    _require(not re.search(br"<!\s*(?:DOCTYPE|ENTITY)", raw, re.I))
    return ET.fromstring(raw)


def inspect_xlsx_envelope(raw, *, width, max_rows, max_bytes, max_unpacked,
                          complete_rows=False, allow_missing_dimension=False, allowed_merge=None,
                          allow_missing_merge=False, allow_header_only=False,
                          allow_mc_empty_trailing_row=False):
    """Return physical row count; reject ambiguity before openpyxl iteration.

    Coordinates are bounded to A..AD; callers still validate schema, every
    cell and exact reader row count with reset_dimensions().
    """
    _require(type(raw) is bytes and 0 < len(raw) <= max_bytes and 1 <= width <= 30
             and type(allow_header_only) is bool and type(allow_mc_empty_trailing_row) is bool)
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    pkg = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    with ZipFile(BytesIO(raw)) as archive:
        files = archive.infolist()
        names = [p.filename for p in files]
        _require(0 < len(files) <= 100 and len(set(names)) == len(names)
                 and len({n.casefold() for n in names}) == len(names))
        _require(all(not p.flag_bits & 1 and not p.filename.startswith("/")
                     and "\\" not in p.filename and ":" not in p.filename
                     and all(part not in ("", ".", "..") for part in p.filename.rstrip("/").split("/"))
                     and (not p.is_dir() or p.file_size == 0 and any(
                         not member.is_dir() and member.filename.startswith(p.filename) for member in files))
                     for p in files))
        _require(sum(p.file_size for p in files) <= max_unpacked)
        _require({"[Content_Types].xml", "xl/workbook.xml", "xl/_rels/workbook.xml.rels"} <= set(names)
                 and not any(re.search(r"macros|vbaProject|externalLink|embeddings|oleObject", n, re.I) for n in names))
        sheet_paths = [n for n in names if re.fullmatch(r"xl/worksheets/[^/]+\.xml", n)]
        _require(sheet_paths == ["xl/worksheets/sheet1.xml"])
        workbook = _xml(archive.read("xl/workbook.xml"))
        sheet_lists = workbook.findall(ns+"sheets")
        _require(len(sheet_lists) == 1 and len(sheet_lists[0]) == 1)
        sheet = sheet_lists[0][0]
        _require(sheet.tag == ns+"sheet" and sheet.get("state", "visible") == "visible")
        sheet_id = sheet.get(rel+"id")
        links = _xml(archive.read("xl/_rels/workbook.xml.rels"))
        ids = [r.get("Id") for r in links]
        _require(links.tag == pkg+"Relationships" and None not in ids and len(set(ids)) == len(ids)
                 and all(r.tag == pkg+"Relationship" and r.get("TargetMode", "Internal") == "Internal" for r in links))
        worksheet_links = [r for r in links if r.get("Type") == rel[1:-1]+"/worksheet"]
        _require(len(worksheet_links) == 1 and worksheet_links[0].get("Id") == sheet_id
                 and worksheet_links[0].get("Target") in ("worksheets/sheet1.xml", "/xl/worksheets/sheet1.xml"))
        raw_sheet = archive.read(sheet_paths[0])

    root = _xml(raw_sheet)
    if allow_mc_empty_trailing_row:
        # Preserve comments/PIs so the exact blank-row exception cannot hide
        # non-cell payload in the row or sheetData. Existing callers retain
        # the original strict behavior.
        root = ET.fromstring(raw_sheet, parser=ET.XMLParser(
            target=ET.TreeBuilder(insert_comments=True, insert_pis=True)))
    dimensions = root.findall(ns+"dimension")
    areas = root.findall(ns+"sheetData")
    _require(root.tag == ns+"worksheet" and len(areas) == 1
             and len(dimensions) in ((0,1) if allow_missing_dimension else (1,)))
    merges = root.findall(ns+"mergeCells")
    if allowed_merge is None:
        _require(not merges)
    elif not merges and allow_missing_merge:
        pass  # Only the source-ledger mode explicitly permits a plain title.
    else:
        _require(len(merges) == 1 and merges[0].get("count") == "1"
                 and len(merges[0]) == 1 and merges[0][0].tag == ns+"mergeCell"
                 and merges[0][0].get("ref") == allowed_merge)
    rows = areas[0].findall(ns+"row")
    end = chr(64+width) if width <= 26 else "A"+chr(64+width-26)
    _require((1 if allow_header_only else 2) <= len(rows) <= max_rows and len(rows) == len(areas[0])
             and (not dimensions or dimensions[0].get("ref") == f"A1:{end}{len(rows)}"))
    for i, row in enumerate(rows, start=1):
        _require(row.get("r") == str(i))
        cells = row.findall(ns+"c")
        if allow_mc_empty_trailing_row and i == 3:
            # Observed v2.2.7 zero-result native Excel: title/header followed
            # by precisely one explicit self-closing, attribute-free apart
            # from r=3 final row. No placeholders, hidden/styled cells,
            # metadata, comments, PIs, or trailing extra rows accepted.
            _require(len(rows) == 3 and i == 3 and row.attrib == {"r": "3"}
                     and len(row) == 0 and row.text is None and row.tail is None
                     and raw_sheet.count(b'<row  r="3"/></sheetData>') == 1
                     and not (areas[0].text or "").strip()
                     and all(not (r.text or "").strip() and not (r.tail or "").strip()
                             for r in rows))
            continue
        _require(len(cells) == len(row) and 1 <= len(cells) <= width
                 and (not complete_rows or len(cells) == width))
        previous = 0
        for cell in cells:
            found = re.fullmatch(r"([A-Z]|A[A-D])([1-9][0-9]*)", cell.get("r", ""))
            _require(found is not None and int(found.group(2)) == i)
            letters=found.group(1)
            col = ord(letters[-1])-64+(26 if len(letters)==2 else 0)
            _require(previous < col <= width)
            previous = col
    return len(rows)
