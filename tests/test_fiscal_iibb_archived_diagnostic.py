"""One existing CLI entrypoint, exact pinned evidence, redacted HOLD only."""
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
import sys

import pytest

import am_hub_fiscal_iibb_archived_diagnostic as diag
from scripts.fiscal_supervised_intake import main
from test_fiscal_cm03_art10_visible import (
    example as cm_example, pack as cm_pack, scope as cm_scope, NOW as CM_NOW,
)
from test_fiscal_arba_balance_contrast import (
    fixture as arba_fixture, SCOPE as ARBA_CONTEXT, NOW as ARBA_NOW,
)


def make_dir(path):
    path.mkdir()
    path.chmod(0o700)
    return path


def private_file(folder, name, raw):
    path = folder / name
    path.write_bytes(raw); path.chmod(0o600)
    return dict(name=name, sha256=sha256(raw).hexdigest())


def packet(tmp, route):
    primary = make_dir(tmp / "private")
    if route == "cm":
        raw = cm_pack(cm_example()); c = cm_scope(raw)
        fields = dict(holder=c.holder, owner_cuit=c.cuit, period=c.period, filed=c.filed,
                      arca_transaction=c.arca_transaction, sifere_transaction=c.sifere_transaction,
                      activity=c.activity, observed_at=c.observed_at, sede=c.sede)
        specs = {"visible": private_file(primary, "private-visible.json", raw)}
        return primary, None, dict(format=diag.FORMAT, route=list(diag.COMARB), scope=fields, files=specs), CM_NOW
    secondary = make_dir(tmp / "account")
    c=ARBA_CONTEXT
    fields=dict(owner_cuit=c.owner, period=c.period, expected_reference=c.expected_reference,
                expected_due=c.expected_due.isoformat(), expected_filed=c.expected_filed.isoformat(),
                observed_at=c.observed_at)
    raw=arba_fixture()
    specs={role: private_file(primary if role != "account" else secondary,
                {"ddjj":"private-original.pdf","acuse":"private-receipt.pdf","account":"private-account.json"}[role],
                data) for role,data in raw.items()}
    return primary,secondary,dict(format=diag.FORMAT,route=list(diag.ARBA),scope=fields,files=specs),ARBA_NOW


def encode(doc):
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()


def run(primary, secondary, doc, now, *, raw=None):
    return diag.review_archived_iibb_diagnostic(primary, secondary,
            encode(doc) if raw is None else raw, now=now)


def safe(r):
    assert r["disposition"] == "HOLD" and r["calculation"] == "HOLD"
    assert r["external_actions"] == 0
    assert not r["card_scope_verified"] and not r["notice_allowed"]
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert not r["account_transaction_linked"] and not r["detail_transaction_linked"]
    assert not r["country_transaction_linked"] and not r["independently_verified_transaction"]
    for key in ("reported_jurisdictions", "reported_country", "reported_archived_form",
                "reported_account_period", "reported_account_totals", "numeric_comparison_differences"):
        assert key not in r


def redacted(r, doc, primary, secondary):
    safe(r)
    out = json.dumps(r, ensure_ascii=False)
    prohibited = [*doc["scope"].values(), str(primary), *([str(secondary)] if secondary else []),
                  *[v for spec in doc["files"].values() for v in spec.values()],
                  "123456.78", "150.00", "170.00", "58.76", "58.70", "-50.00", "-0.06",
                  "TITULAR FICTICIO", "DEMO actividad profesional ficticia", "PLAN DE PAGOS"]
    # Sede is a jurisdiction code, and route may report jurisdiction labels;
    # only exact longer sensitive tokens and financial figures are excluded.
    for value in prohibited:
        if isinstance(value,str) and len(value)>3:
            assert value not in out


def test_cm_context_review_redacts_figure_identifiers_and_stays_held(tmp_path):
    p,s,d,n=packet(tmp_path,"cm"); before={f.name:f.read_bytes() for f in p.iterdir()}
    r=run(p,s,d,n); redacted(r,d,p,s)
    assert r["diagnostic_status"] == "visible_historical_context_compared"
    assert r["source_role_count"] == 1 and r["source_pins_rechecked"]
    assert r["observations"]["country_reported_jurisdiction_base_sum_matches"]
    assert r["observations"]["positive_base_at_reported_zero_rate"] == {"901":True,"902":False}
    assert "native_pdf_blocked_no_bypass" in r["holds"]
    assert {f.name:f.read_bytes() for f in p.iterdir()} == before


def test_arba_component_diagnostic_and_accumulated_conflict_redacted(tmp_path):
    p,s,d,n=packet(tmp_path,"arba"); before={f:f.read_bytes() for q in (p,s) for f in q.iterdir()}
    r=run(p,s,d,n); redacted(r,d,p,s)
    assert r["diagnostic_status"] == "reported_accumulated_credit_conflict"
    assert r["source_role_count"] == 3 and r["source_pins_rechecked"]
    m=r["observations"]
    assert all(m["deduction_roles_match"].values())
    assert m["period_debit_match"] and m["signed_period_balance_match"]
    assert m["account_period_display_arithmetic_match"]
    assert not m["display_credit_equals_archived_deductions"]
    assert m["display_credit_difference_retained_in_private_comparator"]
    assert not m["accumulated_credit_equals_account_credit_total"]
    assert m["separate_plan_event_observed"] and not m["account_prior_carry_embedded"]
    assert {f:f.read_bytes() for q in (p,s) for f in q.iterdir()} == before


@pytest.mark.parametrize("route",["cm","arba"])
def test_existing_cli_main_prints_only_redacted_hold_and_writes_nothing(tmp_path,monkeypatch,capsys,route):
    p,s,d,n=packet(tmp_path,route)
    actual=diag.review_archived_iibb_diagnostic
    monkeypatch.setattr(diag,"review_archived_iibb_diagnostic",
        lambda primary,secondary,manifest:actual(primary,secondary,manifest,now=n))
    monkeypatch.setattr(sys,"stdin",io.TextIOWrapper(io.BytesIO(encode(d))))
    args=["fiscal_supervised_intake","--private-dir",str(p),"--iibb-archived-diagnostic"]
    if s is not None:args+=["--replay-source-dir",str(s)]
    monkeypatch.setattr(sys,"argv",args)
    before={f:f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()}
    main()
    cap=capsys.readouterr(); r=json.loads(cap.out); assert not cap.err
    redacted(r,d,p,s)
    assert r["diagnostic_status"] in ("visible_historical_context_compared","reported_accumulated_credit_conflict")
    assert {f:f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()} == before


@pytest.mark.parametrize("route", ["cm","arba"])
@pytest.mark.parametrize("mutate", ["missing_scope","missing_owner","wrong_route","wrong_period",
    "unexpected_scope_field","missing_role","extra_role","wrong_extension","traversal","absolute_name","bad_pin"])
def test_scope_and_roles_reject_before_private_io(tmp_path,monkeypatch,route,mutate):
    p,s,d,n=packet(tmp_path,route)
    role=next(iter(d["files"]))
    if mutate=="missing_scope":del d["scope"]
    elif mutate=="missing_owner":del d["scope"]["owner_cuit"]
    elif mutate=="wrong_route":d["route"]=["IVA","NACIONAL"]
    elif mutate=="wrong_period":d["scope"]["period"]="2026-99"
    elif mutate=="unexpected_scope_field":d["scope"]["unknown"]=True
    elif mutate=="missing_role":del d["files"][role]
    elif mutate=="extra_role":d["files"]["other"]={"name":"other.json","sha256":"a"*64}
    elif mutate=="wrong_extension":d["files"][role]["name"]="not-supported.xyz"
    elif mutate=="traversal":d["files"][role]["name"]="../other.json"
    elif mutate=="absolute_name":d["files"][role]["name"]="/private/file.json"
    else:d["files"][role]["sha256"]="x"
    monkeypatch.setattr(diag,"read_private",lambda *a,**k:pytest.fail("must fail before private I/O"))
    r=run(p,s,d,n);safe(r)
    assert "reason" in r and "observations" not in r


@pytest.mark.parametrize("route", ["cm","arba"])
def test_missing_scope_at_actual_cli_is_a_fixed_redacted_hold(tmp_path,monkeypatch,capsys,route):
    p,s,d,n=packet(tmp_path,route)
    del d["scope"]["owner_cuit"]
    monkeypatch.setattr(diag,"read_private",lambda *a,**k:pytest.fail("must fail before private I/O"))
    monkeypatch.setattr(sys,"stdin",io.TextIOWrapper(io.BytesIO(encode(d))))
    argv=["fiscal_supervised_intake","--private-dir",str(p),"--iibb-archived-diagnostic"]
    if s is not None:argv+=["--replay-source-dir",str(s)]
    monkeypatch.setattr(sys,"argv",argv)
    main(); cap=capsys.readouterr(); r=json.loads(cap.out);safe(r)
    assert r["reason"]=="selector_scope_missing_or_incomplete" and not cap.err
    assert str(p) not in cap.out


@pytest.mark.parametrize("route", ["cm","arba"])
@pytest.mark.parametrize("mutate", ["missing_file","bad_pin","loose_permissions","symlink","hardlink","loose_dir"])
def test_private_source_guards_and_fixed_reason(tmp_path,route,mutate):
    p,s,d,n=packet(tmp_path,route); role=next(iter(d["files"]))
    f=p/d["files"][role]["name"]
    if mutate=="missing_file":f.unlink()
    elif mutate=="bad_pin":d["files"][role]["sha256"]="a"*64
    elif mutate=="loose_permissions":f.chmod(0o644)
    elif mutate=="loose_dir":p.chmod(0o755)
    elif mutate in ("symlink","hardlink"):
        other=p/"alternate"; f.rename(other)
        if mutate=="symlink":f.symlink_to(other)
        else:os.link(other,f)
    r=run(p,s,d,n); redacted(r,d,p,s)
    assert r["reason"] in ("private_source_missing_or_unreadable","private_source_pin_mismatch")
    assert r["failed_role"]==role
    assert "observations" not in r


def test_separate_account_directory_and_cm_no_extra_directory(tmp_path,monkeypatch):
    p,s,d,n=packet(tmp_path,"arba")
    monkeypatch.setattr(diag,"read_private",lambda *a,**k:pytest.fail("must fail before private I/O"))
    for secondary in (None,p):
        r=run(p,secondary,d,n);safe(r);assert r["reason"]=="separate_account_source_directory_required"


def test_cm_rejects_secondary_and_primary_relative_directory(tmp_path,monkeypatch):
    p,s,d,n=packet(tmp_path,"cm")
    monkeypatch.setattr(diag,"read_private",lambda *a,**k:pytest.fail("must fail before private I/O"))
    r=run(p,p,d,n);safe(r);assert r["reason"]=="unexpected_secondary_directory"
    r=run(p.name,None,d,n);safe(r);assert r["reason"]=="private_source_directory"


@pytest.mark.parametrize("route", ["cm","arba"])
def test_source_changes_after_comparison_are_not_delivered(tmp_path,monkeypatch,route):
    p,s,d,n=packet(tmp_path,route); actual=diag.read_private; calls={}
    def changed(folder,name,*,limit):
        calls[name]=calls.get(name,0)+1
        raw=actual(folder,name,limit=limit)
        return raw+b" " if calls[name]>1 else raw
    monkeypatch.setattr(diag,"read_private",changed)
    r=run(p,s,d,n);redacted(r,d,p,s)
    assert r["reason"]=="private_source_changed" and "source_pins_rechecked" not in r
    assert "observations" not in r


@pytest.mark.parametrize("route",["cm","arba"])
@pytest.mark.parametrize("mutation", ["unsafe_flag","unsafe_nested_flag","unsafe_linkage","actions",
                                      "leaking_reason","leaking_hold","missing_critical_hold","unexpected_claim","extra_sensitive_value"])
def test_explicit_allowlist_and_safety_guard_even_if_comparator_output_changes(tmp_path,monkeypatch,route,mutation):
    p,s,d,n=packet(tmp_path,route)
    if route=="cm":
        import am_hub_fiscal_cm03_art10_visible as mod
        name="review_historical_art10_visible"
    else:
        import am_hub_fiscal_arba_balance_contrast as mod
        name="compare_historical_arba_balance"
    original=getattr(mod,name)
    secret="NEVER_PRINT_LOCAL_PATH_OR_PRIVATE_AMOUNT"
    def noisy(*args,**kwargs):
        result=original(*args,**kwargs)
        if mutation=="unsafe_flag":result["payment_allowed"]=True
        elif mutation=="unsafe_nested_flag":result["extra"]={"current_credit_availability_verified":True}
        elif mutation=="unsafe_linkage":result["independently_verified_transaction"]=True
        elif mutation=="actions":result["external_actions"]=1
        elif mutation=="leaking_reason":result["reason"]=secret
        elif mutation=="leaking_hold":result["holds"].append(secret)
        elif mutation=="missing_critical_hold":result["holds"].pop(0)
        elif mutation=="unexpected_claim":
            result["reported_summary_columns_labelled" if route=="cm" else "account_prior_carry_embedded"]=True
        else:result["extra_sensitive_value"]=secret
        return result
    monkeypatch.setattr(mod,name,noisy)
    r=run(p,s,d,n);redacted(r,d,p,s)
    assert secret not in repr(r)
    if mutation=="extra_sensitive_value":assert "diagnostic_status" in r
    else:assert "reason" in r and "observations" not in r


@pytest.mark.parametrize("raw",[b"",b"[]",b'{"scope":1,"scope":2}',b"{}"+b" "*diag.MAX_MANIFEST,b'\xff'])
def test_manifest_corruption_holds_before_io(tmp_path,monkeypatch,raw):
    monkeypatch.setattr(diag,"read_private",lambda *a,**k:pytest.fail("must fail before private I/O"))
    r=diag.review_archived_iibb_diagnostic(tmp_path,None,raw,now=CM_NOW)
    safe(r);assert "reason" in r and "observations" not in r


@pytest.mark.parametrize("other",[
    ["--iva-historical-replay"],["--iva-accepted-historical-replay"],["--iva-prefiling-readiness"],
    ["--iva-portal-handoff"],["--notice-review-at","2026-12-29"],
    ["--iva-payable-as-of","2026-12-29"],["--observation"],["--confirmed-notice"],
    ["--detail",""],["--receipt","fake.pdf"],["--external-receipt","fake.png"],
    ["--dossier-as-of","2026-12-29"],["--with-drive-purchases"],
])
def test_cli_modes_are_mutually_exclusive(tmp_path,monkeypatch,capsys,other):
    monkeypatch.setattr(diag,"review_archived_iibb_diagnostic",lambda *a,**k:pytest.fail("mixed modes must not run"))
    monkeypatch.setattr(sys,"argv",["fiscal_supervised_intake","--private-dir",str(tmp_path),
                                   "--iibb-archived-diagnostic",*other])
    with pytest.raises(SystemExit) as exc:main()
    assert exc.value.code==2
    cap=capsys.readouterr()
    assert not cap.out and cap.err == "Expediente no verificable; revisar localmente el alcance y los documentos.\n"
