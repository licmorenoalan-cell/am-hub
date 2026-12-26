"""One-time local policy registry; only an already approved roster snapshot."""
import argparse
import json
from pathlib import Path

from am_hub_fiscal_drive_policy_provision import provision_registry


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-dir",type=Path,required=True)
    parser.add_argument("--registry-dir",type=Path,required=True,help="New private directory; no overwrite")
    parser.add_argument("--roster",required=True,help="Private roster projection basename")
    parser.add_argument("--approval",required=True,help="Private approval manifest basename")
    parser.add_argument("--evidence",required=True,help="Private approval evidence basename")
    args=parser.parse_args()
    try:result=provision_registry(args.private_dir,args.registry_dir,roster_name=args.roster,
                                  approval_name=args.approval,evidence_name=args.evidence)
    except Exception:
        parser.exit(2,"Registro no generado: revisar alcance, fecha, aprobación y ruta privada. No se modificó un registro existente.\n")
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))


if __name__=="__main__":main()
