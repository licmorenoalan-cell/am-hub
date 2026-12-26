"""Fetch one official annual COMARB PDF and report public date differences only."""
import argparse
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from am_hub_fiscal_calendar_comarb_capture import fetch_annual_comarb,capture_annual_comarb,compare_public_capture
from am_hub_tax_calendar import load_calendar


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-url",required=True)
    a=p.parse_args()
    try:
        data=fetch_annual_comarb(a.source_url)
        as_of=datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
        result=compare_public_capture(load_calendar(),capture_annual_comarb(data,source_url=a.source_url,as_of=as_of))
    except Exception:
        result=dict(disposition="HOLD",reason="public_fetch_unverified",external_actions=0,writer_enabled=False)
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result["disposition"]=="public_comparison_only" else 2


if __name__=="__main__":raise SystemExit(main())
