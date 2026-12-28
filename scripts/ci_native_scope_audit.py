"""Advisory, exact-scope historical hosted ARM receipt audit, NOT an ARM check.

Trusted audit branch only. The online mode reads fixed official GitHub REST
metadata, never checks out or executes target code, writes no GitHub state,
and cannot authorize publication. Unknown/missing evidence means HOLD.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request

REPO = "licmorenoalan-cell/am-hub"
API = "https://api.github.com"
PREFIX = "/repos/" + REPO
AUDIT_BRANCH = "codex/ci-native-scope-audit"
BASE = "912477d9603b04c8c9a5f29da8758ba1ac76743f"
HEAD = "fd3584da2cfcece246c7c577b5973cec2bf38caa"
BASE_TREE = "99bc8bf3ff78c8c093072e961a024ad24f771c70"
HEAD_TREE = "bba03c1fe869b3e04533669a80c62027c2e081e6"
NATIVE_TREE = "7a2b959e6a8a5f66b8810c812cea488b42351125"
QUALITY_BLOB = "53e526dd25634787aafe62f197e9449f2de12357"
WORKFLOW_PATH = ".github/workflows/quality.yml"
WORKFLOW_ID = 321853841
RUN_ID = 52266526287
RUN_NUMBER = 486
JOB_ID = 161632814541
JOB_NAME = "zoho-native-fixtures"
NATIVE_STEP = "Ensayar puente nativo de Zoho sin credenciales"
CHECKOUT_STEP = "Run actions/checkout@v4"
MAX_AGE = timedelta(hours=24)
CLOCK_SKEW = timedelta(seconds=60)
MAX_BODY = 4 * 1024 * 1024
ADDITIONS = {
    "am_hub_fiscal_calendar_arca_capture.py": "6e67e3a916ee52ae2b43c9d281624e7f0fb43d53",
    "docs/fiscal-calendar-arca-public.md": "f745b901f383252f0c51736266aced3b674274af",
    "scripts/fiscal_watch_arca_public.py": "38e507a66d120fe902d4639718d360c1b422f62f",
    "tests/fixtures/arca_public_agenda/feb-2027-excerpt.html": "931cbe2c0bfe0a4a8b9c59e4bf526dc1c424b00d",
    "tests/fixtures/arca_public_agenda/jan-2027-excerpt.html": "6b2205f31d3a6313fa28be4581c5e423b8470c6b",
    "tests/test_fiscal_calendar_arca_capture.py": "2fbbf2d757b82799e495267eb6d7d5c60a51cf4d",
}
DIRECTORIES = {str(parent) for path in ADDITIONS for parent in Path(path).parents
               if str(parent) != "."}
SHA = re.compile(r"[0-9a-f]{40}\Z")


class Rejected(ValueError):
    pass


def require(ok):
    if not ok:
        raise Rejected("evidence_unverified")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def parse_json(raw):
    return json.loads(raw, object_pairs_hook=unique_object,
                      parse_constant=lambda _: require(False))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never pass the authenticated Authorization header to another URL.
        return None


class GitHubReadOnly:
    def __init__(self, token):
        require(type(token) is str and 0 < len(token) <= 4096
                and token.isascii() and all(32 < ord(c) < 127 for c in token))
        self._token = token
        # Avoid environment-specified proxies, redirects and credential stores.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def get(self, path):
        # Only fixed repository API routes assembled from trusted IDs/SHAs.
        require(type(path) is str and (path == PREFIX or path.startswith(PREFIX + "/"))
                and re.fullmatch(r"/[A-Za-z0-9_./-]+(?:\?recursive=1|\?per_page=100)?", path)
                and ".." not in path)
        request = urllib.request.Request(API + path, method="GET", headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + self._token,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "AM-Hub-native-scope-advisory",
        })
        with self._opener.open(request, timeout=30) as reply:
            require(reply.status == 200 and reply.geturl() == API + path)
            require(reply.headers.get_content_type() == "application/json")
            raw = reply.read(MAX_BODY + 1)
        require(0 < len(raw) <= MAX_BODY)
        value = parse_json(raw)
        require(type(value) is dict)
        return value


def iso(value):
    require(type(value) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value))
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def positive_int(value):
    return type(value) is int and value > 0


def same_repo(obj, repo_id):
    require(type(obj) is dict and type(obj.get("id")) is int and obj["id"] == repo_id
            and obj.get("full_name") == REPO)


def validate_run(obj, repo_id, now):
    require(type(obj) is dict and obj["id"] == RUN_ID and obj["run_number"] == RUN_NUMBER
            and obj["workflow_id"] == WORKFLOW_ID and obj["path"] == WORKFLOW_PATH
            and obj["name"] == "Calidad" and obj["event"] == "push"
            and obj["head_branch"] == "main" and obj["head_sha"] == BASE
            and obj["status"] == "completed" and obj["conclusion"] == "success"
            and positive_int(obj["run_attempt"]))
    same_repo(obj["repository"], repo_id)
    same_repo(obj["head_repository"], repo_id)
    created, started, updated = (iso(obj[k]) for k in ("created_at", "run_started_at", "updated_at"))
    require(created <= started <= updated <= now + CLOCK_SKEW
            and now - updated <= MAX_AGE and now - started <= MAX_AGE)
    return obj["run_attempt"], (created, started, updated)


def validate_job(job, attempt, run_times, now):
    require(type(job) is dict and job["id"] == JOB_ID and job["run_id"] == RUN_ID
            and job["run_attempt"] == attempt and job["head_sha"] == BASE
            and job["head_branch"] == "main" and job["workflow_name"] == "Calidad"
            and job["name"] == JOB_NAME and job["status"] == "completed"
            and job["conclusion"] == "success" and job["labels"] == ["macos-15"])
    # A hosted label is not self-hosted. Require actual nonempty runner metadata;
    # never infer an absent architecture string or an omitted attempt.
    # The authenticated hosted job uses group ID 0 (GitHub Actions default
    # hosted group sentinel). Accept this exact pair, not other groups, bools,
    # missing fields or arbitrary nonnegative IDs.
    require(positive_int(job["runner_id"])
            and type(job["runner_group_id"]) is int and job["runner_group_id"] == 0
            and type(job["runner_name"]) is str and bool(job["runner_name"].strip())
            and job["runner_group_name"] == "GitHub Actions")
    started, completed = iso(job["started_at"]), iso(job["completed_at"])
    _, run_started, run_updated = run_times
    require(run_started <= started < completed <= run_updated + CLOCK_SKEW
            and completed <= now + CLOCK_SKEW and now - completed <= MAX_AGE)
    steps = job["steps"]
    require(type(steps) is list and 2 <= len(steps) <= 20)
    names = {}
    numbers = set()
    for step in steps:
        name, number = step["name"], step["number"]
        require(type(name) is str and bool(name) and name not in names
                and positive_int(number) and number not in numbers
                and step["status"] == "completed" and step["conclusion"] == "success")
        begin, finish = iso(step["started_at"]), iso(step["completed_at"])
        require(started - CLOCK_SKEW <= begin <= finish <= completed + CLOCK_SKEW)
        names[name] = (number, begin, finish)
        numbers.add(number)
    require(CHECKOUT_STEP in names and NATIVE_STEP in names
            and names[CHECKOUT_STEP][0] < names[NATIVE_STEP][0]
            and names[CHECKOUT_STEP][2] <= names[NATIVE_STEP][1] + CLOCK_SKEW)
    # Both the attempt-list and direct-job endpoint must agree on runner,
    # timing, labels and each completed step, not just the result string.
    return (job["runner_id"], job["runner_group_id"], job["runner_name"],
            job["runner_group_name"], tuple(job["labels"]), started, completed,
            tuple((n, names[n]) for n in sorted(names)))


def tree_map(entries):
    require(type(entries) is list and 0 < len(entries) <= 10000)
    result = {}
    for item in entries:
        path, mode, kind, digest = (item[k] for k in ("path", "mode", "type", "sha"))
        require(type(path) is str and 0 < len(path) <= 4096 and not path.startswith("/")
                and all(part not in ("", ".", "..") for part in path.split("/"))
                and not any(ord(c) < 32 or ord(c) == 127 for c in path)
                and path not in result and type(digest) is str and SHA.fullmatch(digest)
                and (mode, kind) in {("040000", "tree"), ("100644", "blob"),
                    ("100755", "blob"), ("120000", "blob"), ("160000", "commit")})
        result[path] = (mode, kind, digest)
    # Every parent is represented in recursive tree metadata. Reject partial
    # responses or hidden nested changes even if the top-level IDs look right.
    for path in result:
        for parent in Path(path).parents:
            if str(parent) != ".":
                require(result.get(str(parent), (None, None))[:2] == ("040000", "tree"))
    return result


def exact_scope(base, target):
    for tree in (base, target):
        require(tree.get("deploy/zoho_bridge") == ("040000", "tree", NATIVE_TREE)
                and tree.get(WORKFLOW_PATH) == ("100644", "blob", QUALITY_BLOB))
    changed = {p for p in base.keys() | target.keys() if base.get(p) != target.get(p)}
    leaf_changes = changed - DIRECTORIES
    require(leaf_changes == set(ADDITIONS) and changed == set(ADDITIONS) | DIRECTORIES)
    for directory in DIRECTORIES:
        require(target.get(directory, (None, None))[:2] == ("040000", "tree")
                and (directory not in base or base[directory][:2] == ("040000", "tree")))
    for path, digest in ADDITIONS.items():
        require(path not in base and target[path] == ("100644", "blob", digest))
    return len(leaf_changes)


def api_scope(get):
    def commit(sha, tree_sha):
        obj = get(PREFIX + "/git/commits/" + sha)
        require(obj["sha"] == sha and obj["tree"]["sha"] == tree_sha)
        return obj
    commit(BASE, BASE_TREE)
    target = commit(HEAD, HEAD_TREE)
    require(type(target["parents"]) is list and len(target["parents"]) == 1
            and target["parents"][0]["sha"] == BASE)
    def tree(sha):
        obj = get(PREFIX + "/git/trees/" + sha + "?recursive=1")
        require(obj["sha"] == sha and obj["truncated"] is False)
        return tree_map(obj["tree"])
    return exact_scope(tree(BASE_TREE), tree(HEAD_TREE))


def main_is_exact(get):
    obj = get(PREFIX + "/git/ref/heads/main")
    require(obj["ref"] == "refs/heads/main" and obj["object"]["type"] == "commit"
            and obj["object"]["sha"] == BASE)


def advisory(stage, *, receipt=False, scope=False):
    # Status deliberately is NOT CI success or an actual target ARM run.
    return {
        "advisory_status": "historical_evidence_review_only" if receipt and scope else "HOLD",
        "checkpoint": stage,
        "exact_scope_verified": scope,
        "historical_hosted_main_receipt_verified": receipt,
        "target_hosted_arm_execution_verified": False,
        "original_arm_control_required": True,
        "target_linux_intel_and_local_arm_review_required": True,
        "ci_success": False,
        "publication_authorized": False,
        "changed_fiscal_files": len(ADDITIONS) if scope else None,
    }


def review_online(get, now=None):
    stage = "repository"; scope = False
    use_live_clock = now is None
    try:
        now = datetime.now(timezone.utc) if use_live_clock else now
        require(type(now) is datetime and now.tzinfo is not None)
        repo = get(PREFIX)
        require(positive_int(repo["id"]))
        same_repo(repo, repo["id"])
        stage = "current_main"
        main_is_exact(get)
        stage = "exact_scope"
        require(api_scope(get) == len(ADDITIONS))
        scope = True
        stage = "workflow_identity"
        wf = get(PREFIX + "/actions/workflows/" + str(WORKFLOW_ID))
        require(wf["id"] == WORKFLOW_ID and wf["name"] == "Calidad"
                and wf["path"] == WORKFLOW_PATH and wf["state"] == "active")
        stage = "historical_main_run"
        run_path = PREFIX + "/actions/runs/" + str(RUN_ID)
        run = get(run_path)
        attempt, times = validate_run(run, repo["id"], now)
        stage = "run_attempt"
        attempt_path = run_path + "/attempts/" + str(attempt)
        attempt_obj = get(attempt_path)
        require(validate_run(attempt_obj, repo["id"], now) == (attempt, times))
        stage = "attempt_jobs"
        jobs = get(attempt_path + "/jobs?per_page=100")
        require(jobs["total_count"] == 3 and type(jobs["jobs"]) is list and len(jobs["jobs"]) == 3)
        require({j["name"] for j in jobs["jobs"]} == {"tests", JOB_NAME, "zoho-native-fixtures-intel"}
                and len({j["id"] for j in jobs["jobs"]}) == 3)
        for j in jobs["jobs"]:
            require(j["run_id"] == RUN_ID and j["run_attempt"] == attempt
                    and j["head_sha"] == BASE and j["head_branch"] == "main"
                    and j["status"] == "completed" and j["conclusion"] == "success")
        listed = next(j for j in jobs["jobs"] if j["name"] == JOB_NAME)
        expected = validate_job(listed, attempt, times, now)
        stage = "hosted_arm_job"
        job = get(PREFIX + "/actions/jobs/" + str(JOB_ID))
        require(validate_job(job, attempt, times, now) == expected)
        stage = "final_recheck"
        main_is_exact(get)
        final_now = datetime.now(timezone.utc) if use_live_clock else now
        require(validate_run(get(run_path), repo["id"], final_now) == (attempt, times))
        require(validate_job(job, attempt, times, final_now) == expected)
        return advisory("historical_receipt_and_exact_scope", receipt=True, scope=True)
    except Exception:
        # No external payload, header, URL, token, exception or private value.
        return advisory(stage, scope=scope)


def git(repo, *args):
    env = {"PATH": os.defpath, "HOME": "/nonexistent",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1"}
    return subprocess.check_output(["git", "-C", str(repo), *args], env=env,
                                    stderr=subprocess.DEVNULL, timeout=20)


def offline_scope(repo):
    try:
        require(git(repo, "rev-parse", BASE + "^{tree}").decode().strip() == BASE_TREE
                and git(repo, "rev-parse", HEAD + "^{tree}").decode().strip() == HEAD_TREE
                and git(repo, "rev-list", "--parents", "-n", "1", HEAD).decode().split() == [HEAD, BASE])
        def tree(commit):
            rows = git(repo, "ls-tree", "-rtz", commit).decode("utf-8").split("\0")
            require(rows[-1] == "")
            entries = []
            for row in rows[:-1]:
                meta, path = row.split("\t", 1)
                mode, kind, digest = meta.split()
                entries.append(dict(path=path, mode=mode, type=kind, sha=digest))
            return tree_map(entries)
        require(exact_scope(tree(BASE), tree(HEAD)) == len(ADDITIONS))
        return advisory("offline_scope_only_hosted_receipt_required", scope=True)
    except Exception:
        return advisory("offline_scope")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Advisory historical ARM evidence audit, not target CI.")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--online", action="store_true")
    modes.add_argument("--offline-scope", action="store_true")
    parser.add_argument("--repo-dir", type=Path, default=Path.cwd(), help="Offline inspection only")
    args = parser.parse_args(argv)
    if args.offline_scope:
        output = offline_scope(args.repo_dir)
    elif (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("GITHUB_EVENT_NAME") != "push"
            or os.environ.get("GITHUB_REF") != "refs/heads/" + AUDIT_BRANCH
            or os.environ.get("GITHUB_REPOSITORY") != REPO):
        output = advisory("trusted_audit_context_required")
    else:
        try:
            output = review_online(GitHubReadOnly(os.environ.get("GITHUB_TOKEN")).get)
        except Exception:
            output = advisory("authenticated_read_only_api_required")
    print(json.dumps(output, sort_keys=True))
    return 0 if output["advisory_status"] == "historical_evidence_review_only" else 2


if __name__ == "__main__":
    raise SystemExit(main())
