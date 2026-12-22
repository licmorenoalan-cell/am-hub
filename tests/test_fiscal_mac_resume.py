from dataclasses import replace
from datetime import date, datetime, timedelta
from hashlib import sha256
import sqlite3
import json
import subprocess
import sys

import pytest

from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import Evidence, Scope


def test_mac_offline_catch_up_respects_agenda_approval_and_deadline(tmp_path):
    tmp_path.chmod(0o700)
    queue = Queue(tmp_path.resolve())
    scope = Scope("DEMO-MAC","00000000019","2026-11","1","fixture@example.com")
    docs = {"ddjj": b"%PDF-DDJJ-ficticia", "acuse": b"%PDF-ACUSE-ficticio"}
    proof = Evidence(scope,"9900000001",date(2026,12,23),"0",
                     tuple(sorted((k,sha256(v).hexdigest()) for k,v in docs.items())),True)
    fields = dict(cliente="Titular ficticio",email=scope.email,resultado="Sin saldo",monto="0")
    scheduled = datetime(2026,12,22,9,tzinfo=ART)
    queue.stage(scope,proof,fields,docs,scheduled)
    later = scheduled+timedelta(hours=3)
    assert queue.reschedule(scope,proof,fields,later,expected_revision=1,
                            now=scheduled-timedelta(hours=1)) == 2
    approval = queue._binding(scope,proof,fields)
    queue = Queue(tmp_path.resolve())  # simulate process shutdown and cold start

    def resume(now, **override):
        values = dict(verified_due=proof.due, approval_until=scheduled+timedelta(days=3),
                      approved=approval, agenda_revision=2)
        return queue.resume_fixture_plan(scope,proof,fields,now,**dict(values,**override))

    assert resume(scheduled,agenda_revision=1) == "schedule_superseded"
    assert resume(scheduled) == "waiting_for_schedule"
    assert resume(later+timedelta(hours=2)) == "ready_for_offline_review"
    assert resume(later,verified_due=None) == "official_deadline_unverified"
    assert resume(later,approval_until=later) == "approval_expired"
    assert resume(scheduled+timedelta(days=2)) == "legal_deadline_missed"
    assert resume(later,approved=None) == "scope_unverified"
    assert not (tmp_path/"fiscal-draft-journal.sqlite3").exists()
    with sqlite3.connect(queue.path) as db:
        assert db.execute("SELECT state FROM job").fetchone() == ("scheduled",)
        db.execute("UPDATE job SET state='dispatching'")
    assert resume(later) == "reconcile_only"
    with pytest.raises(ValueError,match="ficticia"):
        queue.resume_fixture_plan(replace(scope,email="other@example.com"),proof,fields,later,
                                  verified_due=proof.due,approval_until=later,approved=approval,
                                  agenda_revision=2)


def test_resume_fixture_through_fresh_local_processes(tmp_path):
    tmp_path.chmod(0o700)
    def launch(action, at):
        result = subprocess.run([sys.executable,"-m","scripts.fiscal_mac_resume_fixture",action,
                                 "--dir",str(tmp_path.resolve()),"--at",at], check=True, capture_output=True)
        result = json.loads(result.stdout)
        assert result["mode"] == "SOLO_FIXTURES" and result["external_actions"] == 0
        return result["status"]

    early = "2026-12-22T08:00:00-03:00"
    assert launch("resume", early) == "fixture_not_staged"
    assert not tuple(tmp_path.iterdir())
    assert launch("stage", early) == "fixture_staged"
    assert launch("resume", early) == "waiting_for_schedule"
    assert launch("resume", "2026-12-22T15:00:00-03:00") == "ready_for_offline_review"
    assert launch("resume", "2026-12-24T15:00:00-03:00") == "legal_deadline_missed"
    assert launch("wake", early) == "waiting_for_schedule"
    assert launch("wake", "2026-12-22T15:00:00-03:00") == "offline_review_recorded"
    assert launch("wake", "2026-12-22T15:01:00-03:00") == "offline_review_already_recorded"
    with sqlite3.connect(tmp_path / "dispatch.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM fixture_wake").fetchone() == (1,)
        assert db.execute("SELECT state FROM job").fetchone() == ("scheduled",)
    assert not (tmp_path / "fiscal-draft-journal.sqlite3").exists()
