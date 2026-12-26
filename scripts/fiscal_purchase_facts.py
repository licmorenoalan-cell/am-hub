"""Private native PDF -> purchase concept/operation facts, never credit determination."""
import argparse
import json
from pathlib import Path
import sys
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_iva_purchase_facts import build_purchase_facts,build_combined_facts,MAX_PACKET


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--private-dir",type=Path,required=True)
    p.add_argument("--emit-private-facts",action="store_true")
    p.add_argument("--combine-sales-packet",help="Private sale packet filename in same source folder")
    args=p.parse_args()
    packet=sys.stdin.buffer.read(MAX_PACKET+1)
    if args.combine_sales_packet:
        if not args.emit_private_facts:p.error("combined facts require explicit private output")
        try:sale=read_private(args.private_dir,args.combine_sales_packet,limit=MAX_PACKET)
        except Exception:p.exit(2,"Paquete de ventas privado no verificable.\n")
        out=build_combined_facts(args.private_dir,sale,packet)
    else:
        out=build_purchase_facts(args.private_dir,packet,include_private_facts=args.emit_private_facts)
    print(json.dumps(out,ensure_ascii=False))


if __name__=="__main__":
    main()
