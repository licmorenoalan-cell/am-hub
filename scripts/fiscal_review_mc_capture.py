"""Audit operator-observed ARCA Mis Comprobantes XLSX captures; never a filing."""
import argparse
import json
from pathlib import Path
import sys

from am_hub_fiscal_mc_capture_review import MAX_MANIFEST, review_capture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-dir", required=True, type=Path)
    args = parser.parse_args()
    result = review_capture(args.private_dir, sys.stdin.buffer.read(MAX_MANIFEST + 1))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["disposition"] == "observed_query_inventory_matched" else 2


if __name__ == "__main__":
    raise SystemExit(main())
