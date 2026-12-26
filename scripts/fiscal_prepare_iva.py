"""Run scoped IVA document facts, recurrence and prefiling source gate once."""
import argparse
import json
from pathlib import Path
import sys

from am_hub_fiscal_drive_purchases import MAX_MANIFEST
from am_hub_fiscal_drive_purchases_ui import MANIFEST_NAME
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_prepare import prepare_iva,MAX_PACKET


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--private-dir",type=Path,required=True)
    p.add_argument("--prefiling-case-dir",type=Path,required=True)
    p.add_argument("--prefiling-manifest",required=True)
    p.add_argument("--drive-policy-dir",type=Path,required=True)
    p.add_argument("--drive-capture-dir",type=Path,help="Separate private capture; omit for official-only policy")
    p.add_argument("--drive-manifest",action="store_true",help="Use fixed Drive manifest in the case directory")
    p.add_argument("--emit-private-lineage",action="store_true",help="Explicitly emit sensitive lineage to private stdout")
    a=p.parse_args()
    try:
        pre=read_private(a.prefiling_case_dir,a.prefiling_manifest,limit=MAX_PACKET)
        drive=None
        if a.drive_capture_dir is not None or a.drive_manifest:
            drive=read_private(a.drive_capture_dir or a.prefiling_case_dir,MANIFEST_NAME,limit=MAX_MANIFEST)
    except Exception:
        p.exit(2,"Manifiesto privado no verificable.\n")
    result=prepare_iva(a.prefiling_case_dir,a.private_dir,sys.stdin.buffer.read(MAX_PACKET+1),pre,
            drive_policy_dir=a.drive_policy_dir,drive_manifest_bytes=drive,drive_source_dir=a.drive_capture_dir,
            include_private_lineage=a.emit_private_lineage)
    print(json.dumps(result,ensure_ascii=False))
    if result["disposition"]=="held_preparation":return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
