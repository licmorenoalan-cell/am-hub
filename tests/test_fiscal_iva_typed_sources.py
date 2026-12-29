from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from openpyxl import Workbook
from am_hub_fiscal_iva_accepted_book_replay import fresh_cols
from am_hub_fiscal_iva_typed_sources import XLSX,ZIP,FORMAT,review_typed_ledger

OWNER="00000000019";OTHER="00000000027";PERIOD="2026-01";DAY=date(2026,2,1);EVIDENCE=b"SYNTHETIC zero or exact reviewed query observation"

def book(*,rows=True,missing=False):
    w=Workbook();s=w.active;s.title="Sheet1";cols=fresh_cols("compras");s.append(["Mis Comprobantes Recibidos - CUIT "+OWNER]);s.append(cols)
    if rows:
        r={k:None for k in cols};r.update({"Fecha":"01/01/2026","Tipo":"1 - Factura A","Punto de Venta":1,"Número Desde":1,"Número Hasta":1,"Cód. Autorización":10000000000000,"Tipo Doc. Emisor":"CUIT","Nro. Doc. Emisor":OTHER,"Denominación Emisor":"SYNTHETIC","Tipo Doc. Receptor":"CUIT","Nro. Doc. Receptor":OWNER,"Moneda":"$","Tipo Cambio":1,"Neto Grav. IVA 21%":100,"IVA 21%":21,"Neto Gravado Total":100,"Total IVA":21,"Imp. Total":121,"Neto No Gravado":None if missing else 0,"Op. Exentas":0,"Otros Tributos":0});s.append([r[k] for k in cols])
    b=BytesIO();w.save(b);return b.getvalue()

def check(raw,n,kind=XLSX,proof=EVIDENCE,**kw):
    m=dict(format=FORMAT,source_kind=kind,role="compras_raw",owner=OWNER,period=PERIOD,observed_on=DAY.isoformat(),source_sha256=sha256(raw).hexdigest(),query_evidence_sha256=sha256(proof).hexdigest(),coverage="complete_exact_filter_reviewed",row_count=n)
    return review_typed_ledger(raw=raw,source_kind=kind,role="compras_raw",owner=OWNER,period=PERIOD,observed_on=DAY,review_bytes=json.dumps(m).encode(),query_evidence_bytes=proof,**kw)

def test_typed_native_original_and_full_raw_cell_pin():
    b=book();r=check(b,1,include_private_native=True);assert r["disposition"]=="typed_inventory_review_only",r
    assert r["document_exceptions"]==0 and r["count"]==1 and r["calculation"]=="HOLD"
    row=next(iter(r["private_native"].values()));assert row.classification.native_vat==21 and row.identity["owner"]==OWNER
    assert "private_native" not in check(b,1)
    assert check(b,1,kind=ZIP)["disposition"]=="HOLD"

def test_empty_original_and_zero_query_not_missing_or_nonempty():
    r=check(book(rows=False),0);assert r["disposition"]=="empty_export_and_observation_review_only",r
    assert r["calculation"]=="HOLD" and not r["authority_verified"]
    assert check(book(),0)["disposition"]=="HOLD"
    assert check(book(rows=False),0,proof=b"")["disposition"]=="HOLD"
    assert check(b"",0)["disposition"]=="HOLD"

def test_missing_ancillary_is_held_not_treated_as_zero():
    assert check(book(missing=True),1)["document_exceptions"]==1


def test_typed_source_specs_feed_existing_native_inventory(tmp_path):
    from am_hub_fiscal_iva_recurrence import raw_inventory,PacketFiles
    from test_fiscal_iva_recurrence import save
    tmp_path.chmod(0o700)
    # Both roles genuine typed header-only sources and separate exact reviews;
    # an empty current native inventory is documentary, never authority.
    specs={}
    for role in ("compras_raw","ventas_raw"):
        side=role.split("_")[0];w=Workbook();s=w.active;s.title="Sheet1";s.append(["Mis Comprobantes "+("Recibidos" if side=="compras" else "Emitidos")+" - CUIT "+OWNER]);s.append(fresh_cols(side));buf=BytesIO();w.save(buf);raw=buf.getvalue()
        src=save(tmp_path,role+".xlsx",raw);proof=save(tmp_path,role+".txt",("SYNTHETIC exact query "+role).encode())
        m=dict(format=FORMAT,source_kind=XLSX,role=role,owner=OWNER,period=PERIOD,observed_on=DAY.isoformat(),source_sha256=src["sha256"],query_evidence_sha256=proof["sha256"],coverage="complete_exact_filter_reviewed",row_count=0)
        review=save(tmp_path,role+".json",m)
        specs[role]=dict(src,source_kind=XLSX,review=review,query_evidence=proof)
    rows,pins=raw_inventory(PacketFiles(tmp_path),specs,dict(owner=OWNER,period=PERIOD),DAY)
    assert rows=={} and len(set(pins.values()))==2
    import pytest
    specs["ventas_raw"]["query_evidence"]=specs["compras_raw"]["query_evidence"]
    with pytest.raises(ValueError):raw_inventory(PacketFiles(tmp_path),specs,dict(owner=OWNER,period=PERIOD),DAY)


def test_acquired_intake_typed_originals_are_audited_not_repackaged_or_prepared(tmp_path,monkeypatch):
    from test_fiscal_iva_acquired_intake import setup,run,safe
    from test_fiscal_iva_recurrence import save,TODAY,CURRENT,OWNER as CASE_OWNER
    from am_hub_fiscal_iva_acquired_intake import FORMAT_TYPED
    f=setup(tmp_path,monkeypatch);capture=f["capture"];capture["format"]=FORMAT_TYPED;source=f["sources"]
    for role in ("compras_raw","ventas_raw"):
        side=role.split("_")[0];w=Workbook();s=w.active;s.title="Sheet1";s.append(["Mis Comprobantes "+("Recibidos" if side=="compras" else "Emitidos")+" - CUIT "+CASE_OWNER]);s.append(fresh_cols(side));buf=BytesIO();w.save(buf)
        src=save(source,role+"-typed.xlsx",buf.getvalue());proof=save(source,role+"-typed-query.txt",("SYNTHETIC exact filter "+role).encode())
        review=save(source,role+"-typed-review.json",dict(format=FORMAT,source_kind=XLSX,role=role,owner=CASE_OWNER,period=CURRENT,observed_on=TODAY.isoformat(),source_sha256=src["sha256"],query_evidence_sha256=proof["sha256"],coverage="complete_exact_filter_reviewed",row_count=0))
        capture["sources"][role]=dict(source_kind=XLSX,file=src,review=review,query_evidence=proof)
    r=run(f);safe(r)
    assert r["disposition"]=="acquired_documentary_review_only",r
    assert r["typed_source_inventory"]["compras_raw"]["count"]==0
    assert r["source_states"]["ventas_raw"]=="empty_export_and_observation_review_only"
    assert r["preparation_state"]=="HOLD_typed_prefiling_manifest_not_yet_supported"
    assert r["initial_missing_classifications"] is None and "private_audit" not in r
    capture["sources"]["compras_raw"]["source_kind"]=ZIP
    assert run(f)["disposition"]=="HOLD"


def test_source_evidence_cannot_be_reused_as_independent_proof(tmp_path):
    from am_hub_fiscal_iva_recurrence import PacketFiles
    from test_fiscal_iva_recurrence import save
    import pytest
    tmp_path.chmod(0o700);ref=save(tmp_path,"proof.txt",b"SYNTHETIC evidence")
    reader=PacketFiles(tmp_path);reader.reserve_typed_source([ref]);assert reader.read_typed_source(ref)==b"SYNTHETIC evidence"
    with pytest.raises(ValueError):reader.read(ref)
    alias=save(tmp_path,"alias.txt",b"SYNTHETIC evidence")
    with pytest.raises(ValueError):reader.read(alias)
    reader=PacketFiles(tmp_path);reader.read(ref)
    with pytest.raises(ValueError):reader.reserve_typed_source([alias])


def test_typed_source_pin_changes_when_exact_query_provenance_changes():
    b=book();a=check(b,1,proof=b"SYNTHETIC proof A",include_private_native=True);z=check(b,1,proof=b"SYNTHETIC proof B",include_private_native=True)
    assert set(a["private_native"]).isdisjoint(z["private_native"])


def typed_zero_check(raw,side,*,count=0,owner=OWNER,period=PERIOD,observed=DAY,proof=EVIDENCE):
    role=side+"_raw"
    m=dict(format=FORMAT,source_kind=XLSX,role=role,owner=owner,period=period,observed_on=observed.isoformat(),
           source_sha256=sha256(raw).hexdigest(),query_evidence_sha256=sha256(proof).hexdigest(),
           coverage="complete_exact_filter_reviewed",row_count=count)
    return review_typed_ledger(raw=raw,source_kind=XLSX,role=role,owner=owner,period=period,
                              observed_on=observed,review_bytes=json.dumps(m).encode(),
                              query_evidence_bytes=proof,include_private_native=True)


def test_exact_zero_result_trailing_physical_row_in_native_typed_v2():
    from test_fiscal_mc_capture_review import native_zero_row,workbook
    for side in ("ventas","compras"):
        original=workbook(side,[])
        for raw in (original,native_zero_row(original,side)):
            r=typed_zero_check(raw,side)
            assert r["disposition"]=="empty_export_and_observation_review_only",r
            assert r["count"]==0 and r["private_native"]=={} and r["document_exceptions"]==0
            assert r["calculation"]=="HOLD" and not r["authority_verified"] and not r["writer_enabled"]
            assert r["external_actions"]==0
        # The reviewed zero-result shape cannot be selected by a nonzero
        # review count, by a missing proof, or by an open period.
        raw=native_zero_row(original,side)
        assert typed_zero_check(raw,side,count=1)["disposition"]=="HOLD"
        assert typed_zero_check(raw,side,count=False)["disposition"]=="HOLD"
        assert typed_zero_check(raw,side,proof=b"")["disposition"]=="HOLD"
        assert typed_zero_check(raw,side,period=DAY.strftime("%Y-%m"))["disposition"]=="HOLD"
        assert typed_zero_check(raw,side,owner=OTHER)["disposition"]=="HOLD"
        assert raw!=original


def test_zero_native_typed_rejects_malformed_physical_trailing_row():
    from test_fiscal_mc_capture_review import native_zero_row,workbook
    trailing_variants=(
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
        b'<row r="3"/>',  # not the exact observed native exception
    )
    for side in ("ventas","compras"):
        original=workbook(side,[])
        for trailing in trailing_variants:
            r=typed_zero_check(native_zero_row(original,side,trailing),side)
            assert r["disposition"]=="HOLD" and "private_native" not in r
        assert typed_zero_check(native_zero_row(original,side,extend_dimension=False),side)["disposition"]=="HOLD"
    # Actual data is never normalized into an empty result by the exception.
    assert typed_zero_check(book(), "compras", count=0)["disposition"]=="HOLD"


def test_nonempty_native_typed_does_not_admit_an_extra_empty_row():
    from test_fiscal_mc_capture_review import mutate_sheet
    original=book()
    def change(xml):
        return xml.replace(b'A1:AD3',b'A1:AD4',1).replace(b'</sheetData>',b'<row  r="4"/></sheetData>',1)
    modified=mutate_sheet(original,change)
    assert modified!=original
    for count in (0,1,2):
        assert typed_zero_check(modified,"compras",count=count)["disposition"]=="HOLD"
