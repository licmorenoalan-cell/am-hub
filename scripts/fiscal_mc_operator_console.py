"""Private line-oriented supervised CUA observations; never drives a browser."""
import argparse
from dataclasses import asdict
import json
import sys

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_mc_capture_review import HOLD, MAX_MANIFEST
from am_hub_fiscal_mc_operator_flow import SupervisedMC


def _line(stream):
    raw=stream.readline(MAX_MANIFEST+1)
    if not raw or len(raw)>MAX_MANIFEST:
        raise ValueError("missing_or_invalid_operator_input")
    value=read_unique_json(raw)
    if type(value) is not dict:
        raise ValueError("missing_or_invalid_operator_input")
    return value


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-case-dir",required=True)
    parser.add_argument("--source-dir",required=True)
    args=parser.parse_args(argv)
    emit=lambda value: print(json.dumps(value,ensure_ascii=False,sort_keys=True),flush=True)
    try:
        init=_line(sys.stdin.buffer)
        if set(init)!={"scope_pin","approved_windows","operator_role","surface"}:
            raise ValueError("invalid_operator_scope")
        flow=SupervisedMC(args.private_case_dir,args.source_dir,**init)
        emit({"next":None,"status":flow.status()})
        while flow.phase!="stopped":
            record=_line(sys.stdin.buffer)
            if set(record)=={"finish","retain"}:
                if record["finish"] is not True or type(record["retain"]) is not bool or flow.phase!="complete":
                    raise ValueError("operator_capture_incomplete")
                emit({"next":None,"status":flow.finish(retain=record["retain"])})
                return 2
            if set(record)!={"observation"} or flow.phase=="complete":
                raise ValueError("unexpected_operator_input")
            action=flow.observe(record["observation"])
            emit({"next":asdict(action) if action else None,"status":flow.status()})
        return 2
    except Exception:
        # Never log the raw line, paths, CUIT or underlying exception.
        emit({"next":None,"status":dict(disposition="HOLD",stage="invalid_or_incomplete_operator_input",**HOLD)})
        return 2


if __name__=="__main__":
    raise SystemExit(main())
