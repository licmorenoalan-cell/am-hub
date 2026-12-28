"""Run one bounded public calendar review. No schedule or persistent changes."""
import argparse
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from am_hub_fiscal_calendar_discovery import review_public_sources
from am_hub_tax_calendar import load_calendar, shift_period


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--horizon-months", type=int, default=12, choices=range(1,19))
    arca=parser.add_mutually_exclusive_group()
    arca.add_argument("--arca-due-month",action="append",default=[],help="Explicit due month YYYY-MM (repeat at most twice)")
    arca.add_argument("--arca-current-next",action="store_true",help="Query current and next due month (two public queries)")
    args = parser.parse_args()
    as_of = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
    months=[as_of.strftime("%Y-%m"),shift_period(as_of.strftime("%Y-%m"),1)] if args.arca_current_next else args.arca_due_month
    result = review_public_sources(load_calendar(), as_of=as_of, horizon_months=args.horizon_months, arca_due_months=months)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("source_observation_complete") is True else 2


if __name__ == "__main__":
    raise SystemExit(main())
