"""Synthetic-only evidence separation for COMARB Consultas and local issuers."""
from copy import deepcopy
from datetime import date
from hashlib import sha256
from types import SimpleNamespace

import pytest

from am_hub_fiscal_comarb_review import (ISSUERS, SifereFixturePath, code_for,
                                        fixture_read_path, review_observations)

DAY = date(2026,11,4)
CASE = SimpleNamespace(route=("IIBB","COMARB"), cuit="00000000019",
                       period="2026-10", reference="9999999991", sequence="original")
PIN = "a"*64
LABELS = ("caba","santa fe")
FILING = {"ddjj":"b"*64,"acuse":"c"*64}


def fixtures():
    raw = {}
    def evidence(filename):
        raw[filename] = ("DEMO independent observation: "+filename).encode()
        return sha256(raw[filename]).hexdigest()
    common = dict(cuit=CASE.cuit, period=CASE.period, observed_on=DAY.isoformat())
    monthly = dict(common,source="SIFERE_DDJJ_MENSUALES",transaction=CASE.reference,
        sequence=CASE.sequence,jurisdictions=["901","921"],sha256=evidence("sifere-mensuales.pdf"))
    payments = [dict(common,source="SIFERE_PAGOS",jurisdiction=c,status="no_movements_observed",
        sha256=evidence("sifere-pagos-"+c+".pdf")) for c in ["901","921"]]
    balances = [dict(common,source=ISSUERS[c],jurisdiction=c,balance_kind="zero",amount="0.00",
        sha256=evidence("saldo-provincial-"+c+".pdf")) for c in ["901","921"]]
    return dict(scope_sha256=PIN,monthly=monthly,payments=payments,balances=balances),raw


def review(manifest, raw, **changes):
    def read(name):
        if name not in raw:
            raise FileNotFoundError(name)
        return raw[name]
    return review_observations(CASE,PIN,LABELS,DAY,manifest,FILING,read,
        **dict(filing_matched=True,**changes))


def test_declared_zero_and_empty_payments_without_independent_balances_stay_unknown():
    manifest, raw = fixtures()
    manifest["balances"]=[]
    for obs in (None,manifest):
        state, report, hashes=review(obs,raw)
        assert state=="recover_independent_provincial_balances" and hashes is None
        assert all(v["balance"]=="unknown" for v in report["jurisdictions"].values())
        assert report["payment"]=="not_verified" and report["draft"]=="not_authorized"
        assert not any(report[k] for k in ("new_ddjj_allowed","new_vep_allowed","write_attempted"))
    assert report["monthly"]=="operator_observed_match"
    assert all(v["payments"]=="no_movements_observed" for v in report["jurisdictions"].values())


@pytest.mark.parametrize("present",["901","921"])
def test_one_issuer_does_not_reconcile_the_other(present):
    manifest,raw=fixtures()
    manifest["balances"]=[r for r in manifest["balances"] if r["jurisdiction"]==present]
    state,report,hashes=review(manifest,raw)
    assert state=="review_partial_provincial_balances" and hashes is None
    assert report["jurisdictions"][present]["balance"]=="operator_observed_zero"
    other=next(c for c in ["901","921"] if c!=present)
    assert report["jurisdictions"][other]["balance"]=="unknown"


def test_both_issuers_but_no_sifere_corroboration_still_pending():
    manifest,raw=fixtures(); manifest["monthly"]=None; manifest["payments"]=[]
    state,report,hashes=review(manifest,raw)
    assert state=="recover_sifere_corroboration" and hashes is None
    assert all(v["balance"]=="operator_observed_zero" for v in report["jurisdictions"].values())
    assert all(v["payments"]=="unknown" for v in report["jurisdictions"].values())


def test_all_distinct_exact_documents_yield_document_review_not_payment():
    manifest,raw=fixtures()
    base=deepcopy(manifest)
    state,report,hashes=review(manifest,raw)
    assert state=="documentary_match" and len(hashes)==5 and len(set(hashes.values()))==5
    assert report["payment"]=="not_verified" and report["draft"]=="not_authorized"
    assert manifest==base
    assert set(hashes.values()).isdisjoint(FILING.values())
    # Recorded payments don't certify payment, and in a zero declaration
    # require separate review rather than being silently ignored.
    manifest["payments"][0]["status"]="recorded_movements_observed"
    state,report,hashes=review(manifest,raw)
    assert state=="review_sifere_payment_movements" and hashes is None
    assert report["payment"]=="not_verified"


@pytest.mark.parametrize("field,value",[
    ("source","SIFERE"),("source","SIFERE_PAGOS"),("source","AGIP"),
    ("cuit","00000000027"),("period","2026-09"),("observed_on","2026-11-03"),
    ("jurisdiction","902"),("sha256","b"*64),("amount","1.00"),
])
def test_wrong_scope_wrong_issuer_stale_or_duplicate_refused(field,value):
    manifest,raw=fixtures()
    manifest["balances"][1][field]=value
    with pytest.raises(ValueError):
        review(manifest,raw)


def test_distinct_issuer_docs_and_hashes_bound_not_ddjj_or_sifere():
    manifest,raw=fixtures()
    manifest["balances"][1]["sha256"]=manifest["balances"][0]["sha256"]
    raw["saldo-provincial-921.pdf"]=raw["saldo-provincial-901.pdf"]
    with pytest.raises(ValueError): review(manifest,raw)
    manifest,raw=fixtures()
    manifest["balances"][1]["sha256"]=manifest["payments"][0]["sha256"]
    raw["saldo-provincial-921.pdf"]=raw["sifere-pagos-901.pdf"]
    with pytest.raises(ValueError): review(manifest,raw)
    manifest,raw=fixtures()
    raw["saldo-provincial-921.pdf"]=b"different bytes"
    with pytest.raises(ValueError): review(manifest,raw)
    del raw["saldo-provincial-921.pdf"]
    state,report,_=review(manifest,raw)
    assert state=="review_partial_provincial_balances"
    assert report["jurisdictions"]["921"]["balance"]=="unknown"


@pytest.mark.parametrize("kind",["debt","credit"])
def test_provincial_contradiction_never_review_ready(kind):
    manifest,raw=fixtures(); manifest["balances"][1].update(balance_kind=kind,amount="10.00")
    state,report,hashes=review(manifest,raw)
    assert state=="review_provincial_balance_conflict" and hashes is None
    assert report["jurisdictions"]["921"]["balance"]=="operator_observed_"+kind


@pytest.mark.parametrize("changes",[{"transaction":"9999999992"},{"sequence":"rectificativa 1"},
                                      {"jurisdictions":["901","901"]},{"jurisdictions":["901"]}])
def test_latest_monthly_requires_exact_transaction_sequence_and_inventory(changes):
    manifest,raw=fixtures(); manifest["monthly"].update(changes)
    with pytest.raises(ValueError): review(manifest,raw)


@pytest.mark.parametrize("menu,action",[
    (("DDJJ","Mensuales"),"view"),(("DDJJ","Mensuales"),"download"),
    (("Pagos",),"view"),(("Pagos",),"print"),
])
def test_sifere_fixture_allowlist(menu,action):
    assert fixture_read_path(SifereFixturePath(menu,action)).menu==menu


@pytest.mark.parametrize("menu,action",[
    (("SIRPEI","Alícuotas y Coeficientes"),"view"),
    (("DDJJ","Mensuales"),"submit"),(("Pagos",),"create"),
    (("DDJJ","Desconocida"),"view"),(("Consultas",),"view"),
    (("SIFERE",),"view"),(("Pagos",),"generate"),(["Pagos"],"view"),
])
def test_unknown_or_mutating_routes_are_not_authorized_even_fixture(menu,action):
    with pytest.raises(ValueError): fixture_read_path(SifereFixturePath(menu,action))


def test_all_known_geographic_codes_have_a_distinct_issuer_scope_not_a_live_api():
    assert len(ISSUERS)==24 and len(set(ISSUERS.values()))==24
    assert code_for("capital federal")=="901" and code_for("santa fe")=="921"
    assert code_for("cordoba")=="904" and code_for("tucuman")=="924"
    assert "SIFERE" not in ISSUERS.values()
    with pytest.raises(ValueError): code_for("desconocida")
