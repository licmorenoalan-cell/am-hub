"""CLI-only synthetic rehearsal of period creation and QR recovery after restart."""
import argparse
import json
from pathlib import Path

from am_hub_fiscal_period_materialization import preview_monthly_fixtures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-dir", type=Path, required=True)
    parser.add_argument("--fixture-qr-recovered", action="store_true")
    args = parser.parse_args()
    report = preview_monthly_fixtures(args.fixture_dir, recovered_fixture=args.fixture_qr_recovered)
    print(json.dumps(report, default=str, ensure_ascii=False))


if __name__ == "__main__":
    main()
