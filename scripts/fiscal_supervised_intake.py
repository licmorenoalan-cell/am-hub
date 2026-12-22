"""Review authorized local AM Hub projection and existing PDFs; no network or writes."""
import argparse
import json
from pathlib import Path

from am_hub_fiscal_supervised_intake import inspect, select_case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-dir", type=Path, required=True)
    parser.add_argument("--detail")
    parser.add_argument("--receipt")
    parser.add_argument("--observation", action="store_true", help="Read private observacion.json, no PDFs")
    parser.add_argument("--external-receipt", help="Name of an existing local PNG; use recibo-externo.json")
    parser.add_argument("--dossier-as-of", help="Project the same case at YYYY-MM-DD, including overdue cases")
    parser.add_argument("--confirmed-notice",action="store_true",
                        help="Add a private, operator-verified sent notice from aviso.json (dossier mode only)")
    args = parser.parse_args()
    try:
        directory = args.private_dir
        if (not directory.is_absolute() or directory.resolve() != directory
                or not directory.is_dir() or directory.stat().st_mode & 0o077):
            raise ValueError
        manifest = directory / "alcance.json"
        if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_mode & 0o077:
            raise ValueError
        with manifest.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError
        projection = json.loads(raw)
        fields = {"client","profile","cuit","card","period","route","reference","sequence",
                  "clients","profiles","cards","reviewed_agenda_revision"}
        if (set(projection) != fields or not isinstance(projection["route"], list)
                or not isinstance(projection["reviewed_agenda_revision"],str)
                or len(projection["reviewed_agenda_revision"]) != 64):
            raise ValueError
        projection["route"] = tuple(projection["route"])
        case = select_case(**projection)
        reviews = {}
        if args.external_receipt:
            from am_hub_fiscal_external_receipt import review_external_receipt

            name = args.external_receipt
            if ((args.observation and not args.dossier_as_of) or args.detail or args.receipt or name != Path(name).name
                    or not name.lower().endswith(".png")):
                raise ValueError
            meta = directory / "recibo-externo.json"
            image = directory / name
            if any(p.is_symlink() or not p.is_file() or p.stat().st_mode & 0o077 for p in (meta,image)):
                raise ValueError
            with meta.open("rb") as stream:
                raw = stream.read(8193)
            if len(raw)>8192:
                raise ValueError
            reviewed = json.loads(raw)
            if set(reviewed)!={"expected_amount","receipt"}:
                raise ValueError
            with image.open("rb") as stream:
                raw = stream.read(10_000_001)
            reviews["external_payment"] = review_external_receipt(case,file_bytes=raw,**reviewed)
        if args.observation:
            from am_hub_fiscal_supervised_observation import reconcile_observation
            path = directory / "observacion.json"
            if (((args.detail or args.receipt) and not args.dossier_as_of) or not path.is_file() or path.is_symlink()
                    or path.stat().st_mode & 0o077):
                raise ValueError
            with path.open("rb") as stream:
                content = stream.read(8193)
            if len(content) > 8192:
                raise ValueError
            reviews["portal"] = reconcile_observation(case,json.loads(content))
        if args.detail or args.receipt or not reviews:
            reviews["receipt"] = inspect(case,directory,detail=args.detail,receipt=args.receipt)
        if args.confirmed_notice:
            from am_hub_fiscal_case_view import checked_notice

            path = directory / "aviso.json"
            if (not args.dossier_as_of or path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077):
                raise ValueError
            with path.open("rb") as stream:
                raw = stream.read(4097)
            if len(raw) > 4096:
                raise ValueError
            reviews["notice"] = checked_notice(case,json.loads(raw))
        if args.dossier_as_of:
            from datetime import date
            from am_hub_fiscal_case_view import Evidence, dossier

            result = dossier(case,[Evidence(case,kind,record) for kind,record in reviews.items()],
                             as_of=date.fromisoformat(args.dossier_as_of))
        else:
            result = next(iter(reviews.values()))
    except Exception:
        # Parsing failures may contain document data. Do not emit them.
        parser.exit(2,"Expediente no verificable; revisar localmente el alcance y los documentos.\n")
    print(json.dumps(dict(result,agenda_revision=case.agenda_revision),ensure_ascii=False))


if __name__ == "__main__":
    main()
