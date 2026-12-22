"""Exercise export → local review → authenticated read → durable result."""
import argparse
import json
from pathlib import Path
from secrets import token_bytes
from time import time

from am_hub_fiscal_ccma_ticket import demo_record, issue, review_request, run


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed-fixture", type=Path, required=True)
    parser.add_argument("--private-spool", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        with args.reviewed_fixture.open("rb") as source:
            raw = source.read(2049)
        if len(raw) > 2048:
            raise ValueError
        request = json.loads(raw)
        if request != review_request():
            raise ValueError
        key, now = token_bytes(32), int(time())
        ticket = issue(request, key=key, now=now)
        print(json.dumps(run(ticket, args.private_spool, key=key, now=now, record=demo_record())))
    except (ValueError, OSError):
        parser.exit(2, "Solicitud de prueba o directorio privado no verificados.\n")


if __name__ == "__main__":
    main()
