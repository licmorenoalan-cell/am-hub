from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import xml.etree.ElementTree as ET
from zipfile import ZipFile
import pytest

from am_hub_fiscal_arba_deduction_replay import HEADERS, NS, EX, NUMERIC, SHEETS, review_historical_deductions

OWNER="00000000019"
AGENT="00000000027"
WHEN="03/11/2026"
def dashed(n):return f"{n[:2]}-{n[2:10]}-{n[10:]}"
def cbu():
    # Synthetic valid check digits; intentionally has leading zero.
    data1="0000001";data2="0000000000001"
    check=lambda d,w: str((-sum(int(a)*b for a,b in zip(d,w)))%10)
    return data1+check(data1,(7,1,3,9,7,1,3))+data2+check(data2,(3,9,7,1,3,9,7,1,3,9,7,1,3))
def fixed(x):return f"{Decimal(x):014.2f}".replace(".",",")
def source_rows():
    a=dashed(AGENT)
    return {"P":[a+WHEN+"FA0000100000002"+fixed("20.00"),
                  a+WHEN+"CA0000100000003"+fixed("-2.00"),
                  a+WHEN+"  0000000000000"+fixed("5.00")],
            "R":[a+WHEN+"0000100000004"+fixed("10.00")],
            "B":[cbu()+a+WHEN+"11"+fixed("30.00")]}
def applied_rows():
    return {"P":[("F","A","1","2",AGENT,WHEN,"20,00",WHEN,"20,00","Alta"),
                 ("C","A","1","3",AGENT,WHEN,"-2,00",WHEN,"-2,00","Alta"),
                 (" "," ","","",AGENT,WHEN,"5,00",WHEN,"5,00","Alta")],
            "R":[("1","4",AGENT,WHEN,"10,00",WHEN,"10,00","Alta")],
            "B":[(AGENT,cbu(),WHEN,"1","1","30,00","1","1","30,00","Alta")]}
def zip_for(rows=None, owner=OWNER, period="202611M", extra=None):
    buf=BytesIO()
    with ZipFile(buf,"w") as z:
        for kind,records in (source_rows() if rows is None else rows).items():
            z.writestr(f"{owner}-{period}-{kind}.txt","\r\n".join(records)+"\r\n")
        if extra: z.writestr(extra,"x")
    return buf.getvalue()
def xml_for(rows=None):
    rows=applied_rows() if rows is None else rows
    wb=ET.Element(NS+"Workbook")
    for name,header in HEADERS.items():
        kind=next((k for k,v in SHEETS.items() if v==name),None)
        ws=ET.SubElement(wb,NS+"Worksheet",{NS+"Name":name})
        t=ET.SubElement(ws,NS+"Table",{NS+"ExpandedColumnCount":"1000",NS+"ExpandedRowCount":"10000000",EX+"FullColumns":"1",EX+"FullRows":"1"})
        for i,rec in enumerate([header]+rows.get(kind,[])):
            r=ET.SubElement(t,NS+"Row",{NS+"Index":"1"} if i==0 else {})
            for j,value in enumerate(rec):
                c=ET.SubElement(r,NS+"Cell")
                data=ET.SubElement(c,NS+"Data",{NS+"Type":"Number" if i>0 and j in NUMERIC.get(kind,()) else "String"})
                data.text=value
        ET.SubElement(ws,EX+"WorksheetOptions")
    return ET.tostring(wb,encoding="utf-8")
def run(z=None,x=None,*,period="2026-11",owner=OWNER,total=Decimal("63.00"),pins=None,observed=date(2026,12,25)):
    z=zip_for() if z is None else z
    x=xml_for() if x is None else x
    return review_historical_deductions(z,x,owner=owner,period=period,observed_on=observed,
        pins=pins or {"source":sha256(z).hexdigest(),"applied":sha256(x).hexdigest()},reported_total=total)
def assert_safe(r):
    assert r["calculation"]=="HOLD" and r["external_actions"]==0
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert OWNER not in str(r) and AGENT not in str(r) and cbu() not in str(r)

def test_signed_matches_amount_and_blank_document_hold():
    r=run()
    assert_safe(r)
    assert r["disposition"]=="documentary_comparison_only"
    assert r["amount_totals_match"] and r["all_positional_rows_match"]
    assert r["roles"]["P"]["source"]=={"gross":"25.00","refunds":"2.00","net":"23.00"}
    assert r["roles"]["P"]["matched_records"]==3 and r["roles"]["P"]["blank_document_matches"]==1
    assert "blank_document_identity_not_proven" in r["holds"]

def test_bank_swapped_position_is_candidate_only():
    src=source_rows()
    line=src["B"][0];src["B"]=[line[:45]+"21"+line[47:]]
    app=applied_rows();r=list(app["B"][0]);r[3]=r[6]="2";r[1]=r[1].lstrip("0");app["B"]=[tuple(r)]
    v=run(zip_for(src),xml_for(app))
    assert_safe(v)
    assert v["amount_totals_match"] and not v["all_positional_rows_match"]
    assert v["roles"]["B"]["matched_records"]==0 and v["roles"]["B"]["reversed_code_candidate_only"]==1
    assert v["roles"]["B"]["applied_cbu_leftpadding_candidates"]==1
    assert "bank_currency_account_position_unverified_no_fx" in v["holds"]

def test_cbu_leftpadding_never_literal_match():
    app=applied_rows();r=list(app["B"][0]);r[1]=r[1].lstrip("0");app["B"]=[tuple(r)]
    v=run(x=xml_for(app))
    assert_safe(v)
    b=v["roles"]["B"]
    assert b["literal_cbu_and_positional_matches"]==0 and b["positional_matches_requiring_cbu_padding"]==1
    assert "bank_cbu_leftpadding_candidate_not_exact_raw_identity" in v["holds"]

@pytest.mark.parametrize("mutation",["duplicate","badsign","wrongdate","badwidth","blankref","badcbu","badagent","badcode","operation","decimal"])
def test_bad_source(mutation):
    s=source_rows()
    if mutation=="duplicate":s["P"].append(s["P"][0])
    if mutation=="bad sign".replace(" ",""):s["P"][1]=s["P"][1][:38]+fixed("2")
    if mutation=="wrongdate":s["R"][0]=s["R"][0][:13]+"03/10/2026"+s["R"][0][23:]
    if mutation=="badwidth":s["R"][0]+=" "
    if mutation=="blankref":s["P"][2]=s["P"][2][:25]+"0000100000001"+s["P"][2][38:]
    if mutation=="badcbu":s["B"][0]="1"+s["B"][0][1:]
    if mutation=="badagent":s["P"][0]=s["P"][0][:12]+"8"+s["P"][0][13:]
    if mutation=="badcode":s["B"][0]=s["B"][0][:45]+"9"+s["B"][0][46:]
    if mutation=="operation":s["R"][0]+="A"
    if mutation=="decimal":s["R"][0]=s["R"][0].replace(",",".")
    r=run(zip_for(s));assert_safe(r);assert r["disposition"]=="HOLD"

@pytest.mark.parametrize("variant",["wrongowner","wrongperiod","extra","missing","pin","open","wrongtotal"])
def test_scope_and_pinned_roles(variant):
    s=source_rows();kw={}
    if variant=="wrongowner":kw["z"]=zip_for(owner=AGENT)
    if variant=="wrongperiod":kw["z"]=zip_for(period="202610M")
    if variant=="extra":kw["z"]=zip_for(extra="../other.txt")
    if variant=="missing":del s["B"];kw["z"]=zip_for(s)
    if variant=="pin":kw["pins"]={"source":"a"*64,"applied":"b"*64}
    if variant=="open":kw["observed"]=date(2026,11,25)
    if variant=="wrongtotal":kw["total"]=Decimal("62")
    r=run(**kw);assert_safe(r)
    if variant=="wrongtotal":assert not r["amount_totals_match"] and "reported_total_mismatch" in r["holds"]
    else:assert r["disposition"]=="HOLD"

@pytest.mark.parametrize("mutation",["badstate","different_amount","different_date","badcbu","decimal","wrong_period","doc_sign","alias_duplicate"])
def test_bad_applied(mutation):
    rows=applied_rows()
    if mutation in ("badcbu","alias_duplicate"):
        b=list(rows["B"][0])
        if mutation=="badcbu":b[1]="1"+b[1][1:];rows["B"]=[tuple(b)]
        else:b[1]=b[1].lstrip("0");rows["B"].append(tuple(b))
    else:
        r=list(rows["P"][0])
        if mutation=="badstate":r[9]="Baja"
        if mutation=="different_amount":r[8]="21,00"
        if mutation=="different_date":r[7]="04/11/2026"
        if mutation=="decimal":r[6]=r[8]="20.00"
        if mutation=="wrong_period":r[5]=r[7]="03/10/2026"
        if mutation=="doc_sign":r[6]=r[8]="-20,00"
        rows["P"][0]=tuple(r)
    r=run(x=xml_for(rows));assert_safe(r);assert r["disposition"]=="HOLD"

@pytest.mark.parametrize("mutation",["missing_sheet","extra_sheet","hidden","row_index","cell_index","formula","extent","dtd","sheet_header","extra_deduction"])
def test_physical_xml_mutations(mutation):
    root=ET.fromstring(xml_for());sheet=root[0];table=sheet[0];row=table[1];cell=row[0]
    if mutation=="missing_sheet":root.remove(root[-1])
    if mutation=="extra_sheet":root.append(ET.fromstring(ET.tostring(sheet)))
    if mutation=="hidden":sheet.set(NS+"Visible","SheetHidden")
    if mutation=="row_index":row.set(NS+"Index","7")
    if mutation=="cell_index":cell.set(NS+"Index","2")
    if mutation=="formula":cell.set(NS+"Formula","=2")
    if mutation=="extent":table.set(NS+"ExpandedRowCount","2")
    if mutation=="sheet_header":table[0][0][0].text="Otro"
    if mutation=="extra_deduction":root[-1][0].append(ET.fromstring(ET.tostring(row)))
    raw=ET.tostring(root,encoding="utf-8")
    if mutation=="dtd":raw=b'<!DOCTYPE Workbook [<!ENTITY x "x">]>'+raw
    r=run(x=raw);assert_safe(r);assert r["disposition"]=="HOLD"

def test_equal_totals_different_document_stays_hold():
    a=applied_rows();r=list(a["R"][0]);r[1]="5";a["R"]=[tuple(r)]
    result=run(x=xml_for(a));assert_safe(result)
    assert result["amount_totals_match"] and not result["all_positional_rows_match"]
    assert result["roles"]["R"]["matched_records"]==0


def paired_pdf(tmp_path, *, wrong_role=False, wrong_period=False):
    from test_fiscal_arba_multipage import SINGLE, ACK_NOV, write_pdf
    # Keep independent arithmetic consistent while using synthetic exported sums.
    # determined8.70 −63 = -54.3; prior100 => accumulated -154.30.
    old="$ 58,70 $ 0,00 $ 0,00 $ 58,70"
    changes=["$ 63,00 $ 0,00 $ 0,00 $ 63,00",
             "$ 10,00 $ 0,00 $ 0,00 $ 10,00",
             "$ 30,00 $ 0,00 $ 0,00 $ 30,00",
             "$ 23,00 $ 0,00 $ 0,00 $ 23,00"]
    if wrong_role:changes[1],changes[2]=changes[2],changes[1]
    zero="$ 0,00 $ 0,00 $ 0,00 $ 0,00"
    detail=SINGLE.replace(old+"\n"+old+"\n"+(zero+"\n")*3,"\n".join(changes+[zero])+"\n")
    detail=detail.replace("$ 58,70\n","$ 63,00\n").replace("$ -50,00","$ -54,30").replace("$ -150,00","$ -154,30")
    ack=ACK_NOV.replace("$-150,00","$-154,30")
    if wrong_period:ack=ack.replace("2026 / 11","2026 / 10")
    return write_pdf(tmp_path/"ddjj.pdf",[detail]),write_pdf(tmp_path/"acuse.pdf",[ack])

@pytest.mark.parametrize("variant",["match","role_mismatch","pair_mismatch","wrong_due","pin_drift"])
def test_independent_pair_conciliation(tmp_path,variant):
    from am_hub_fiscal_arba_deduction_replay import review_historical_packet
    d,a=paired_pdf(tmp_path,wrong_role=variant=="role_mismatch",wrong_period=variant=="pair_mismatch")
    z,x=zip_for(),xml_for()
    pins={k:sha256(v).hexdigest() for k,v in dict(source=z,applied=x,ddjj=d,acuse=a).items()}
    if variant=="pin_drift":pins["acuse"]="1"*64
    r=review_historical_packet(z,x,d,a,owner=OWNER,period="2026-11",expected_reference="999999990",
                               expected_due=date(2026,12,28 if variant=="wrong_due" else 29),
                               observed_on=date(2026,12,25),pins=pins)
    assert_safe(r)
    if variant in {"pair_mismatch","wrong_due","pin_drift"}:assert r["disposition"]=="HOLD"
    else:
        assert r["paired_original_and_ack_match"]
        assert r["amount_totals_match"]
        assert all(r["reported_role_totals_match"].values())==(variant=="match")
        assert ("reported_role_totals_mismatch" in r["holds"])==(variant=="role_mismatch")
