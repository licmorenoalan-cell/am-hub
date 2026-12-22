"""Print a review-only fiscal calendar from a bounded, authorized local projection."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import stat

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_supervised_agenda import review_agenda


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projection",type=Path,required=True)
    parser.add_argument("--at",required=True,help="ISO timestamp with offset")
    args = parser.parse_args()
    try:
        path = args.projection
        if (not path.is_absolute() or path.resolve()!=path or path.parent.stat().st_mode&0o077
                or path.parent.stat().st_uid!=os.getuid()):
            raise ValueError
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW),"rb") as file:
            metadata=os.fstat(file.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid!=os.getuid()
                    or metadata.st_mode&0o077 or metadata.st_nlink!=1):
                raise ValueError
            raw=file.read(256001)
        if len(raw)>256000:
            raise ValueError
        data=review_agenda(read_unique_json(raw),at=datetime.fromisoformat(args.at))
    except (ValueError,OSError,TypeError,KeyError):
        parser.exit(2,"Agenda no verificable; revisar alcance privado y fecha de corte.\n")
    print(json.dumps(data,ensure_ascii=False))


if __name__ == "__main__":
    main()
