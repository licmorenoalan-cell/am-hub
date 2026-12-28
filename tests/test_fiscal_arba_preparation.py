from dataclasses import replace
from datetime import date
from decimal import Decimal
from hashlib import sha256

import pytest
from test_fiscal_arba_deduction_replay import OWNER, source_rows, zip_for

from am_hub_fiscal_arba_preparation import Evidence, Scope, prepare_closed_period

DAY = date(2026, 12, 25)
SCOPE = Scope(OWNER, "2026-11", (("476130", Decimal("3.5")),))


def packet():
    def ev(role, data):
        return Evidence(SCOPE, role, DAY, role, sha256(data).hexdigest())
    rows = source_rows()
    rows["B"].append(rows["B"][0][:45] + "2" + rows["B"][0][46:])
    z = zip_for(rows)
    a, b = b"synthetic-registry-reference", b'[["476130","1200.00"]]'
    return dict(registry=(ev("ARBA_LOCAL_SCOPE", a), a),
                income=(ev("INDEPENDENT_INCOME_BASE", b), b),
                source=({r: ev(r, z) for r in "PRB"}, z))


def test_review_only_signed_and_currency_separate():
    r = prepare_closed_period(SCOPE, **packet(), today=DAY)
    assert r["status"] == "documentary_review_only"
    assert r["base"] == {"476130": "1200.00"}
    assert r["source_roles"]["P"]["reported_amounts"]["refunds"] == "2.00"
    assert set(r["source_roles"]["B"]["by_reported_currency_code"]) == {"1", "2"}
    assert r["available_deductions"] is r["prior_applied_usage"] is r["final_payable"] is None
    assert not any(r[k] for k in ("filing_allowed", "import_allowed", "write_allowed"))


@pytest.mark.parametrize("case", ["open", "rate", "missing_role", "wrong_pin", "stale"])
def test_scope_evidence_rejects(case):
    a = packet()
    scope = SCOPE
    if case == "open":
        scope = replace(scope, period="2026-12")
    elif case == "rate":
        scope = replace(scope, activities=(("476130", Decimal("4")),))
    elif case == "missing_role":
        del a["source"][0]["R"]
    elif case == "wrong_pin":
        a["income"] = (a["income"][0], b'[["476130","0.00"]]')
    else:
        a["source"][0]["B"] = replace(a["source"][0]["B"], observed_on=date(2026, 12, 24))
    r = prepare_closed_period(scope, **a, today=DAY)
    assert r["status"] == "hold"
    assert r["final_payable"] is None and not r["filing_allowed"]
    if case in {"missing_role", "stale"}:
        assert r["source_roles"] is None
    else:
        assert r["base"] is None


@pytest.mark.parametrize("case", ["registry_zip", "registry_p_ref", "income_b_ref", "registry_income_ref",
                                  "role_case_alias", "role_space_alias", "malformed_income"])
def test_independence_aliases_hold_entire_packet(case):
    a=packet()
    if case == "registry_zip":
        raw=a["source"][1]
        a["registry"]=(replace(a["registry"][0],digest=sha256(raw).hexdigest()),raw)
    elif case == "registry_p_ref":
        a["registry"]=(replace(a["registry"][0],reference="P"),a["registry"][1])
    elif case == "income_b_ref":
        a["income"]=(replace(a["income"][0],reference="b"),a["income"][1])
    elif case == "registry_income_ref":
        a["income"]=(replace(a["income"][0],reference=a["registry"][0].reference.lower()),a["income"][1])
    elif case == "role_case_alias":
        a["source"][0]["B"]=replace(a["source"][0]["B"],reference="p")
    elif case == "role_space_alias":
        a["source"][0]["B"]=replace(a["source"][0]["B"],reference=" P ")
    else:
        raw=b'[["476130", "unknown"]]'
        a["income"]=(replace(a["income"][0],digest=sha256(raw).hexdigest()),raw)
    r=prepare_closed_period(SCOPE,**a,today=DAY)
    assert r["status"]=="hold" and r["base"] is None and r["source_roles"] is None
    assert r["final_payable"] is None and not r["filing_allowed"]
