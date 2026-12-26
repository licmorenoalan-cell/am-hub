"""Review operator-acquired IVA originals and produce private prefiling audit."""
import argparse
import json
from pathlib import Path
import sys

from am_hub_fiscal_iva_acquired_intake import MAX_CAPTURE,review_acquired_intake
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_drive_purchases import MAX_MANIFEST
from am_hub_fiscal_drive_purchases_ui import MANIFEST_NAME


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--private-case-dir",required=True,type=Path)
    p.add_argument("--source-dir",required=True,type=Path)
    p.add_argument("--drive-policy-dir",required=True,type=Path)
    p.add_argument("--history-dir",type=Path)
    p.add_argument("--drive-capture-dir",type=Path)
    p.add_argument("--drive-manifest",action="store_true")
    p.add_argument("--emit-private-audit",action="store_true",help="Redirect exclusively to a new owner-only file")
    a=p.parse_args()
    try:
        drive=None
        if a.drive_capture_dir is not None or a.drive_manifest:
            drive=read_private(a.drive_capture_dir or a.private_case_dir,MANIFEST_NAME,limit=MAX_MANIFEST)
    except Exception:
        p.exit(2,"Captura Drive privada no verificable.\n")
    result=review_acquired_intake(a.private_case_dir,a.source_dir,a.drive_policy_dir,sys.stdin.buffer.read(MAX_CAPTURE+1),
                      history_dir=a.history_dir,drive_source_dir=a.drive_capture_dir,drive_manifest_bytes=drive,
                      include_private_audit=a.emit_private_audit)
    print(json.dumps(result,ensure_ascii=False,default=str))
    return 0 if result["disposition"]=="acquired_documentary_review_only" else 2


if __name__=="__main__":
    sys.exit(main())
