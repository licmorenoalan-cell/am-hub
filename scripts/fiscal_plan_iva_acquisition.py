"""Print an aggregate prospective one-card IVA acquisition plan, no I/O to portals."""
import argparse
import json
from pathlib import Path
import sys

from am_hub_fiscal_iva_acquisition_plan import MAX_REQUEST,review_acquisition_plan


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--private-case-dir",required=True,type=Path)
    p.add_argument("--drive-policy-dir",required=True,type=Path)
    a=p.parse_args()
    result=review_acquisition_plan(a.private_case_dir,a.drive_policy_dir,sys.stdin.buffer.read(MAX_REQUEST+1))
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result["disposition"]=="operator_plan_only" else 2


if __name__=="__main__":
    sys.exit(main())
