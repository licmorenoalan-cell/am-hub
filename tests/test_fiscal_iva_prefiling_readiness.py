from datetime import date
from hashlib import sha256
from decimal import Decimal
from pathlib import Path
import json
import os
from dataclasses import asdict

import pytest

from am_hub_fiscal_iva_prefiling_readiness import review_prefiling_packet,decode_prefiling_scope,FORMAT,SCOPE_NAME
from am_hub_fiscal_operator_scope import card_revision
from test_fiscal_iva_historical_replay import projection
from test_fiscal_iva_raw_classification import packet, manifest, AS_OF, OWNER, PERIOD


def save_scope(p,scope):
    data=json.dumps(scope).encode()
    (p/SCOPE_NAME).write_bytes(data);(p/SCOPE_NAME).chmod(0o600)
    return sha256(data).hexdigest()


def setup(tmp_path,monkeypatch,complete=False):
    p=tmp_path/"case";s=tmp_path/"source";p.mkdir(mode=0o700);s.mkdir(mode=0o700)
    scope=json.loads(projection()); del scope["reference"],scope["sequence"]
    scope["reviewed_card_revision"]=card_revision(scope["cards"][0])
    files=packet();m=manifest(files)
    data={"format":FORMAT,"role":"admin_general","scope_sha256":save_scope(p,scope),"period":PERIOD,
          "observed_on":AS_OF.isoformat(),"reviewed_on":AS_OF.isoformat(),
          "unfiled_review":{"status":"unfiled_observed","observed_on":AS_OF.isoformat(),"sha256":"e"*64},
          "profile_review_sha256":"c"*64,"files":{},"classifications":[]}
    # Distinct unfiled evidence and FX (in source manifest) references.
    data["unfiled_review"]["sha256"]="9"*64
    for k,v in files.items():
        target=s/(k+".zip");target.write_bytes(v);target.chmod(0o600)
        data["files"][k]={"name":target.name,"sha256":sha256(v).hexdigest(),
                           "review_sha256":dict(m.source_reviews)[k]}
    if complete:
        for e in m.entries:
            row=asdict(e)
            row["source_native_vat"]=f'{row["source_native_vat"]:.2f}'
            row["candidate_ars"]=f'{row["candidate_ars"]:.2f}'
            data["classifications"].append(row)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda b:decode_prefiling_scope(b,fixture=True))
    return p,s,data,scope


def run(p,s,data):
    return review_prefiling_packet(p,s,json.dumps(data).encode(),today=AS_OF)


def held(r):
    assert r["calculation"]=="HOLD" and not any(r[k] for k in ("presentacion_allowed","import_allowed","vep_allowed","draft_allowed","payment_allowed","external_actions","authority_verified","eligibility_verified"))
    assert OWNER not in str(r) and "DEMO-" not in str(r)


def test_preparation_with_no_automatic_classification(tmp_path,monkeypatch):
    p,s,m,_=setup(tmp_path,monkeypatch)
    before={f.name:sha256(f.read_bytes()).hexdigest() for directory in (p,s) for f in directory.iterdir()}
    out=run(p,s,m);held(out)
    assert out["disposition"]=="pending_explicit_classifications" and out["missing_classifications"]==4
    assert out["inventory"]["ventas_raw"]["records"]==1 and out["inventory"]["compras_raw"]["records"]==3
    assert out["inventory"]["compras_raw"]["foreign_currency"]==1 and out["inventory"]["compras_raw"]["credit_notes"]==1
    assert "classification_review" not in out and "candidate_totals_ars" not in out
    assert out["prior_applied_history"].startswith("HOLD")
    assert before=={f.name:sha256(f.read_bytes()).hexdigest() for directory in (p,s) for f in directory.iterdir()}


def test_completed_classification_still_never_fiscal_authority(tmp_path,monkeypatch):
    p,s,m,_=setup(tmp_path,monkeypatch,complete=True)
    out=run(p,s,m);held(out)
    assert out["missing_classifications"]==0 and out["disposition"]=="classification_complete_unverified"
    assert out["classification_review"]["candidate_totals_ars"]["purchase_candidate_cf"]=="66927.00"
    assert out["unfiled_status"]=="operator_evidence_reference_only_not_verified"


@pytest.mark.parametrize("mutation",["role","scope","period","future","stale","unfiled","missing_unfiled","unfiled_reuse",
    "missing_file","wrong_pin","file_mode","symlink","duplicate","scope_card","scope_agenda","scope_date","filed_reference",
    "closed_card","unknown_card","wrong_profile","fixture_default"])
def test_prefiling_scope_source_and_proof_fail_closed(tmp_path,monkeypatch,mutation):
    p,s,m,scope=setup(tmp_path,monkeypatch)
    if mutation=="role":m["role"]="admin"
    elif mutation=="scope":m["scope_sha256"]="8"*64
    elif mutation=="period":m["period"]="2026-11"
    elif mutation=="future":m["period"]="2027-01"
    elif mutation=="stale":m["observed_on"]="2027-01-03"
    elif mutation=="unfiled":m["unfiled_review"]["status"]="filed"
    elif mutation=="missing_unfiled":del m["unfiled_review"]
    elif mutation=="unfiled_reuse":m["unfiled_review"]["sha256"]=m["scope_sha256"]
    elif mutation=="missing_file":del m["files"]["ventas_raw"]
    elif mutation=="wrong_pin":m["files"]["ventas_raw"]["sha256"]="8"*64
    elif mutation=="file_mode":(s/"ventas_raw.zip").chmod(0o644)
    elif mutation=="symlink":
        f=s/"ventas_raw.zip";a=s/"other.zip";f.rename(a);f.symlink_to(a)
    elif mutation=="duplicate":
        scope["cards"].append(dict(scope["cards"][0],id="DEMO-DUPLICATE"));m["scope_sha256"]=save_scope(p,scope)
    elif mutation=="scope_card":
        scope["reviewed_card_revision"]="8"*64;m["scope_sha256"]=save_scope(p,scope)
    elif mutation=="scope_agenda":
        scope["reviewed_agenda_revision"]="8"*64;m["scope_sha256"]=save_scope(p,scope)
    elif mutation=="scope_date":
        scope["cards"][0]["fecha_limite"]="2027-01-23";scope["reviewed_card_revision"]=card_revision(scope["cards"][0]);m["scope_sha256"]=save_scope(p,scope)
    elif mutation=="filed_reference":
        scope["reference"]="9999999990";m["scope_sha256"]=save_scope(p,scope)
    elif mutation in ("closed_card","unknown_card"):
        scope["cards"][0]["estado"]="Finalizada" if mutation=="closed_card" else "ERROR"
        scope["reviewed_card_revision"]=card_revision(scope["cards"][0]);m["scope_sha256"]=save_scope(p,scope)
    elif mutation=="wrong_profile":
        scope["profiles"][0]["id"]="DEMO-WRONG";m["scope_sha256"]=save_scope(p,scope)
    elif mutation=="fixture_default":
        monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",decode_prefiling_scope)
    r=run(p,s,m);held(r);assert r["disposition"]=="source_or_scope_unverified" and "inventory" not in r


def test_partial_classifications_never_emit_partial_candidate(tmp_path,monkeypatch):
    p,s,m,_=setup(tmp_path,monkeypatch,complete=True);m["classifications"]=m["classifications"][:1]
    r=run(p,s,m);held(r);assert r["missing_classifications"]==3 and "classification_review" not in r


def test_cli_separate_prefiling_dispatch(monkeypatch,capsys):
    import sys
    from io import BytesIO,TextIOWrapper
    from scripts import fiscal_supervised_intake as cli
    calls=[]
    def fake(p,s,raw):
        calls.append((str(p),str(s),raw));return {"mode":"IVA_PREFILING_READINESS_ONLY","calculation":"HOLD"}
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.review_prefiling_packet",fake)
    monkeypatch.setattr(sys,"stdin",TextIOWrapper(BytesIO(b"{}")))
    base=["fiscal_supervised_intake","--private-dir","/case","--replay-source-dir","/source","--iva-prefiling-readiness"]
    monkeypatch.setattr(sys,"argv",base);cli.main()
    assert json.loads(capsys.readouterr().out)["mode"]=="IVA_PREFILING_READINESS_ONLY"
    assert len(calls)==1
    for extra in ("--iva-historical-replay","--iva-portal-handoff","--observation"):
        monkeypatch.setattr(sys,"argv",base+[extra])
        with pytest.raises(SystemExit):cli.main()
    assert len(calls)==1


@pytest.mark.parametrize("mutation",["unrelated_card","nested_reference","nested_sequence","filed_metadata","duplicate_metadata_key",
                                     "profile_extra","client_extra"])
def test_prefiling_rejects_contradictory_nested_or_multiple_scope(tmp_path,monkeypatch,mutation):
    from am_hub_tax_calendar import metadata,encode_metadata
    p,s,m,scope=setup(tmp_path,monkeypatch)
    row=scope["cards"][0]
    if mutation=="unrelated_card":
        scope["cards"].append(dict(row,id="DEMO-OTHER",cliente="DEMO-OTHER"))
    elif mutation=="nested_reference":
        row["reference"]="9999999990"
    elif mutation=="nested_sequence":
        row["sequence"]="original"
    elif mutation=="filed_metadata":
        row["id_externo"]=encode_metadata(dict(metadata(row),estado="Presentada",evidence_type="acuse"))
    elif mutation=="duplicate_metadata_key":
        row["id_externo"]=row["id_externo"].replace('"periodo":', '"periodo": "2026-11", "periodo":')
    elif mutation=="profile_extra":
        scope["profiles"][0]["reference"]="9999999990"
    elif mutation=="client_extra":
        scope["clients"][0]["sequence"]="original"
    scope["reviewed_card_revision"]=card_revision(row);m["scope_sha256"]=save_scope(p,scope)
    r=run(p,s,m);held(r);assert r["disposition"]=="source_or_scope_unverified" and "inventory" not in r


def test_prefiling_drive_scope_and_policy_explicit(tmp_path,monkeypatch):
    from am_hub_fiscal_drive_purchases import FORMAT as DRIVE_FORMAT,POLICY_FORMAT,POLICY_NAME
    p,s,m,scope=setup(tmp_path,monkeypatch)
    policy={"format":POLICY_FORMAT,"clients":[dict(client=scope["client"],profile=scope["profile"],cuit=scope["cuit"],
        decision="official_only",folder_id=None,review_sha256="a"*64)]}
    data=json.dumps(policy).encode()
    (p/POLICY_NAME).write_bytes(data);(p/POLICY_NAME).chmod(0o600)
    drive=dict(format=DRIVE_FORMAT,client=scope["client"],profile=scope["profile"],cuit=scope["cuit"],
               period=PERIOD,policy_sha256=sha256(data).hexdigest(),arca=None,drive=None)
    default=review_prefiling_packet(p,s,json.dumps(m).encode(),today=AS_OF);held(default)
    assert default["purchase_source_gate"]=="HOLD_policy_not_checked"
    out=review_prefiling_packet(p,s,json.dumps(m).encode(),today=AS_OF,drive_manifest_bytes=json.dumps(drive).encode())
    held(out);assert out["purchase_source_gate"]=="official_only_explicit"
    drive["client"]="different"
    out=review_prefiling_packet(p,s,json.dumps(m).encode(),today=AS_OF,drive_manifest_bytes=json.dumps(drive).encode())
    held(out);assert out["purchase_source_gate"]=="HOLD_purchase_source_exceptions"


@pytest.mark.parametrize("decision,gate,expected",[
    ("official_only","official_only_explicit","drive_not_required_explicit"),
    ("drive","HOLD_purchase_source_exceptions","missing_source_capture"),
    ("pending","HOLD_purchase_source_exceptions","confirm_client_source_policy"),
])
def test_exact_policy_without_monthly_manifest(tmp_path,monkeypatch,decision,gate,expected):
    from am_hub_fiscal_drive_purchases import POLICY_FORMAT,POLICY_NAME
    p,s,m,scope=setup(tmp_path,monkeypatch)
    registry=tmp_path/"registry";registry.mkdir(mode=0o700)
    policy=dict(format=POLICY_FORMAT,clients=[dict(client=scope["client"],profile=scope["profile"],
            cuit=scope["cuit"],decision=decision,folder_id="demo-folder" if decision=="drive" else None,
            review_sha256="a"*64 if decision!="pending" else None)])
    raw=json.dumps(policy).encode()
    (registry/POLICY_NAME).write_bytes(raw);(registry/POLICY_NAME).chmod(0o600)
    result=review_prefiling_packet(p,s,json.dumps(m).encode(),today=AS_OF,drive_policy_dir=registry)
    held(result)
    assert result["purchase_source_gate"]==gate
    assert result["purchase_source_review"]["disposition"]==expected
    assert result["purchase_source_review"]["policy_sha256"]==sha256(raw).hexdigest()
