"""Stage or inspect one synthetic fiscal job in an existing private directory."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path

from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_route_delivery import prepare


def run(root, action, now):
    cfg = demo_config()
    mapped, _ = plan(cfg["client_id"], cfg["profile_id"], cfg["card_ids"],
                     cfg["clients"], cfg["profiles"], cfg["cards"], _fixture=True)
    row = next((item for item in mapped if item["key"].tax == "IVA"), None)
    if row is None:
        return "official_deadline_unverified"
    scheduled = datetime.combine(row["due"] - timedelta(days=1),
                                 datetime.min.time(), ART).replace(hour=9)
    _, (scope, proof, fields, docs) = prepare(row, scheduled, "Sin saldo")
    if action != "stage" and not (root / "dispatch.sqlite3").is_file():
        return "fixture_not_staged"
    queue = Queue(root)
    if action == "stage":
        queue.stage(scope, proof, fields, docs, scheduled)
        return "fixture_staged"
    status = queue.resume_fixture_plan(scope, proof, fields, now, verified_due=row["due"],
        approval_until=scheduled + timedelta(days=3), approved=queue._binding(scope, proof, fields),
        agenda_revision=1)
    if action != "wake" or status != "ready_for_offline_review":
        return status
    return queue.record_fixture_wake(scope, proof, fields, agenda_revision=1)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("stage", "resume", "wake"))
    cli.add_argument("--dir", type=Path, required=True, help="Existing absolute private directory (0700)")
    cli.add_argument("--at", required=True, help="Synthetic ISO-8601 clock with timezone")
    args = cli.parse_args()
    try:
        now = datetime.fromisoformat(args.at)
        if now.utcoffset() is None:
            raise ValueError("The fixture clock requires a time zone.")
        status = run(args.dir, args.action, now)
    except (ValueError, OSError):
        cli.exit(2, "No se pudo validar el directorio, reloj o expediente ficticio.\n")
    print(json.dumps({"mode": "SOLO_FIXTURES", "status": status, "external_actions": 0}))


if __name__ == "__main__":
    main()
