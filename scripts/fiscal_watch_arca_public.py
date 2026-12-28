"""One exact month anonymous ARCA public agenda comparison; no writes."""
import argparse
from datetime import datetime
import json

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_calendar_arca_capture import fetch_arca_month,capture_arca,compare_arca_capture
from am_hub_tax_calendar import load_calendar


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--due-month",required=True,help="Calendar month of due dates YYYY-MM, not fiscal period")
    args=parser.parse_args()
    try:
        result=compare_arca_capture(load_calendar(),capture_arca(fetch_arca_month(args.due_month),
            due_month=args.due_month,as_of=datetime.now(TZ).date()))
    except Exception:
        result=dict(disposition="HOLD",reason="arca_public_query_unavailable_or_unverified",
                    writer_enabled=False,requires_independent_review=True)
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result["disposition"]=="public_comparison_only" else 2


if __name__=="__main__":
    raise SystemExit(main())
