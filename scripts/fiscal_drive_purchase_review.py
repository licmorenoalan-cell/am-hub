"""Read one private ARCA/Drive documentary packet; no network or writes."""
import argparse
import json
import sys
from pathlib import Path

from am_hub_fiscal_drive_purchases import MAX_MANIFEST, review_packet


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-dir",type=Path,required=True)
    parser.add_argument("--source-dir",type=Path,required=True)
    parser.add_argument("--policy-dir",type=Path,help="Directorio privado estable del registro por cliente")
    parser.add_argument("--build-capture",action="store_true",help="Generar manifiesto privado con hashes de una captura ya autorizada")
    args=parser.parse_args()
    raw=sys.stdin.buffer.read(MAX_MANIFEST+1)
    if args.build_capture:
        from am_hub_fiscal_drive_capture import build_manifest
        try:result=build_manifest(raw,policy_dir=args.policy_dir or args.private_dir,source_dir=args.source_dir)
        except Exception:parser.exit(2,"Captura privada no verificable. No se generó manifiesto.\n")
        sys.stdout.buffer.write(result+b"\n")
        return
    result=review_packet(args.private_dir,args.source_dir,raw,policy_dir=args.policy_dir)
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))


if __name__=="__main__":
    main()
