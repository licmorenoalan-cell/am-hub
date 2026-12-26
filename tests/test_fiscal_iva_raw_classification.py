from dataclasses import replace
from datetime import date
from decimal import Decimal
from hashlib import sha256

import pytest

from am_hub_fiscal_iva_raw_classification import (
    inspect_inventory, review_manifest, ReviewManifest, ReviewedEntry)
from test_fiscal_iva_documentary_replay import OWNER, OTHER, PERIOD, case, raw

AS_OF = date(2027,1,4)
D=Decimal
REVIEWS=(("ventas_raw","a"*64),("compras_raw","b"*64))
PROFILE="c"*64


def packet(extra=False):
    return {k:v for k,v in case(extra=extra).items() if k.endswith("_raw")}


def manifest(files, entries=None):
    pins={k:sha256(v).hexdigest() for k,v in files.items()}
    rows=inspect_inventory(files=files,owner=OWNER,period=PERIOD,pins=pins)
    if entries is None:
        entries=[]
        for row in rows:
            if row.role=="ventas_raw":
                treatment,reason="sale_debit","business_sale"
            elif row.kind==3:
                treatment,reason="purchase_credit_note","linked_purchase_credit_note"
            elif row.native_vat==0:
                treatment,reason="included_no_credit","business_purchase_no_credit"
            else:
                treatment,reason="purchase_candidate_cf","business_purchase_candidate"
            entries.append(ReviewedEntry(row.row_pin,row.role,treatment,reason,row.native_vat,
                         (row.native_vat*row.exchange).quantize(D(".01")),"d"*64,
                         "e"*64 if row.currency=="USD" else None,
                         "f"*64 if row.kind==3 else None))
    return ReviewManifest(OWNER,PERIOD,tuple(pins.items()),REVIEWS,PROFILE,AS_OF,AS_OF,tuple(entries))


def check(files,m):
    out=review_manifest(files=files,manifest=m,as_of=AS_OF)
    assert out["calculation"]=="HOLD" and not out["eligibility_verified"] and not out["authority_verified"]
    assert not any(out[k] for k in ("presentacion_allowed","import_allowed","vep_allowed","draft_allowed","payment_allowed","external_actions"))
    assert OWNER not in str(out) and OTHER not in str(out)
    return out


def test_pre_filing_explicit_classification_needs_no_historical_f2083():
    f=packet(extra=True);m=manifest(f);r=check(f,m)
    assert r["disposition"]=="classification_complete_unverified"
    assert r["reviewed_row_count"]==5
    assert r["classification_counts"]=={"sale_debit":1,"purchase_candidate_cf":2,"purchase_credit_note":1,"included_no_credit":1}
    assert r["candidate_totals_ars"]=={"sale_debit":"21.00","purchase_candidate_cf":"66927.00","purchase_credit_note":"10.50"}


def test_explicit_hold_no_default_or_zero_claim():
    f=packet();m=manifest(f)
    e=m.entries[1];h=replace(e,treatment="hold",reason="historical_membership_only",candidate_ars=D(0),evidence_sha256=None)
    r=check(f,replace(m,entries=(m.entries[0],h)+m.entries[2:]))
    assert r["disposition"]=="review_exceptions" and r["reviewed_row_count"]==4
    assert r["exception_counts"]=={"historical_membership_only":1}


@pytest.mark.parametrize("mutator",[
    lambda m:replace(m,entries=m.entries[:-1]),
    lambda m:replace(m,entries=m.entries[:-1]+(m.entries[0],)),
    lambda m:replace(m,owner=OTHER),
    lambda m:replace(m,period="2027-01"),
    lambda m:replace(m,observed_on=date(2027,1,3)),
    lambda m:replace(m,reviewed_on=date(2027,1,5)),
    lambda m:replace(m,source_reviews=m.source_pins),
    lambda m:replace(m,source_reviews=(REVIEWS[0],REVIEWS[0])),
    lambda m:replace(m,profile_review_sha256="a"*64),
    lambda m:replace(m,entries=(replace(m.entries[0],row_pin="9"*64),)+m.entries[1:]),
    lambda m:replace(m,entries=(replace(m.entries[0],role="compras_raw"),)+m.entries[1:]),
    lambda m:replace(m,entries=(replace(m.entries[0],reason="unknown"),)+m.entries[1:]),
    lambda m:replace(m,entries=(replace(m.entries[0],source_native_vat=D("20.99")),)+m.entries[1:]),
    lambda m:replace(m,entries=(replace(m.entries[0],source_native_vat=21),)+m.entries[1:]),
    lambda m:replace(m,entries=(replace(m.entries[0],candidate_ars=D("21.001")),)+m.entries[1:]),
    lambda m:replace(m,entries=(replace(m.entries[0],candidate_ars=D("NaN")),)+m.entries[1:]),
    lambda m:replace(m,entries=(replace(m.entries[0],evidence_sha256=None),)+m.entries[1:]),
    lambda m:replace(m,entries=(replace(m.entries[0],evidence_sha256=m.entries[0].row_pin),)+m.entries[1:]),
    lambda m:replace(m,entries=m.entries[:2]+(replace(m.entries[2],exchange_evidence_sha256=None),)+m.entries[3:]),
    lambda m:replace(m,entries=m.entries[:2]+(replace(m.entries[2],candidate_ars=D("42")),)+m.entries[3:]),
    lambda m:replace(m,entries=m.entries[:-1]+(replace(m.entries[-1],linkage_evidence_sha256=None),)),
    lambda m:replace(m,entries=m.entries[:-1]+(replace(m.entries[-1],treatment="documented_excluded",reason="documented_non_business",candidate_ars=D(0),linkage_evidence_sha256=None),)),
])
def test_invalid_manifest_or_candidate_never_emits_partial_totals(mutator):
    f=packet();m=manifest(f);r=check(f,mutator(m))
    assert r["disposition"]=="held_manifest" and "candidate_totals_ars" not in r


def test_original_full_row_pin_changes_even_unprojected_field():
    f=packet();m=manifest(f)
    changed=dict(f);changed["ventas_raw"]=raw("ventas",[(1,1,"ARS",1,100,21)],modify=lambda d:d.update({"Cód. Autorización":"20000000000000"}))
    assert check(changed,m)["reason"]=="source_pin_mismatch"
    changed_pins=tuple((k,sha256(v).hexdigest()) for k,v in changed.items())
    assert check(changed,replace(m,source_pins=changed_pins))["reason"]=="classification_identity"


@pytest.mark.parametrize("modify",[
    lambda d:d.update({"Tipo Doc. Receptor":"86"}),
    lambda d:d.update({"Imp. Total":"121,01"}),
    lambda d:d.update({"IVA 21%":"20,99","Total IVA":"20,99","Imp. Total":"120,99"}),
])
def test_objective_source_exceptions_cannot_be_dismissed_as_candidate_or_excluded(modify):
    f=packet();f["compras_raw"]=raw("compras",[(1,2,"ARS",1,100,21)],modify=modify)
    m=manifest(f)
    assert check(f,m)["reason"]=="source_exception_must_hold"
    e=m.entries[1]
    held=replace(e,treatment="hold",reason="pending_business_review",candidate_ars=D(0),evidence_sha256=None)
    r=check(f,replace(m,entries=(m.entries[0],held)))
    assert r["disposition"]=="review_exceptions" and len(r["exception_counts"])==2


def test_documented_exclusion_requires_reason_and_evidence_and_no_credit_claim():
    f=packet();m=manifest(f);e=m.entries[1]
    good=replace(e,treatment="documented_excluded",reason="documented_non_business",candidate_ars=D(0))
    r=check(f,replace(m,entries=(m.entries[0],good)+m.entries[2:]))
    assert r["classification_counts"]["documented_excluded"]==1
    bad=replace(good,evidence_sha256=None)
    assert check(f,replace(m,entries=(m.entries[0],bad)+m.entries[2:]))["disposition"]=="held_manifest"


def rename_capture(data, new_timestamp):
    from io import BytesIO
    from zipfile import ZipFile
    out=BytesIO()
    with ZipFile(BytesIO(data)) as old, ZipFile(out,"w") as new:
        member=old.infolist()[0]
        new.writestr(member.filename.replace("20270104-1234",new_timestamp),old.read(member))
    return out.getvalue()


@pytest.mark.parametrize("stamp,reason", [
    ("20261201-1234","source_capture_before_close"),
    ("20260104-1234","source_capture_before_close"),
    ("20270105-1234","source_capture_day_mismatch"),
    ("20270103-1234","source_capture_day_mismatch"),
    ("20271340-9999","source_capture_timestamp"),
])
def test_embedded_capture_date_cannot_predate_close_drift_or_be_invalid(stamp,reason):
    from am_hub_fiscal_iva_raw_classification import ClassificationHold
    f=packet();f["ventas_raw"]=rename_capture(f["ventas_raw"],stamp)
    # If standalone inventory rejects malformed/unclosed capture, no manifest
    # can be made. For valid closed timestamps, re-pin and regenerate rows to
    # prove day mismatch independently of old token mismatch.
    try:
        m=manifest(f)
    except ClassificationHold as e:
        assert str(e)==reason
        return
    assert check(f,m)["reason"]==reason
