"""End-to-end source policy and recurrence integration, synthetic evidence only."""
import json

import pytest

from am_hub_fiscal_drive_purchases import FORMAT, POLICY_FORMAT, POLICY_NAME
from am_hub_fiscal_iva_recurrence import fill_prefiling_classifications
from am_hub_fiscal_iva_prefiling_readiness import decode_prefiling_scope
from test_fiscal_iva_recurrence import setup, prefiling_packet, save, TODAY, CURRENT, CLIENT, FICHA, OWNER


@pytest.mark.parametrize("decision,missing,wrong_scope,expected", [
    ("official_only", False, False, "official_only_explicit"),
    ("pending", False, False, "HOLD_purchase_source_exceptions"),
    ("drive", True, False, "HOLD_purchase_source_exceptions"),
    ("drive", False, True, "HOLD_purchase_source_exceptions"),
    ("drive", False, False, "documentary_compared_only"),
])
def test_real_source_gate_and_recurrence_together(tmp_path, monkeypatch, decision, missing, wrong_scope, expected):
    sources=tmp_path/"sources"; recurrence,_=setup(sources)
    case=tmp_path/"case"; manifest=prefiling_packet(case,recurrence)
    monkeypatch.setattr("am_hub_fiscal_iva_prefiling_readiness.decode_prefiling_scope",
                        lambda raw:decode_prefiling_scope(raw,fixture=True))
    policy=tmp_path/"policy";policy.mkdir(mode=0o700)
    registry=dict(format=POLICY_FORMAT,clients=[dict(client=CLIENT,profile=FICHA,cuit=OWNER,
                  decision=decision,folder_id="fixture_root" if decision=="drive" else None,
                  review_sha256=None if decision=="pending" else "a"*64)])
    policy_spec=save(policy,POLICY_NAME,registry)
    drive=dict(format=FORMAT,client=CLIENT,profile=FICHA,cuit=OWNER,period=CURRENT,
               policy_sha256=policy_spec["sha256"],arca=None,drive=None)
    if decision=="drive" and not missing:
        drive["arca"]=dict(file=recurrence["sources"]["compras_raw"],observed_on=TODAY.isoformat(),
                           coverage="complete",review_sha256="b"*64,provenance="official_zip")
        drive["drive"]=dict(folder_id="month",parent_id="fixture_root",period=CURRENT,
                            observed_on=TODAY.isoformat(),coverage="complete",enumeration_sha256="c"*64,
                            expected_count=0,folders=[],files=[])
    if wrong_scope:
        drive["profile"]="other"
    result=fill_prefiling_classifications(case,sources,json.dumps(recurrence).encode(),
                   json.dumps(manifest).encode(),today=TODAY,
                   drive_manifest_bytes=json.dumps(drive).encode(),drive_policy_dir=policy)
    assert result["calculation"]=="HOLD"
    assert not any(result[k] for k in ("presentacion_allowed","import_allowed","vep_allowed","draft_allowed","payment_allowed","external_actions"))
    assert result["purchase_source_gate"]==expected,result
    assert len(result["classifications"])==3
    assert result["disposition"]==("prefiling_classification_patch_purchase_source_hold" if expected.startswith("HOLD") else "prefiling_classification_patch_only")
    if decision=="drive" and not missing and not wrong_scope:
        source_review=result["structural_prefiling_review"]["purchase_source_review"]
        assert source_review["counts"]["arca_only_official"]==2
        assert not source_review["exceptions"]
        assert source_review["authority_verified"] is False and source_review["coverage_verified"] is False
