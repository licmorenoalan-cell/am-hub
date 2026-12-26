"""Capture original bytes from one authorized Drive month (read-only)."""
import argparse
import json
from pathlib import Path
import sys

from am_hub_fiscal_drive_acquisition import acquire,DriveV3ReadHTTP,grant_from_fd
from am_hub_fiscal_drive_purchases import MAX_MANIFEST


def main(argv=None, *, fixture_transport_factory=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy-dir",type=Path,required=True)
    parser.add_argument("--source-dir",type=Path,help="Optional existing private ARCA capture")
    parser.add_argument("--output-dir",type=Path,required=True,help="New local private legajo; never overwrite")
    parser.add_argument("--grant-fd",type=int,help="Already-authorized read-only grant via inherited pipe, not a secret file")
    args=parser.parse_args(argv)
    if fixture_transport_factory is not None and args.grant_fd is not None:
        parser.error("No mezclar transporte de prueba con credencial.")
    factory=fixture_transport_factory
    if args.grant_fd is not None:
        factory=lambda scope:DriveV3ReadHTTP(grant_from_fd(args.grant_fd,scope))
    result=acquire(sys.stdin.buffer.read(MAX_MANIFEST+1),policy_dir=args.policy_dir,
                   output_dir=args.output_dir,source_dir=args.source_dir,transport_factory=factory)
    print(json.dumps(result,sort_keys=True,ensure_ascii=False))
    return 0 if result["disposition"] in ("captured_originals","capture_partial","drive_not_required_explicit") else 2


if __name__=="__main__":sys.exit(main())
