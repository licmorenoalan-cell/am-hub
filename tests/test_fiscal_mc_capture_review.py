from datetime import date
from hashlib import sha256
from io import BytesIO
import json
import os

from openpyxl import Workbook
import pytest

from am_hub_fiscal_iva_accepted_book_replay import fresh_cols
from am_hub_fiscal_mc_capture_review import FORMAT, QUERY_FORMAT, review_capture

OWNER = "00000000019"
PARTY = "00000000027"
OBS = "2026-12-29"
PERIOD = "2026-12"


def row(side, **overrides):
    party = "Emisor" if side == "compras" else "Receptor"
    r = {"Fecha": "28/12/2026", "Tipo": "11 - Factura C", "Punto de Venta": 1,
         "Número Desde": 1, "Número Hasta": 1, "Cód. Autorización": 10000000000000,
         f"Tipo Doc. {party}": "CUIT", f"Nro. Doc. {party}": PARTY,
         f"Denominación {party}": "SYNTHETIC", "Moneda": "$", "Tipo Cambio": 1, "Imp. Total": 100}
    if side == "compras":
        r.update({"Tipo Doc. Receptor": "DNI", "Nro. Doc. Receptor": OWNER[2:10], "Tipo": "8 - Nota de Crédito B"})
    r.update(overrides)
    return r


def workbook(side, rows, *, owner=OWNER, formula=False):
    w = Workbook()
    s = w.active
    s.title = "Sheet1"
    cols = fresh_cols(side)
    s.append(["Mis Comprobantes " + ("Recibidos" if side == "compras" else "Emitidos") + " - CUIT " + owner])
    s.append(cols)
    for r in rows:
        s.append([r.get(k) for k in cols])
    if formula:
        s.cell(3, len(cols), "=1+1")
    f = BytesIO()
    w.save(f)
    return f.getvalue()


def save(folder, name, data):
    p = folder / name
    p.write_bytes(data)
    p.chmod(0o600)
    return {"name": name, "sha256": sha256(data).hexdigest()}


def encode(obj):
    return json.dumps(obj, ensure_ascii=False).encode()


def packet(folder, *, observed=OBS, rows=None, qmods=None, bookmods=None, through="2026-12-28", owner=OWNER):
    folder.chmod(0o700)
    rows = {s: [row(s)] for s in ("ventas", "compras")} if rows is None else rows
    qmods = qmods or {}
    bookmods = bookmods or {}
    specs = {}
    for side in ("ventas", "compras"):
        original = workbook(side, rows[side], **bookmods.get(side, {}))
        query = dict(format=QUERY_FORMAT, owner=owner, represented_owner=owner,
            source="Mis Comprobantes", view="Comprobantes Emitidos" if side=="ventas" else "Comprobantes Recibidos",
            version="2.2.7", role=side, period=PERIOD, observed_on=observed,
            from_date="2026-12-01", through_date=through,
            owner_filter="Emisor" if side=="ventas" else "Receptor",
            extra_filters=False, availability="hasta_el_dia_de_ayer_inclusive",
            export_method="native_excel", row_count=len(rows[side]))
        query.update(qmods.get(side, {}))
        specs[side] = dict(workbook=save(folder, side+".xlsx", original),
                           query=save(folder, side+".json", encode(query)))
    return dict(format=FORMAT, owner=owner, period=PERIOD, observed_on=observed, captures=specs)


def review(tmp_path, packet_obj, today=date(2026,12,29)):
    return review_capture(tmp_path, encode(packet_obj), today=today)


def secure(result):
    assert result["calculation"] == "HOLD"
    assert result["external_actions"] == 0
    assert all(result[k] is False for k in ("authority_verified", "session_verified",
        "source_completeness_verified", "deduction_eligibility_verified", "presentacion_allowed",
        "import_allowed", "vep_allowed", "draft_allowed", "payment_allowed"))
    serialized=json.dumps(result)
    assert OWNER not in serialized and PARTY not in serialized and "sha256" not in serialized
    assert ".xlsx" not in serialized and ".json" not in serialized


def test_provisional_native_document_scope_and_replay_does_not_close(tmp_path):
    manifest=packet(tmp_path)
    r=review(tmp_path, manifest)
    secure(r)
    assert r["disposition"]=="observed_query_inventory_matched",r
    assert r["coverage"]=="provisional_open_month" and r["queried_through"]=="2026-12-28"
    assert r["inventories"]["ventas"]["document_type_counts"]=={"11":1}
    assert r["inventories"]["compras"]["owner_alias_unverified"]==1
    assert r["inventories"]["compras"]["document_type_counts"]=={"8":1}
    assert review(tmp_path,manifest,date(2027,1,1))==r


def test_full_closed_month_query_only(tmp_path):
    m=packet(tmp_path,observed="2027-01-01",through="2026-12-31")
    r=review(tmp_path,m,date(2027,1,1))
    secure(r)
    assert r["coverage"]=="full_month_query_snapshot"
    assert r["refresh_required_before_fiscal_use"] is True


@pytest.mark.parametrize("qmods", [
    {"ventas":{"through_date":"2026-12-31"}},
    {"ventas":{"from_date":"2026-12-02"}},
    {"ventas":{"row_count":2}},
    {"ventas":{"row_count":True}},
    {"ventas":{"extra_filters":True}},
    {"ventas":{"extra_filters":0}},
    {"compras":{"owner_filter":"Emisor"}},
    {"compras":{"represented_owner":PARTY}},
    {"compras":{"role":"ventas"}},
    {"compras":{"version":"2.3.0"}},
    {"compras":{"availability":"sin retraso"}},
])
def test_reject_mismatched_query(tmp_path,qmods):
    r=review(tmp_path,packet(tmp_path,qmods=qmods))
    secure(r)
    assert r["disposition"]=="HOLD"


@pytest.mark.parametrize("rows",[
    [row("ventas", Fecha="29/12/2026")],
    [row("ventas", Fecha="01/11/2026")],
    [row("ventas", **{"Nro. Doc. Receptor":OWNER})],
    [row("ventas", **{"Tipo Doc. Receptor":"DNI","Nro. Doc. Receptor":"00000000"})],
    [row("ventas", **{"Número Hasta":2})],
    [row("ventas", Tipo="11 - Factura A")],
    [row("ventas", **{"Imp. Total":None})],
    [row("ventas", **{"Imp. Total":-1})],
    [row("ventas"), row("ventas",Fecha="27/12/2026")],
])
def test_reject_wrong_or_duplicate_original_rows(tmp_path,rows):
    m=packet(tmp_path,rows={"ventas":rows,"compras":[row("compras")]})
    r=review(tmp_path,m);secure(r)
    assert r["disposition"]=="HOLD"


def test_reject_wrong_receiver_and_title_formula(tmp_path):
    m=packet(tmp_path,rows={"ventas":[row("ventas")],"compras":[row("compras",**{"Nro. Doc. Receptor":"99999999"})]})
    assert review(tmp_path,m)["disposition"]=="HOLD"
    m=packet(tmp_path,bookmods={"compras":{"owner":PARTY}})
    assert review(tmp_path,m)["disposition"]=="HOLD"
    m=packet(tmp_path,bookmods={"compras":{"formula":True}})
    assert review(tmp_path,m)["disposition"]=="HOLD"


def test_native_exact_cuil_receiver_is_documentary_alias_not_equivalence(tmp_path):
    purchases = [row("compras"), row("compras", **{"Tipo Doc. Receptor":"CUIL", "Nro. Doc. Receptor":OWNER,
                                                  "Número Desde":2, "Número Hasta":2})]
    m=packet(tmp_path,observed="2027-01-01",through="2026-12-31",
             rows={"ventas":[row("ventas")],"compras":purchases})
    r=review(tmp_path,m,date(2027,1,1));secure(r)
    assert r["disposition"]=="observed_query_inventory_matched"
    assert r["coverage"]=="full_month_query_snapshot" and r["refresh_required_before_fiscal_use"] is True
    assert r["inventories"]["compras"]["row_count"]==2
    assert r["inventories"]["compras"]["owner_alias_unverified"]==2


@pytest.mark.parametrize("receiver", [("CUIL", PARTY), ("CUIL", OWNER[2:10]), ("CUIL", "00-00000001-9"), ("CUIL", OWNER+" "), ("CUlL", OWNER)])
def test_native_cuil_requires_exact_label_and_full_owner_digits(tmp_path,receiver):
    m=packet(tmp_path,rows={"ventas":[row("ventas")],"compras":[row("compras",**{"Tipo Doc. Receptor":receiver[0],"Nro. Doc. Receptor":receiver[1]})]})
    r=review(tmp_path,m);secure(r)
    assert r["disposition"]=="HOLD"


def test_unknown_document_type_only_aggregate_exception_and_empty_query_not_tax_zero(tmp_path):
    m=packet(tmp_path,rows={"ventas":[row("ventas",Tipo="777 - Tipo desconocido")],"compras":[]})
    r=review(tmp_path,m);secure(r)
    assert r["disposition"]=="observed_query_inventory_matched"
    assert r["inventories"]["ventas"]["unknown_document_type"]==1
    assert r["inventories"]["compras"]["row_count"]==0


def test_reject_changed_same_role_reuse_and_unsafe_paths(tmp_path):
    m=packet(tmp_path)
    (tmp_path/"ventas.xlsx").write_bytes(b"changed")
    assert review(tmp_path,m)["disposition"]=="HOLD"
    m=packet(tmp_path)
    m["captures"]["compras"]["query"]=m["captures"]["ventas"]["query"]
    assert review(tmp_path,m)["disposition"]=="HOLD"
    m=packet(tmp_path)
    (tmp_path/"compras.json").chmod(0o644)
    assert review(tmp_path,m)["disposition"]=="HOLD"
    m=packet(tmp_path)
    (tmp_path/"compras.json").rename(tmp_path/"other.json")
    os.symlink(tmp_path/"other.json",tmp_path/"compras.json")
    assert review(tmp_path,m)["disposition"]=="HOLD"


def test_future_observation_and_early_first_day_hold(tmp_path):
    m=packet(tmp_path,observed="2027-01-01",through="2026-12-31")
    assert review(tmp_path,m)["disposition"]=="HOLD"
    m=packet(tmp_path,observed="2026-12-01",through="2026-11-30")
    assert review(tmp_path,m)["disposition"]=="HOLD"


def mutate_sheet(raw, change):
    from zipfile import ZipFile, ZIP_DEFLATED
    buf=BytesIO()
    with ZipFile(BytesIO(raw)) as src, ZipFile(buf,"w",compression=ZIP_DEFLATED) as dst:
        for path in src.namelist():
            content=src.read(path)
            if path=="xl/worksheets/sheet1.xml":
                content=change(content)
            dst.writestr(path,content)
    return buf.getvalue()


@pytest.mark.parametrize("mutation",["truncated_dimension","duplicate_physical_row","truncated_workbook"])
def test_physical_envelope_holds_hidden_rows_or_corrupt_zip(tmp_path,mutation):
    m=packet(tmp_path)
    original=(tmp_path/"ventas.xlsx").read_bytes()
    if mutation=="truncated_dimension":
        # Physical row 3 remains present; the declared dimension must not
        # let an iterator silently truncate it.
        def edit(xml):
            assert b'A1:AB3' in xml
            return xml.replace(b'A1:AB3',b'A1:AB2',1)
        modified=mutate_sheet(original,edit)
    elif mutation=="duplicate_physical_row":
        def edit(xml):
            import re
            row_xml=re.search(br'<row r="3".*?</row>',xml)
            assert row_xml
            return xml.replace(b'</sheetData>',row_xml.group()+b'</sheetData>',1)
        modified=mutate_sheet(original,edit)
    else:
        modified=original[:-25]
    m["captures"]["ventas"]["workbook"]=save(tmp_path,"ventas.xlsx",modified)
    r=review(tmp_path,m);secure(r)
    assert r["disposition"]=="HOLD"


def native_zero_row(raw, side, trailing=b'<row  r="3"/>', *, extend_dimension=True):
    end = b"AB" if side == "ventas" else b"AD"
    def edit(xml):
        if extend_dimension:
            assert b'A1:' + end + b'2' in xml
            xml = xml.replace(b'A1:' + end + b'2', b'A1:' + end + b'3', 1)
        return xml.replace(b'</sheetData>', trailing+b'</sheetData>', 1)
    return mutate_sheet(raw, edit)


@pytest.mark.parametrize("side", ["ventas", "compras"])
def test_exact_native_zero_row_only_is_documentary_match(tmp_path, side):
    m = packet(tmp_path, rows={s: [] if s == side else [row(s)] for s in ("ventas", "compras")})
    p = tmp_path/(side+".xlsx")
    m["captures"][side]["workbook"] = save(tmp_path,p.name,native_zero_row(p.read_bytes(),side))
    r = review(tmp_path,m)
    secure(r)
    assert r["disposition"] == "observed_query_inventory_matched"
    assert r["inventories"][side]["row_count"] == 0
    assert r["coverage"] == "provisional_open_month"
    assert review(tmp_path,m,date(2027,1,1)) == r


@pytest.mark.parametrize("trailing", [
    b'<row  r="3" hidden="1"/>',
    b'<row  r="3" s="1"/>',
    b'<row  r="3">text</row>',
    b'<row  r="3"><!--hidden--></row>',
    b'<row  r="3"><?hidden value?></row>',
    b'<row  r="3"><c r="A3" t="inlineStr"><is><t>No records</t></is></c></row>',
    b'<row  r="3"><c r="A3"/></row>',
    b'<row  r="3"/><!--hidden-->',
    b'<row  r="3"/><?hidden value?>',
    b'<row  r="3"/><row  r="4"/>',
    b'<row  r="4"/>',
])
def test_zero_native_row_rejects_every_other_payload(tmp_path, trailing):
    m = packet(tmp_path,rows={"ventas":[],"compras":[row("compras")]})
    p=tmp_path/"ventas.xlsx"
    m["captures"]["ventas"]["workbook"]=save(tmp_path,p.name,native_zero_row(p.read_bytes(),"ventas",trailing))
    r=review(tmp_path,m); secure(r)
    assert r["disposition"]=="HOLD"


def test_native_zero_row_does_not_weaken_dimension_or_count_guard(tmp_path):
    m=packet(tmp_path,rows={"ventas":[],"compras":[row("compras")]})
    p=tmp_path/"ventas.xlsx"
    original=p.read_bytes()
    m["captures"]["ventas"]["workbook"]=save(tmp_path,p.name,native_zero_row(original,"ventas",extend_dimension=False))
    assert review(tmp_path,m)["disposition"]=="HOLD"

    m=packet(tmp_path,rows={"ventas":[],"compras":[row("compras")]},qmods={"ventas":{"row_count":1}})
    m["captures"]["ventas"]["workbook"]=save(tmp_path,p.name,native_zero_row(original,"ventas"))
    assert review(tmp_path,m)["disposition"]=="HOLD"


def test_native_zero_row_exception_not_available_for_other_consumers(tmp_path):
    from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope
    raw=native_zero_row(workbook("ventas",[]),"ventas")
    with pytest.raises(ValueError,match="xlsx_physical_layout"):
        inspect_xlsx_envelope(raw,width=28,max_rows=10,max_bytes=100000,max_unpacked=1000000)


def anonymous_b(**overrides):
    values={"Tipo":"6 - Factura B","Tipo Doc. Receptor":99,
            "Nro. Doc. Receptor":0,"Denominación Receptor":None}
    values.update(overrides)
    return row("ventas",**values)


@pytest.mark.parametrize("number",[0,None])
def test_native_factura_b_anonymous_receiver_documentary_only(tmp_path,number):
    m=packet(tmp_path,observed="2027-01-01",through="2026-12-31",
             rows={"ventas":[anonymous_b(**{"Nro. Doc. Receptor":number}),row("ventas")],
                   "compras":[row("compras")]})
    # Different invoice type makes these exact invoice identities distinct.
    r=review(tmp_path,m,date(2027,1,1));secure(r)
    assert r["disposition"]=="observed_query_inventory_matched"
    assert r["coverage"]=="full_month_query_snapshot"
    assert r["inventories"]["ventas"]["anonymous_receiver_unverified"]==1
    assert r["inventories"]["ventas"]["document_type_counts"]=={"6":1,"11":1}
    assert r["inventories"]["compras"]["anonymous_receiver_unverified"]==0
    assert r["calculation"]=="HOLD" and r["authority_verified"] is False


@pytest.mark.parametrize("overrides",[
    {"Tipo":"8 - Nota de Crédito B"},{"Tipo":"11 - Factura C"},{"Tipo":"1 - Factura A"},
    {"Tipo":"777 - Tipo desconocido"},{"Tipo Doc. Receptor":"99"},{"Tipo Doc. Receptor":98},
    {"Tipo Doc. Receptor":"Consumidor Final"},{"Tipo Doc. Receptor":True},
    {"Nro. Doc. Receptor":"0"},{"Nro. Doc. Receptor":1},{"Nro. Doc. Receptor":PARTY},
    {"Nro. Doc. Receptor":False},{"Denominación Receptor":"Identidad inconsistente"},
])
def test_anonymous_receiver_does_not_broaden_other_documents_or_ids(tmp_path,overrides):
    m=packet(tmp_path,rows={"ventas":[anonymous_b(**overrides)],"compras":[row("compras")]})
    r=review(tmp_path,m);secure(r)
    assert r["disposition"]=="HOLD"


def test_anonymous_code_never_accepted_in_received_or_duplicate_sale(tmp_path):
    for purchase in (row("compras",**{"Tipo":"6 - Factura B","Tipo Doc. Emisor":99,"Nro. Doc. Emisor":0,"Denominación Emisor":None}),
                     row("compras",**{"Tipo Doc. Receptor":99,"Nro. Doc. Receptor":0})):
        m=packet(tmp_path,rows={"ventas":[anonymous_b()],"compras":[purchase]})
        assert review(tmp_path,m)["disposition"]=="HOLD"
    m=packet(tmp_path,rows={"ventas":[anonymous_b(),anonymous_b(Fecha="27/12/2026")],"compras":[row("compras")]})
    assert review(tmp_path,m)["disposition"]=="HOLD"


def test_documentary_anonymous_exception_does_not_open_typed_fiscal_ledger():
    from am_hub_fiscal_iva_typed_sources import _native_xlsx
    raw=workbook("ventas",[anonymous_b()])
    with pytest.raises(ValueError):
        _native_xlsx(raw,"ventas",OWNER,PERIOD,reviewed_count=1)
