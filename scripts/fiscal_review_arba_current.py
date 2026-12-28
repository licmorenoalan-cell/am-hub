"""Read one independently acquired, exact private ARBA current-source ZIP."""
import argparse
import json
from pathlib import Path
import sys
from am_hub_fiscal_arba_deduction_replay import CURRENT_MAX_MANIFEST,review_current_source_packet


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--private-dir",required=True,type=Path)
    args=p.parse_args()
    report=review_current_source_packet(args.private_dir,sys.stdin.buffer.read(CURRENT_MAX_MANIFEST+1))
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report["disposition"]=="current_source_inventory_review_only" else 2

if __name__=="__main__":
    raise SystemExit(main())
