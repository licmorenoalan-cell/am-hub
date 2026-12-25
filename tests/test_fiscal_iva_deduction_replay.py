from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO

import pytest
from openpyxl import Workbook

from am_hub_fiscal_iva_deduction_replay import HEADER, review_historical_deductions


AGENT = "00000000000"
DOC = "0000000000000001"
PERIOD = "2026-04"
OBSERVED = date(2026,5,12)


def xlsx(rows, header=HEADER):
    w = Workbook()
    w.active.title = "Hoja1"
    w.active.append(header)
    for row in rows:
        w.active.append(row)
    b = BytesIO()
    w.save(b)
    return b.getvalue()


def row(cert, amount, *, kind="perc", doc_type="FACTURA", **changes):
    d = dict(zip(HEADER, (AGENT, "767", "493" if kind == "perc" else "214",
                          "01/04/2026", cert, "PERCEPCION" if kind == "perc" else "RETENCION",
                          amount, DOC, "01/04/2026", doc_type, "02/04/2026", "SYNTHETIC")))
    d.update(changes)
    return [d[h] for h in HEADER]


def data():
    return {
        "source_ret": xlsx([row("0000000001", 10.25, kind="ret")]),
        "source_perc": xlsx([row("1", 20.25), row("2", 30), row("3",-2.25,doc_type="NOTA DE CREDITO")]),
        "applied_ret": f"767;214;0;{AGENT};;2026-04-01;1;{DOC};0000000001;10.25\n".encode(),
        "applied_perc": (f"493;0;{AGENT};;2026-04-01;1;{DOC};20.25\n"
                         f"493;0;{AGENT};;2026-04-01;1;{DOC};30\n"
                         f"493;0;{AGENT};;2026-04-01;3;{DOC};-2.25\n").encode(),
    }


def review(files, *, pins=None, period=PERIOD, observed=OBSERVED):
    return review_historical_deductions(files, pins or {k: sha256(v).hexdigest() for k,v in files.items()},
                                        period=period, observed_on=observed)


def test_exact_multiset_repeated_base_key_and_restitution():
    result = review(data())
    assert result["historical_match"]
    assert result["ret"]["rows"] == 1
    assert result["perc"] == {"rows": 3, "gross": Decimal("50.25"), "restitution": Decimal("2.25"), "net": Decimal("48.00")}
    assert result["total_net"] == Decimal("58.25")
    assert not result["future_deductions_ready"]
    assert set(result["holds"]) == {"owner_scope_external", "prior_use_not_proven",
                                     "customs_not_proven", "current_source_freshness_not_proven", "perception_certificate_and_tax_not_in_applied"}


@pytest.mark.parametrize("mutation", [
    lambda f: f.update(applied_perc=f["applied_perc"].replace(b";20.25",b";21.25").replace(b";30\n",b";29\n")),
    lambda f: f.update(applied_ret=f["applied_ret"].replace(b";0000000001;",b";0000000002;")),
    lambda f: f.update(applied_perc=f["applied_perc"].replace(b"2026-04",b"2026-03")),
    lambda f: f.update(applied_perc=f["applied_perc"].replace(b";3;",b";1;")),
    lambda f: f.update(applied_ret=f["applied_ret"].replace(b";1;"+DOC.encode(),b";6;"+DOC.encode())),
    lambda f: f.update(applied_perc=f["applied_perc"].replace(b";1;"+DOC.encode(),b";5;"+DOC.encode())),
    lambda f: f.update(applied_ret=b"\xef\xbb\xbf"+f["applied_ret"]),
    lambda f: f.update(applied_ret=f["applied_ret"]+b"\n"),
    lambda f: f.update(source_ret=xlsx([row("0000000001",10.25,kind="ret",**{"Fecha Ingreso":"13/05/2026"})])),
    lambda f: f.update(source_ret=xlsx([row("0000000001",10.251,kind="ret")])),
    lambda f: f.update(source_ret=xlsx([row("0000000001","=10.25",kind="ret")])),
    lambda f: f.update(source_ret=xlsx([row("0000000001",10.25,kind="ret")],header=HEADER[::-1])),
    lambda f: f.update(source_perc=xlsx([row("1",20.25),row("1",30),row("3",-2.25,doc_type="NOTA DE CREDITO")])),
    lambda f: f.update(source_perc=xlsx([row("1",20.25),row("2",30),row("3",-2.25)])),
    lambda f: f.update(source_ret=b"not xlsx"),
    lambda f: f.update(applied_perc=f["applied_perc"].replace(b";493",b";999").replace(b"493;",b"999;")),
])
def test_holds_no_partial_totals(mutation):
    files = data()
    mutation(files)
    result = review(files)
    assert not result["historical_match"]
    assert not result["future_deductions_ready"]
    assert "total_net" not in result and "perc" not in result and "ret" not in result
    assert AGENT not in str(result) and DOC not in str(result)


def test_ambiguous_repeated_full_key_even_if_multiplicity_matches():
    files = data()
    files["source_perc"] = xlsx([row("1",20.25),row("2",20.25),row("3",-2.25,doc_type="NOTA DE CREDITO")])
    files["applied_perc"] = files["applied_perc"].replace(b";30\n", b";20.25\n")
    r = review(files)
    assert not r["historical_match"]
    assert "ambiguous_full_key" in r["holds"]


def test_byte_pin_required_and_period_closed():
    files=data()
    pins={key:sha256(v).hexdigest() for key,v in files.items()}
    files["applied_ret"] += b"\n"
    assert "pin_mismatch" in review(files,pins=pins)["holds"]
    assert "historical_period_not_closed" in review(data(),observed=date(2026,4,30))["holds"]


def test_scope_external_no_production_eligibility_even_when_same_totals():
    assert not review(data())["future_deductions_ready"]


def mutate_sheet(raw, mutate, extra=None):
    from zipfile import ZipFile
    b=BytesIO()
    with ZipFile(BytesIO(raw)) as original, ZipFile(b,"w") as out:
        for member in original.infolist():
            payload=original.read(member)
            out.writestr(member.filename, mutate(payload) if member.filename=="xl/worksheets/sheet1.xml" else payload)
        if extra is not None:
            out.writestr(extra, b"")
    return b.getvalue()


def test_hidden_physical_row_cannot_reconcile():
    files=data()
    raw=xlsx([row("0000000001",10.25,kind="ret"),row("0000000002",999,kind="ret")])
    files["source_ret"]=mutate_sheet(raw,lambda x:x.replace(b'A1:L3',b'A1:L2'))
    assert not review(files)["historical_match"]


@pytest.mark.parametrize("mutate", [
    lambda x:x.replace(b'r="B2"',b'r="A2"'),
    lambda x:x.replace(b'r="B2"',b'r="B3"'),
    lambda x:x.replace(b'r="B2"',b'r="M2"'),
    lambda x:x.replace(b'<row r="2"',b'<row r="1"'),
])
def test_physical_coordinate_drifts(mutate):
    files=data()
    files["source_ret"]=mutate_sheet(files["source_ret"],mutate)
    assert not review(files)["historical_match"]


@pytest.mark.parametrize("extra", ["../outside.xml","xl/worksheets/sheet2.xml","xl/externalLinks/externalLink1.xml"])
def test_unsafe_zip_members(extra):
    files=data()
    files["source_ret"]=mutate_sheet(files["source_ret"],lambda x:x,extra=extra)
    assert not review(files)["historical_match"]


def test_duplicate_numeric_certificate_alias_is_held_not_merged():
    files=data()
    files["source_perc"]=xlsx([row("1",20.25),row("0001",30),row("3",-2.25,doc_type="NOTA DE CREDITO")])
    assert "duplicate_certificate" in review(files)["holds"]


def test_unexpected_merged_cells_hold():
    files=data()
    files["source_ret"]=mutate_sheet(files["source_ret"],lambda x:x.replace(
        b"</sheetData>",b'</sheetData><mergeCells count="1"><mergeCell ref="A1:B1"/></mergeCells>'))
    assert not review(files)["historical_match"]


def test_guard_requires_explicit_layout_for_absent_dimension_merged_title():
    from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope
    import re
    w=Workbook()
    w.active.append(["Synthetic title"]+[None]*14)
    w.active.merge_cells("A1:O1")
    w.active.append([str(i) for i in range(15)])
    b=BytesIO()
    w.save(b)
    raw=mutate_sheet(b.getvalue(),lambda x:re.sub(br'<dimension [^>]*/>',b'',x))
    args=dict(width=15,max_rows=3,max_bytes=100000,max_unpacked=1000000)
    with pytest.raises(ValueError):
        inspect_xlsx_envelope(raw,**args)
    assert inspect_xlsx_envelope(raw,**args,allow_missing_dimension=True,allowed_merge="A1:O1")==2


def test_workbook_relationship_must_point_to_physically_checked_sheet():
    from zipfile import ZipFile
    files=data()
    b=BytesIO()
    with ZipFile(BytesIO(files["source_ret"])) as original, ZipFile(b,"w") as out:
        for member in original.infolist():
            payload=original.read(member)
            if member.filename=="xl/_rels/workbook.xml.rels":
                payload=payload.replace(b"/xl/worksheets/sheet1.xml",b"/xl/decoy.xml")
            out.writestr(member.filename,payload)
    files["source_ret"]=b.getvalue()
    assert not review(files)["historical_match"]
