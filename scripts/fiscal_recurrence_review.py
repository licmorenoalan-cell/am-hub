"""Private offline recurring IVA proposals from pinned JSON on stdin."""
import argparse
import json
from pathlib import Path
import sys

from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_recurrence import MAX_PACKET, propose_recurrence, fill_prefiling_classifications


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-dir", type=Path, required=True,
                        help="Private folder of sources and recurrence evidence")
    parser.add_argument("--prefiling-case-dir", type=Path,
                        help="Existing private one-card prefiling scope")
    parser.add_argument("--prefiling-manifest",
                        help="Existing private manifest filename in the case directory")
    parser.add_argument("--with-drive-purchases",action="store_true",
                        help="Apply the same optional Drive purchase gate to both structural checks")
    parser.add_argument("--drive-capture-dir",type=Path,
                        help="Private separate Drive acquisition directory (requires --with-drive-purchases)")
    parser.add_argument("--drive-policy-dir",type=Path,
                        help="Private client purchase policy folder (requires --with-drive-purchases)")
    args = parser.parse_args()
    packet=sys.stdin.buffer.read(MAX_PACKET+1)
    if bool(args.prefiling_case_dir) != bool(args.prefiling_manifest):
        parser.error("both prefiling arguments are required")
    if (args.with_drive_purchases and not args.prefiling_case_dir) or ((args.drive_policy_dir is not None or args.drive_capture_dir is not None) and not args.with_drive_purchases):
        parser.error("Drive purchase review requires a prefiling case and --with-drive-purchases")
    if args.prefiling_case_dir is not None:
        drive_args={}
        try:
            manifest=read_private(args.prefiling_case_dir,args.prefiling_manifest,limit=MAX_PACKET)
            if args.with_drive_purchases:
                from am_hub_fiscal_drive_purchases import MAX_MANIFEST as MAX_DRIVE_MANIFEST
                from am_hub_fiscal_drive_purchases_ui import MANIFEST_NAME
                capture_dir=args.drive_capture_dir or args.prefiling_case_dir
                try:
                    drive_args["drive_manifest_bytes"]=read_private(capture_dir,MANIFEST_NAME,limit=MAX_DRIVE_MANIFEST)
                except FileNotFoundError:
                    # The stable policy alone is sufficient for explicit
                    # official-only clients. Explicit capture paths must exist.
                    if args.drive_capture_dir is not None or args.drive_policy_dir is None:raise
                if args.drive_capture_dir is not None:drive_args["drive_source_dir"]=capture_dir
                if args.drive_policy_dir is not None:drive_args["drive_policy_dir"]=args.drive_policy_dir
        except Exception:
            parser.exit(2,"Manifiesto privado no verificable.\n")
        result=fill_prefiling_classifications(args.prefiling_case_dir,args.private_dir,packet,manifest,**drive_args)
    else:
        result=propose_recurrence(args.private_dir,packet)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
