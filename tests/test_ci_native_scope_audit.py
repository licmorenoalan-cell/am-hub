"""Synthetic GitHub metadata only: no token, network, target code or mutations."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import ci_native_scope_audit as audit

NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
REPO_ID = 123456
ATTEMPT = 1
CREATE = "2026-12-28T09:30:00Z"
START = "2026-12-28T09:31:00Z"
BEGIN = "2026-12-28T10:00:00Z"
END = "2026-12-28T10:05:00Z"
UPDATED = "2026-12-28T10:06:00Z"
P = audit.PREFIX
RUN = P + "/actions/runs/" + str(audit.RUN_ID)
ATTEMPT_PATH = RUN + "/attempts/1"
JOBS = ATTEMPT_PATH + "/jobs?per_page=100"
ARM = P + "/actions/jobs/" + str(audit.JOB_ID)
MAIN = P + "/git/ref/heads/main"
WF = P + "/actions/workflows/" + str(audit.WORKFLOW_ID)
BASE_COMMIT = P + "/git/commits/" + audit.BASE
HEAD_COMMIT = P + "/git/commits/" + audit.HEAD
BASE_TREE = P + "/git/trees/" + audit.BASE_TREE + "?recursive=1"
HEAD_TREE = P + "/git/trees/" + audit.HEAD_TREE + "?recursive=1"


def entry(path, mode, kind, sha):
    return dict(path=path, mode=mode, type=kind, sha=sha)


def fixture():
    repo = dict(id=REPO_ID, full_name=audit.REPO)
    run = dict(id=audit.RUN_ID, run_number=audit.RUN_NUMBER, workflow_id=audit.WORKFLOW_ID,
               path=audit.WORKFLOW_PATH, name="Calidad", event="push", head_branch="main",
               head_sha=audit.BASE, status="completed", conclusion="success", run_attempt=ATTEMPT,
               repository=repo.copy(), head_repository=repo.copy(), created_at=CREATE,
               run_started_at=START, updated_at=UPDATED)
    job = dict(id=audit.JOB_ID, run_id=audit.RUN_ID, run_attempt=ATTEMPT, head_sha=audit.BASE,
               head_branch="main", workflow_name="Calidad", name=audit.JOB_NAME, status="completed",
               conclusion="success", labels=["macos-15"], runner_id=478239, runner_group_id=0,
               runner_name="GitHub Actions 42", runner_group_name="GitHub Actions", started_at=BEGIN,
               completed_at=END, steps=[
                   dict(name="Set up job", number=1, status="completed", conclusion="success",
                        started_at=BEGIN, completed_at="2026-12-28T10:01:00Z"),
                   dict(name=audit.CHECKOUT_STEP, number=2, status="completed", conclusion="success",
                        started_at="2026-12-28T10:01:00Z", completed_at="2026-12-28T10:02:00Z"),
                   dict(name=audit.NATIVE_STEP, number=3, status="completed", conclusion="success",
                        started_at="2026-12-28T10:02:00Z", completed_at="2026-12-28T10:04:00Z"),
                   dict(name="Complete job", number=4, status="completed", conclusion="success",
                        started_at="2026-12-28T10:04:00Z", completed_at=END),
               ])
    other = {k: job[k] for k in ("run_id", "run_attempt", "head_sha", "head_branch", "status", "conclusion")}
    base = [
        entry("deploy", "040000", "tree", "1"*40),
        entry("deploy/zoho_bridge", "040000", "tree", audit.NATIVE_TREE),
        entry("deploy/zoho_bridge/Bridge.swift", "100644", "blob", "2"*40),
        entry(".github", "040000", "tree", "3"*40),
        entry(".github/workflows", "040000", "tree", "4"*40),
        entry(audit.WORKFLOW_PATH, "100644", "blob", audit.QUALITY_BLOB),
        entry("app.py", "100644", "blob", "5"*40),
        entry("requirements.txt", "100644", "blob", "6"*40),
    ]
    # Existing directories and their changed tree roots, plus new trees are
    # represented. In production the exact Git commit/root IDs are also checked.
    target = deepcopy(base)
    for p in sorted(audit.DIRECTORIES):
        target.append(entry(p, "040000", "tree", "7"*40))
        if p != "tests/fixtures/arca_public_agenda":
            base.append(entry(p, "040000", "tree", "8"*40))
    target.extend(entry(p, "100644", "blob", s) for p, s in audit.ADDITIONS.items())
    return {
        P: repo,
        MAIN: dict(ref="refs/heads/main", object=dict(type="commit", sha=audit.BASE)),
        BASE_COMMIT: dict(sha=audit.BASE, tree=dict(sha=audit.BASE_TREE), parents=[]),
        HEAD_COMMIT: dict(sha=audit.HEAD, tree=dict(sha=audit.HEAD_TREE),
                          parents=[dict(sha=audit.BASE)]),
        BASE_TREE: dict(sha=audit.BASE_TREE, truncated=False, tree=base),
        HEAD_TREE: dict(sha=audit.HEAD_TREE, truncated=False, tree=target),
        WF: dict(id=audit.WORKFLOW_ID, name="Calidad", path=audit.WORKFLOW_PATH, state="active"),
        RUN: run,
        ATTEMPT_PATH: deepcopy(run),
        JOBS: dict(total_count=3, jobs=[deepcopy(job), dict(other, id=1, name="tests"),
                   dict(other, id=2, name="zoho-native-fixtures-intel")]),
        ARM: job,
    }


class Reader:
    def __init__(self, data):
        self.data = data
        self.reads = []
    def get(self, path):
        self.reads.append(path)
        return deepcopy(self.data[path])


class AuditTests(unittest.TestCase):
    def check_hold(self, reader, checkpoint):
        result = audit.review_online(reader.get, NOW)
        self.assertEqual(result["checkpoint"], checkpoint)
        self.assertEqual(result["advisory_status"], "HOLD")
        self.assertFalse(result["historical_hosted_main_receipt_verified"])
        self.assertFalse(result["ci_success"])
        self.assertFalse(result["publication_authorized"])
        self.assertTrue(result["original_arm_control_required"])

    def test_complete_receipt_is_not_ci_or_authorization(self):
        r = Reader(fixture())
        result = audit.review_online(r.get, NOW)
        self.assertEqual(result["advisory_status"], "historical_evidence_review_only")
        self.assertTrue(result["exact_scope_verified"])
        self.assertTrue(result["historical_hosted_main_receipt_verified"])
        self.assertEqual(result["changed_fiscal_files"], 6)
        self.assertFalse(result["ci_success"])
        self.assertFalse(result["publication_authorized"])
        self.assertFalse(result["target_hosted_arm_execution_verified"])
        self.assertTrue(result["original_arm_control_required"])
        self.assertTrue(result["target_linux_intel_and_local_arm_review_required"])
        self.assertEqual(r.reads.count(MAIN), 2)
        self.assertEqual(r.reads.count(RUN), 2)

    def test_repository_run_metadata_mismatch_and_omission(self):
        cases = [
            (P, "full_name", "wrong/other", "repository"),
            (P, "id", True, "repository"),
            (MAIN, "ref", "refs/heads/other", "current_main"),
            (WF, "id", 1, "workflow_identity"),
            (WF, "path", ".github/workflows/other.yml", "workflow_identity"),
            (WF, "state", "disabled_manually", "workflow_identity"),
            (RUN, "id", 1, "historical_main_run"),
            (RUN, "run_number", 489, "historical_main_run"),
            (RUN, "workflow_id", 1, "historical_main_run"),
            (RUN, "event", "pull_request", "historical_main_run"),
            (RUN, "head_branch", "PR", "historical_main_run"),
            (RUN, "head_sha", audit.HEAD, "historical_main_run"),
            (RUN, "conclusion", "cancelled", "historical_main_run"),
            (RUN, "status", "in_progress", "historical_main_run"),
            (RUN, "run_attempt", None, "historical_main_run"),
            (RUN, "run_attempt", True, "historical_main_run"),
            (RUN, "head_repository", dict(id=REPO_ID+1,full_name=audit.REPO), "historical_main_run"),
            (RUN, "repository", dict(id=REPO_ID,full_name="other/repo"), "historical_main_run"),
            (RUN, "updated_at", "2026-12-26T10:06:00Z", "historical_main_run"),
            (RUN, "updated_at", "2026-12-28T17:00:00Z", "historical_main_run"),
            (ATTEMPT_PATH, "run_attempt", 2, "run_attempt"),
            (JOBS, "total_count", 4, "attempt_jobs"),
            (JOBS, "jobs", [], "attempt_jobs"),
            (ARM, "id", 3, "hosted_arm_job"),
            (ARM, "run_id", 4, "hosted_arm_job"),
            (ARM, "run_attempt", 2, "hosted_arm_job"),
            (ARM, "head_sha", audit.HEAD, "hosted_arm_job"),
            (ARM, "head_branch", "other", "hosted_arm_job"),
            (ARM, "workflow_name", "Other", "hosted_arm_job"),
            (ARM, "name", "zoho-native-fixtures-intel", "hosted_arm_job"),
            (ARM, "labels", ["macos-15-intel"], "hosted_arm_job"),
            (ARM, "labels", ["self-hosted","macos-15"], "hosted_arm_job"),
            (ARM, "labels", [], "hosted_arm_job"),
            (ARM, "runner_group_name", "Self-hosted", "hosted_arm_job"),
            (ARM, "runner_group_id", 2, "hosted_arm_job"),
            (ARM, "runner_group_id", -1, "hosted_arm_job"),
            (ARM, "runner_group_id", False, "hosted_arm_job"),
            (ARM, "runner_group_id", "0", "hosted_arm_job"),
            (ARM, "runner_id", 0, "hosted_arm_job"),
            (ARM, "runner_name", "", "hosted_arm_job"),
            (ARM, "runner_name", "GitHub Actions 43", "hosted_arm_job"),
            (ARM, "runner_id", 478240, "hosted_arm_job"),
            (ARM, "conclusion", "skipped", "hosted_arm_job"),
            (ARM, "completed_at", "2026-12-26T00:00:00Z", "hosted_arm_job"),
            (ARM, "steps", [], "hosted_arm_job"),
        ]
        for path, field, value, checkpoint in cases:
            with self.subTest(path=path,field=field,value=value):
                d = fixture(); d[path][field] = value
                self.check_hold(Reader(d), checkpoint)
        for field in ("labels","run_attempt","runner_group_id","steps","completed_at"):
            with self.subTest(missing=field):
                d = fixture(); del d[ARM][field]
                self.check_hold(Reader(d), "hosted_arm_job")

    def test_bad_attempt_or_step_never_passes(self):
        for mutation in (
            lambda x: x["jobs"][1].update(conclusion="cancelled"),
            lambda x: x["jobs"][1].update(head_sha=audit.HEAD),
            lambda x: x["jobs"][0].update(run_attempt=2),
            lambda x: x["jobs"][0].update(labels=["macos-15-intel"]),
            lambda x: x["jobs"][0].update(steps=[]),
        ):
            d=fixture(); mutation(d[JOBS]); self.check_hold(Reader(d),"attempt_jobs")
        for mutation in (
            lambda x: x["steps"][2].update(conclusion="failure"),
            lambda x: x["steps"][2].update(name="a different native step"),
            lambda x: x["steps"][2].update(number=2),
            lambda x: x["steps"][2].update(started_at="2026-12-28T09:30:00Z"),
            lambda x: x["steps"][1].update(conclusion="skipped"),
            lambda x: x["steps"][2].update(completed_at="2026-12-28T10:03:59Z"),
        ):
            d=fixture(); mutation(d[ARM]); self.check_hold(Reader(d),"hosted_arm_job")

    def test_hosted_default_group_zero_is_exact_not_a_relaxation(self):
        for change in (
            {"runner_group_id": 2},
            {"runner_group_id": -1},
            {"runner_group_id": False},
            {"runner_group_id": "0"},
            {"runner_group_name": "Default"},
            {"runner_group_name": "Self-hosted", "labels": ["self-hosted", "macos-15"]},
        ):
            with self.subTest(change=change):
                d = fixture()
                d[ARM].update(change)
                d[JOBS]["jobs"][0].update(change)
                self.check_hold(Reader(d), "attempt_jobs")

    def test_scope_mutation_holds_without_receipt_reads(self):
        cases = [
            lambda d: d[MAIN]["object"].update(sha=audit.HEAD),
            lambda d: d[BASE_COMMIT]["tree"].update(sha="0"*40),
            lambda d: d[HEAD_COMMIT]["tree"].update(sha="0"*40),
            lambda d: d[HEAD_COMMIT].update(parents=[dict(sha="0"*40)]),
            lambda d: d[HEAD_TREE].update(truncated=True),
            lambda d: d[HEAD_TREE]["tree"].append(entry("new-unknown.py","100644","blob","0"*40)),
            lambda d: d[HEAD_TREE]["tree"].append(entry("empty-directory","040000","tree","0"*40)),
            lambda d: d[HEAD_TREE]["tree"].append(entry("missing/parent.py","100644","blob","0"*40)),
            lambda d: d[HEAD_TREE]["tree"].append(deepcopy(d[HEAD_TREE]["tree"][0])),
            lambda d: next(x for x in d[HEAD_TREE]["tree"] if x["path"]==audit.WORKFLOW_PATH).update(sha="0"*40),
            lambda d: next(x for x in d[HEAD_TREE]["tree"] if x["path"]=="deploy/zoho_bridge").update(sha="0"*40),
            lambda d: next(x for x in d[HEAD_TREE]["tree"] if x["path"]=="deploy/zoho_bridge/Bridge.swift").update(sha="0"*40),
            lambda d: next(x for x in d[HEAD_TREE]["tree"] if x["path"]=="app.py").update(sha="0"*40),
            lambda d: next(x for x in d[HEAD_TREE]["tree"] if x["path"]=="requirements.txt").update(sha="0"*40),
            lambda d: next(x for x in d[HEAD_TREE]["tree"] if x["path"] in audit.ADDITIONS).update(mode="120000"),
            lambda d: next(x for x in d[HEAD_TREE]["tree"] if x["path"] in audit.ADDITIONS).update(mode="100755"),
            lambda d: next(x for x in d[HEAD_TREE]["tree"] if x["path"] in audit.ADDITIONS).update(sha="0"*40),
            lambda d: d[HEAD_TREE]["tree"].remove(next(x for x in d[HEAD_TREE]["tree"] if x["path"] in audit.ADDITIONS)),
            lambda d: d[HEAD_TREE]["tree"].remove(next(x for x in d[HEAD_TREE]["tree"] if x["path"]=="app.py")),
        ]
        for i,change in enumerate(cases):
            with self.subTest(case=i):
                d=fixture();change(d);r=Reader(d)
                self.check_hold(r, "current_main" if i==0 else "exact_scope")
                self.assertNotIn(RUN,r.reads)

    def test_recheck_catches_moving_main_or_run(self):
        for change in (MAIN,RUN):
            with self.subTest(change=change):
                r=Reader(fixture())
                def get(path):
                    value=r.get(path)
                    if path==change and r.reads.count(path)>1:
                        if path==MAIN:value["object"]["sha"]="0"*40
                        else:value["run_attempt"]=2
                    return value
                out=audit.review_online(get,NOW)
                self.assertEqual(out["checkpoint"],"final_recheck")
                self.assertFalse(out["historical_hosted_main_receipt_verified"])

    def test_freshness_expired(self):
        out=audit.review_online(Reader(fixture()).get,datetime(2026,12,29,15,tzinfo=timezone.utc))
        self.assertEqual(out["checkpoint"],"historical_main_run")
        self.assertFalse(out["historical_hosted_main_receipt_verified"])

    def test_cli_context_gate_and_synthetic_success(self):
        with patch.dict("os.environ",{},clear=True),patch("sys.stdout",new_callable=io.StringIO) as out:
            self.assertEqual(audit.main(["--online"]),2)
            self.assertEqual(json.loads(out.getvalue())["checkpoint"],"trusted_audit_context_required")
        context=dict(GITHUB_ACTIONS="true",GITHUB_EVENT_NAME="push",GITHUB_REF="refs/heads/"+audit.AUDIT_BRANCH,
                     GITHUB_REPOSITORY=audit.REPO,GITHUB_TOKEN="synthetic-token")
        real_review=audit.review_online
        with patch.dict("os.environ",context,clear=True),patch.object(audit,"GitHubReadOnly",return_value=Reader(fixture())), \
                patch.object(audit,"review_online",side_effect=lambda get:real_review(get,NOW)), \
                patch("sys.stdout",new_callable=io.StringIO) as out:
            self.assertEqual(audit.main(["--online"]),0)
            self.assertNotIn("synthetic-token",out.getvalue())
            self.assertFalse(json.loads(out.getvalue())["ci_success"])

    def test_transport_get_only_no_redirect_or_external_path(self):
        class Reply:
            status=200
            headers=SimpleNamespace(get_content_type=lambda:"application/json")
            def geturl(self):return audit.API+P
            def read(self,n):return b'{"id":1}'
            def __enter__(self):return self
            def __exit__(self,*args):pass
        api=audit.GitHubReadOnly("synthetic-token")
        self.assertIsNone(audit.NoRedirect().redirect_request(None,None,302,"",{},"https://example.invalid"))
        with patch.object(api._opener,"open",return_value=Reply()) as call:
            self.assertEqual(api.get(P),{"id":1})
            req=call.call_args.args[0]
            self.assertEqual(req.get_method(),"GET")
            self.assertEqual(req.full_url,audit.API+P)
            self.assertEqual(req.get_header("Authorization"),"Bearer synthetic-token")
        for path in ("/other/repo","https://example.invalid",P+"/../x",P+"?x=redirect",P+"/x?per_page=101"):
            with self.subTest(path=path),patch.object(api._opener,"open") as call:
                with self.assertRaises(audit.Rejected):api.get(path)
                call.assert_not_called()
        for raw in (b'{"x":1,"x":2}',b'{"x":NaN}'):
            with self.assertRaises(audit.Rejected):audit.parse_json(raw)

    def test_quality_workflow_byte_identical_and_advisory_is_separate(self):
        root=Path(__file__).resolve().parents[1]
        orig=(root/audit.WORKFLOW_PATH).read_bytes()
        blob=hashlib.sha1(b"blob "+str(len(orig)).encode()+b"\0"+orig).hexdigest()
        self.assertEqual(blob,audit.QUALITY_BLOB)
        yml=(root/".github/workflows/ci-native-scope-advisory.yml").read_text()
        self.assertIn("branches: [codex/ci-native-scope-audit]",yml)
        self.assertIn("actions: read",yml)
        self.assertIn("contents: read",yml)
        self.assertNotIn("pull_request_target:",yml)
        self.assertNotIn("write-all",yml)
        self.assertNotIn("statuses:",yml)
        self.assertNotIn("checks:",yml)
        self.assertNotIn("continue-on-error:",yml)
        self.assertIn("persist-credentials: false",yml)
        self.assertNotIn(audit.HEAD,yml)


if __name__=="__main__":
    unittest.main()
