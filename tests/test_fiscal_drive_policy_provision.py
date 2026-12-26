from datetime import datetime,timezone
import json
import stat

import pytest
from am_hub_fiscal_drive_policy_provision import (
    ROSTER_FORMAT,APPROVAL_FORMAT,build_initial_policy,provision_registry,
)
from am_hub_fiscal_drive_purchases import policy_for_client,POLICY_NAME,pin
from test_fiscal_drive_purchases import OWNER,OTHER,encode,write_private

NOW=datetime(2026,12,26,7,tzinfo=timezone.utc)
EVIDENCE=b"synthetic operator review, not a user record"


def fixture():
    roster=dict(format=ROSTER_FORMAT,as_of="2026-12-26T05:00:00Z",captured_at="2026-12-26T06:00:00Z",
                coverage="reviewed_active_fiscal_roster_at_cutoff",
                clients=[dict(cliente="Demo Uno",estado="Activo"),dict(cliente="Demo Dos",estado="Activa")],
                profiles=[dict(cliente="Demo Uno",id="demo-1",cuit=OWNER),
                          dict(cliente="Demo Dos",id="demo-2",cuit=OTHER)])
    approval=dict(format=APPROVAL_FORMAT,roster_sha256=pin(encode(roster)),approved_at="2026-12-26T05:10:00Z",
                  decision="one_drive_existing_official_only",
                  target=dict(client="Demo Uno",profile="demo-1",cuit=OWNER,folder_id="demo-folder"),
                  approval_evidence_sha256=pin(EVIDENCE))
    return roster,approval


def test_fixed_existing_only_and_new_pending():
    roster,approval=fixture()
    raw,proof=build_initial_policy(encode(roster),encode(approval),EVIDENCE,now=NOW)
    assert proof["existing_clients"]==2 and proof["drive_required"]==1 and proof["official_only"]==1
    assert not proof["authority_verified"] and not proof["external_writes"]
    assert OWNER not in str(proof) and OTHER not in str(proof)
    assert policy_for_client(raw,client="Demo Uno",profile="demo-1",owner=OWNER)["decision"]=="drive"
    assert policy_for_client(raw,client="Demo Dos",profile="demo-2",owner=OTHER)["decision"]=="official_only"
    assert policy_for_client(raw,client="Nuevo Demo",profile="new",owner="10000000014")["decision"]=="pending"


@pytest.mark.parametrize("mutation",["roster_hash","approval_hash","late_roster","unreviewed","inactive","duplicate",
                                     "alias","missing","foreign","target","extra_fields","future_capture","wrong_day"])
def test_rejects_unverified_scope_or_broader_roster(mutation):
    roster,approval=fixture()
    if mutation=="roster_hash":approval["roster_sha256"]="c"*64
    elif mutation=="approval_hash":approval["approval_evidence_sha256"]="b"*64
    elif mutation=="late_roster":roster["as_of"]="2026-12-26T05:20:00Z"
    elif mutation=="unreviewed":roster["coverage"]="unknown"
    elif mutation=="inactive":roster["clients"][1]["estado"]="baja"
    elif mutation=="duplicate":roster["profiles"][1]["cuit"]=OWNER
    elif mutation=="alias":roster["clients"][1]["cliente"]="demo uno"
    elif mutation=="missing":roster["profiles"].pop()
    elif mutation=="foreign":roster["profiles"][0]["cliente"]="otro"
    elif mutation=="target":approval["target"]["profile"]="demo-2"
    elif mutation=="extra_fields":roster["profiles"][0]["secret"]="not expected"
    elif mutation=="future_capture":roster["captured_at"]="2026-12-26T08:00:00Z"
    elif mutation=="wrong_day":roster["as_of"]="2026-12-25T05:00:00Z"
    if mutation!="roster_hash":approval["roster_sha256"]=pin(encode(roster))
    with pytest.raises(Exception):build_initial_policy(encode(roster),encode(approval),EVIDENCE,now=NOW)


def test_private_registry_refuses_overwrite(tmp_path):
    source=tmp_path/"source";source.mkdir(mode=0o700)
    parent=tmp_path/"private_parent";parent.mkdir(mode=0o700)
    registry=parent/"registry"
    roster,approval=fixture()
    write_private(source,"roster.json",encode(roster));write_private(source,"approval.json",encode(approval))
    write_private(source,"approved.bin",EVIDENCE)
    proof=provision_registry(source,registry,roster_name="roster.json",approval_name="approval.json",
                             evidence_name="approved.bin",now=NOW)
    original=(registry/POLICY_NAME).read_bytes()
    assert proof["policy_sha256"]==pin(original) and stat.S_IMODE(registry.stat().st_mode)==0o700
    assert all(stat.S_IMODE(f.stat().st_mode)==0o600 for f in registry.iterdir())
    with pytest.raises(Exception):provision_registry(source,registry,roster_name="roster.json",
                        approval_name="approval.json",evidence_name="approved.bin",now=NOW)
    assert (registry/POLICY_NAME).read_bytes()==original


def test_cli_initial_policy_private_files(tmp_path):
    import subprocess,sys
    from datetime import datetime,timezone
    source=tmp_path/"source";source.mkdir(mode=0o700)
    parent=tmp_path/"private_parent";parent.mkdir(mode=0o700)
    registry=parent/"registry"
    roster,approval=fixture()
    now=datetime.now(timezone.utc).isoformat()
    roster.update(as_of=now,captured_at=now)
    approval.update(approved_at=now,roster_sha256=pin(encode(roster)))
    write_private(source,"roster.json",encode(roster));write_private(source,"approval.json",encode(approval))
    write_private(source,"approved.bin",EVIDENCE)
    process=subprocess.run([sys.executable,"-B","-m","scripts.fiscal_drive_policy_provision",
                    "--private-dir",str(source),"--registry-dir",str(registry),
                    "--roster","roster.json","--approval","approval.json","--evidence","approved.bin"],
                    capture_output=True,check=True)
    assert json.loads(process.stdout)["existing_clients"]==2
    assert (registry/POLICY_NAME).is_file()
