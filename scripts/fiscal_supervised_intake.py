"""Review authorized local AM Hub projection and existing PDFs; no network or writes."""
import argparse
import json
from pathlib import Path

from am_hub_fiscal_supervised_intake import inspect, private_case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-dir", type=Path, required=True)
    parser.add_argument("--detail")
    parser.add_argument("--receipt")
    parser.add_argument("--ccma-preselection",action="store_true",
                        help="Review one monthly Monotributo reference-free preselection from private manifest on stdin; HOLD only")
    parser.add_argument("--iibb-archived-diagnostic", action="store_true",
                        help="Redacted private archived COMARB Art10 or ARBA ledger diagnostic (reviewed manifest on stdin); HOLD only")
    parser.add_argument("--iva-accepted-historical-replay", action="store_true",
                        help="Review original accepted LIVA and original Mis Comprobantes XLSX (private manifest JSON on stdin); no writes")
    parser.add_argument("--iva-historical-replay", action="store_true",
                        help="Read reviewed historical IVA source packet (private manifest JSON on stdin); no writes")
    parser.add_argument("--drive-policy-dir",type=Path,help="Registro privado estable por cliente; requiere --with-drive-purchases")
    parser.add_argument("--drive-capture-dir",type=Path,help="Legajo de adquisición Drive separado; requiere --with-drive-purchases")
    parser.add_argument("--with-drive-purchases",action="store_true",
                        help="Cotejar también política privada y captura ARCA/Drive de la misma tarjeta/período")
    parser.add_argument("--iva-prefiling-readiness", action="store_true",
                        help="Review raw closed-period IVA and explicit private classification manifest on stdin; no writes")
    parser.add_argument("--replay-source-dir", type=Path, help="Private source folder for historical replay or IVA prefiling readiness")
    parser.add_argument("--iva-portal-handoff", action="store_true",
                        help="Review exact existing Portal IVA PDFs received from the operator")
    parser.add_argument("--notice-review-at", help="Review exact offline notice packet; no mail or write")
    parser.add_argument("--iva-payable-as-of", help="Review archived payable IVA, SCT and the existing VEP; no writes")
    parser.add_argument("--observation", action="store_true", help="Read private observacion.json, no PDFs")
    parser.add_argument("--external-receipt", help="Name of an existing local PNG; use recibo-externo.json")
    parser.add_argument("--dossier-as-of", help="Project the same case at YYYY-MM-DD, including overdue cases")
    parser.add_argument("--confirmed-notice",action="store_true",
                        help="Add a private, operator-verified sent notice from aviso.json (dossier mode only)")
    args = parser.parse_args()
    try:
        directory = args.private_dir
        if (args.with_drive_purchases and not args.iva_prefiling_readiness) or ((args.drive_policy_dir is not None or args.drive_capture_dir is not None) and not args.with_drive_purchases):
            raise ValueError
        if args.ccma_preselection:
            import sys
            from am_hub_fiscal_ccma_preselection import review_preselection,MAX_MANIFEST
            if (any(x is not None for x in (args.detail,args.receipt,args.external_receipt,args.dossier_as_of,
                    args.iva_payable_as_of,args.notice_review_at,args.drive_policy_dir,args.drive_capture_dir,
                    args.replay_source_dir)) or any((args.observation,args.confirmed_notice,args.iibb_archived_diagnostic,
                    args.iva_historical_replay,args.iva_accepted_historical_replay,args.iva_prefiling_readiness,
                    args.iva_portal_handoff,args.with_drive_purchases))):
                raise ValueError
            result=review_preselection(directory,sys.stdin.buffer.read(MAX_MANIFEST+1))
            print(json.dumps(result,ensure_ascii=False))
            return
        if args.iibb_archived_diagnostic:
            import sys
            from am_hub_fiscal_iibb_archived_diagnostic import review_archived_iibb_diagnostic, MAX_MANIFEST
            if (any(x is not None for x in (
                    args.detail, args.receipt, args.external_receipt, args.dossier_as_of,
                    args.iva_payable_as_of, args.notice_review_at, args.drive_policy_dir,
                    args.drive_capture_dir))
                    or any((args.observation, args.confirmed_notice, args.iva_historical_replay,
                            args.iva_accepted_historical_replay, args.iva_prefiling_readiness,
                            args.iva_portal_handoff, args.with_drive_purchases))):
                raise ValueError
            result = review_archived_iibb_diagnostic(directory, args.replay_source_dir,
                                                       sys.stdin.buffer.read(MAX_MANIFEST + 1))
            print(json.dumps(result, ensure_ascii=False))
            return
        if args.iva_accepted_historical_replay:
            import sys
            from am_hub_fiscal_iva_accepted_book_replay import review_accepted_packet,MAX_MANIFEST
            if args.replay_source_dir is None or any((args.detail,args.receipt,args.observation,args.external_receipt,
                    args.dossier_as_of,args.confirmed_notice,args.iva_historical_replay,args.iva_prefiling_readiness,
                    args.iva_portal_handoff,args.iva_payable_as_of,args.notice_review_at,args.with_drive_purchases)):
                raise ValueError
            result=review_accepted_packet(directory,args.replay_source_dir,sys.stdin.buffer.read(MAX_MANIFEST+1))
            print(json.dumps(result,default=str,ensure_ascii=False))
            return
        if args.iva_prefiling_readiness:
            import sys
            from am_hub_fiscal_iva_prefiling_readiness import review_prefiling_packet, MAX_MANIFEST
            if args.replay_source_dir is None or any((args.detail,args.receipt,args.observation,args.external_receipt,
                    args.dossier_as_of,args.confirmed_notice,args.iva_historical_replay,args.iva_portal_handoff,
                    args.iva_payable_as_of,args.notice_review_at)):
                raise ValueError
            drive_args={}
            if args.with_drive_purchases:
                from am_hub_fiscal_drive_purchases import MAX_MANIFEST as MAX_DRIVE_MANIFEST
                from am_hub_fiscal_iva_historical_replay import read_private
                from am_hub_fiscal_drive_purchases_ui import MANIFEST_NAME
                capture_dir=args.drive_capture_dir or directory
                try:
                    drive_args["drive_manifest_bytes"]=read_private(capture_dir,MANIFEST_NAME,limit=MAX_DRIVE_MANIFEST)
                except FileNotFoundError:
                    # The stable policy alone is sufficient for explicit
                    # official-only clients. Explicit capture paths must exist.
                    if args.drive_capture_dir is not None or args.drive_policy_dir is None:raise
                if args.drive_capture_dir is not None:drive_args["drive_source_dir"]=capture_dir
                if args.drive_policy_dir is not None:drive_args["drive_policy_dir"]=args.drive_policy_dir
            result=review_prefiling_packet(directory,args.replay_source_dir,sys.stdin.buffer.read(MAX_MANIFEST+1),**drive_args)
            print(json.dumps(result,default=str,ensure_ascii=False))
            return
        if args.iva_historical_replay:
            import sys
            from am_hub_fiscal_iva_historical_replay import review_historical_packet

            if args.replay_source_dir is None or any((args.detail,args.receipt,args.observation,args.external_receipt,
                    args.dossier_as_of,args.confirmed_notice,args.iva_portal_handoff,args.iva_payable_as_of,args.notice_review_at)):
                raise ValueError
            result=review_historical_packet(directory,args.replay_source_dir,sys.stdin.buffer.read(65537))
            print(json.dumps(result,default=str,ensure_ascii=False))
            return
        if args.replay_source_dir is not None:
            raise ValueError
        if args.notice_review_at:
            from datetime import datetime
            from am_hub_fiscal_reviewed_notice import review

            if any((args.detail, args.receipt, args.observation, args.external_receipt,
                    args.dossier_as_of, args.confirmed_notice, args.iva_portal_handoff, args.iva_payable_as_of)):
                raise ValueError
            status, _ = review(directory, now=datetime.fromisoformat(args.notice_review_at))
            print(json.dumps(status, ensure_ascii=False))
            return
        if args.iva_payable_as_of:
            from datetime import date
            from am_hub_fiscal_iva_payable import review

            if any((args.detail, args.receipt, args.observation, args.external_receipt,
                    args.dossier_as_of, args.confirmed_notice, args.iva_portal_handoff)):
                raise ValueError
            day = date.fromisoformat(args.iva_payable_as_of)
            if day.isoformat() != args.iva_payable_as_of:
                raise ValueError
            print(json.dumps(review(private_case(directory), directory, as_of=day), ensure_ascii=False))
            return
        if args.iva_portal_handoff:
            from datetime import datetime, timezone
            import os
            from am_hub_fiscal_iva_portal_handoff import FLAG, review

            if os.getenv(FLAG) != "1" or any((args.detail, args.receipt, args.observation, args.external_receipt,
                    args.dossier_as_of, args.confirmed_notice)):
                raise ValueError
            print(json.dumps(review(private_case(directory), directory, now=datetime.now(timezone.utc)),
                             ensure_ascii=False))
            return
        case = private_case(directory)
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
