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
        if args.external_receipt:
            from am_hub_fiscal_external_receipt import review_external_receipt

            name = args.external_receipt
            if (args.observation or args.detail or args.receipt or name != Path(name).name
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
            result = review_external_receipt(case,file_bytes=raw,**reviewed)
        elif args.observation:
            from am_hub_fiscal_supervised_observation import reconcile_observation
            path = directory / "observacion.json"
            if (args.detail or args.receipt or not path.is_file() or path.is_symlink()
                    or path.stat().st_mode & 0o077):
                raise ValueError
            with path.open("rb") as stream:
                content = stream.read(8193)
            if len(content) > 8192:
                raise ValueError
            result = reconcile_observation(case,json.loads(content))
        else:
            result = inspect(case,directory,detail=args.detail,receipt=args.receipt)
    except Exception:
        # Parsing failures may contain document data. Do not emit them.
        parser.exit(2,"Expediente no verificable; revisar localmente el alcance y los documentos.\n")
    print(json.dumps(dict(result,agenda_revision=case.agenda_revision),ensure_ascii=False))


if __name__ == "__main__":
    main()
