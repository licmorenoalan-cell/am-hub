"""Private native PDF -> ordinary sole-activity IVA sale proposals."""
import argparse
import json
from pathlib import Path
import sys
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_sale_facts import build_sale_facts,fill_sale_prefiling,MAX_PACKET


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-dir",type=Path,required=True)
    parser.add_argument("--emit-private-facts",action="store_true",
                        help="Also return the normalized private facts/derived rules for recurrence")
    parser.add_argument("--prefiling-case-dir",type=Path)
    parser.add_argument("--prefiling-manifest",help="Private manifest filename in case directory")
    parser.add_argument("--with-drive-purchases",action="store_true")
    parser.add_argument("--drive-policy-dir",type=Path)
    parser.add_argument("--drive-capture-dir",type=Path,help="Private separate Drive capture directory (requires --with-drive-purchases)")
    args=parser.parse_args()
    packet=sys.stdin.buffer.read(MAX_PACKET+1)
    if bool(args.prefiling_case_dir)!=bool(args.prefiling_manifest):
        parser.error("both prefiling arguments are required")
    if args.emit_private_facts and args.prefiling_case_dir:
        parser.error("private facts emission and prefiling patch are separate outputs")
    if (args.with_drive_purchases and not args.prefiling_case_dir) or ((args.drive_policy_dir is not None or args.drive_capture_dir is not None) and not args.with_drive_purchases):
        parser.error("Drive purchase review requires a prefiling case")
    if args.prefiling_case_dir is None:
        out=build_sale_facts(args.private_dir,packet,include_private_facts=args.emit_private_facts)
    else:
        drive_args={}
        try:
            prefiling=read_private(args.prefiling_case_dir,args.prefiling_manifest,limit=MAX_PACKET)
            if args.with_drive_purchases:
                from am_hub_fiscal_drive_purchases import MAX_MANIFEST as MAX_DRIVE_MANIFEST
                from am_hub_fiscal_drive_purchases_ui import MANIFEST_NAME
                capture_dir=args.drive_capture_dir or args.prefiling_case_dir
                try:
                    drive_args["drive_manifest_bytes"]=read_private(capture_dir,MANIFEST_NAME,limit=MAX_DRIVE_MANIFEST)
                except FileNotFoundError:
                    if args.drive_capture_dir is not None or args.drive_policy_dir is None:raise
                if args.drive_capture_dir is not None:drive_args["drive_source_dir"]=capture_dir
                if args.drive_policy_dir is not None:drive_args["drive_policy_dir"]=args.drive_policy_dir
        except Exception:
            parser.exit(2,"Manifiesto privado no verificable.\n")
        out=fill_sale_prefiling(args.prefiling_case_dir,args.private_dir,packet,prefiling,**drive_args)
    print(json.dumps(out,ensure_ascii=False))


if __name__=="__main__":
    main()
