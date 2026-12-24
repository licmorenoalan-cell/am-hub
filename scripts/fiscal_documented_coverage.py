"""Compare a single documented identity against an offline inventory snapshot."""
import argparse
import json
import os
from pathlib import Path
import stat

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_onboarding import reconcile_documented_coverage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-input", type=Path, required=True)
    args = parser.parse_args()
    try:
        fd = os.open(args.private_input, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or info.st_mode & 0o077 or not 0 < info.st_size <= 2_000_000):
                raise ValueError()
            raw = stream.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError()
        result = reconcile_documented_coverage(**read_unique_json(raw))
    except (OSError, ValueError, TypeError, AttributeError):
        parser.exit(2, "Entrada privada inválida; revisar el legajo y la proyección offline.\n")
    # Names are useful to the in-process reviewer; do not print them to a log.
    print(json.dumps(dict(estado=result["estado"], alternativas=len(result["nombres_a_revisar"]),
                          autorizado=False)))


if __name__ == "__main__":
    main()
