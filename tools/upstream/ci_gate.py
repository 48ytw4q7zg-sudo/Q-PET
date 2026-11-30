#!/usr/bin/env python3
"""Attest trusted-suite results without running or importing candidate code.

This module runs from a trusted main checkout after workflow_run. GitHub's run
head SHA identifies a PR head, not necessarily the merge commit checked out by
actions/checkout. Five first-checkout log windows therefore bind the actual
tested merge to the current PR head and current main before a status is issued.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
from dataclasses import dataclass
import urllib.error
import urllib.parse
import urllib.request


REPOSITORY = "48ytw4q7zg-sudo/Q-PET"
REPOSITORY_ID = 1475455955
DEFAULT_BRANCH = "main"
WORKFLOW_NAME = "Unified companion suite"
WORKFLOW_PATH = ".github/workflows/suite.yml"
STATUS_CONTEXT = "qpet/upstream-integration"
CHECKOUT_STEP = "Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
PREFIX = f"/repos/{REPOSITORY}"
API_ORIGIN = "https://api.github.com"
JSON_LIMIT = 4 * 1024 * 1024
LOG_PREFIX_LIMIT = 1024 * 1024

_COMMON = (
    "Verify tracked resources",
    "Compile Q-PET",
    "Core and real loopback protocol checks",
    "Actual suite HTTP endpoints and request guards",
    "Component configuration and archive checks",
    "Actual MaiBot SDK and HTTP plugin contracts",
    "Parse PowerShell scripts",
    "Program generation ownership, hashes and rollback resolution",
)
_MAIBOT = (
    "Build the actual backend with its pinned runtime dependencies",
    "Exercise real Host, Planner, tool discovery and gateway callbacks",
)
# Keep this allowlist in trusted main. A candidate cannot supply new expected
# jobs or turn its own skipped/renamed checks into an independent attestation.
REQUIRED_JOBS = {
    "check (ubuntu-latest)": _COMMON + ("Installer boundary checks",),
    "check (windows-latest)": _COMMON + ("Windows PowerShell and managed process lifecycle",),
    "Actual MaiBot source backend and SDK runtime (ubuntu-latest)": _MAIBOT,
    "Actual MaiBot source backend and SDK runtime (windows-latest)": _MAIBOT,
    "Build and install the complete Windows source suite": (
        "Build vendored frontends and backends, install into one folder",
        "Verify actual installed source products without account login",
        "Exercise installed LLBot manager and local plugins without QQ login",
        "Exercise private Git, FFmpeg, ffprobe and actual AstrBot media processing",
        "Exercise installed AstrBot Agent, generated credentials and Q-PET tools",
        "Exercise installed MaiBot Host, Planner and duplex Q-PET gateway",
        "Exercise actual Q-PET, MaiBot and AstrBot as one desktop chain",
        "Update a real installed generation and roll back while preserving private data",
        "Move the complete project, repair paths and run actual components again",
    ),
}
ALLOWED_SKIPS = {
    "check (ubuntu-latest)": "Windows PowerShell and managed process lifecycle",
    "check (windows-latest)": "Installer boundary checks",
}
_SHA = re.compile(r"[0-9a-f]{40}\Z")
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})\Z")
_LOG_LINE = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z) (.*)\Z")
_GIT_LOG = re.compile(
    r'\[command\](?:/[A-Za-z0-9_./-]+/git|"[A-Za-z]:\\[^"\r\n]+\\git\.exe") log -1 --format=%H\Z')


class Refused(Exception):
    """No current eligible target; do not write a status to a stale candidate."""


class CheckFailure(Exception):
    """A bound current target did not provide the required independent proof."""


class ApiFailure(Exception):
    """Transport or delivery error; never retry a possibly delivered write."""


def require(condition, code, error=Refused):
    if not condition:
        raise error(code)


def valid_sha(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def obj(value):
    return value if isinstance(value, dict) else {}


def same_repo(value, repo_id):
    value = obj(value)
    return value.get("full_name") == REPOSITORY and value.get("id") == repo_id


def timestamp(value):
    require(isinstance(value, str) and _TIMESTAMP.fullmatch(value), "checkout-time-missing", CheckFailure)
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    except ValueError:
        raise CheckFailure("checkout-time-invalid") from None
    return parsed


def checkout_sha(text, step):
    """Read only the first trusted checkout's bounded log section.

    API step timestamps have second precision while logs have fractional
    seconds. The next top-level Run header is an additional hard boundary,
    preventing candidate output later in that same second from being accepted.
    The entire checkout section must be present inside the bounded log prefix.
    """
    require(isinstance(text, str), "checkout-log-missing", CheckFailure)
    start = timestamp(step.get("started_at"))
    end = timestamp(step.get("completed_at")) + dt.timedelta(seconds=1)
    require(start < end and end - start <= dt.timedelta(minutes=20), "checkout-time-invalid", CheckFailure)
    parsed = []
    for raw in text.lstrip("\ufeff").splitlines():
        match = _LOG_LINE.fullmatch(raw)
        parsed.append((timestamp(match[1]), match[2]) if match else None)
    headers = [i for i, line in enumerate(parsed) if line and line[1].startswith("##[group]Run ")]
    require(len(headers) >= 2, "checkout-log-incomplete", CheckFailure)
    first, following = headers[:2]
    require(parsed[first][1] == "##[group]" + CHECKOUT_STEP, "checkout-not-first", CheckFailure)
    section = parsed[first:following]
    require(all(line and start <= line[0] < end for line in section), "checkout-log-outside-step", CheckFailure)
    commands = [i for i, line in enumerate(section) if _GIT_LOG.fullmatch(line[1])]
    require(len(commands) == 1, "checkout-sha-ambiguous", CheckFailure)
    index = commands[0]
    require(index + 1 < len(section) and valid_sha(section[index + 1][1]), "checkout-sha-invalid", CheckFailure)
    return section[index + 1][1]


@dataclass(frozen=True)
class Target:
    run_id: int
    attempt: int
    repository_id: int
    event: str
    head: str
    base: str
    tested: str
    tree: str | None
    pr_number: int | None
    workflow_id: int


def bind_target(api, event, trusted_sha):
    """Bind an immutable event to the current run, repository, main and PR."""
    require(valid_sha(trusted_sha), "trusted-sha-invalid")
    event = obj(event)
    require(event.get("action") == "completed", "event-not-completed")
    expected = obj(event.get("workflow_run"))
    require(positive_int(expected.get("id")) and positive_int(expected.get("run_attempt")), "event-run-invalid")
    repository = obj(api.get(PREFIX))
    repo_id = repository.get("id")
    require(repo_id == REPOSITORY_ID and same_repo(repository, repo_id)
            and repository.get("default_branch") == DEFAULT_BRANCH, "repository-identity-changed")
    require(same_repo(event.get("repository"), repo_id), "event-repository-mismatch")
    run = obj(api.get(f"{PREFIX}/actions/runs/{expected['id']}"))
    require(all(run.get(key) == expected.get(key) for key in (
        "id", "workflow_id", "run_attempt", "head_sha", "head_branch", "event",
        "path", "name", "status", "conclusion")), "run-event-or-attempt-changed")
    require(run.get("name") == WORKFLOW_NAME and run.get("path") == WORKFLOW_PATH,
            "untrusted-workflow-path")
    require(run.get("status") == "completed" and run.get("event") in ("push", "pull_request"),
            "unsupported-run-event")
    require(same_repo(run.get("repository"), repo_id) and same_repo(run.get("head_repository"), repo_id),
            "fork-or-run-repository-mismatch")
    require(valid_sha(run.get("head_sha")), "run-head-invalid")
    workflow = obj(api.get(f"{PREFIX}/actions/workflows/suite.yml"))
    require(positive_int(workflow.get("id")) and workflow.get("id") == run.get("workflow_id")
            and workflow.get("name") == WORKFLOW_NAME and workflow.get("path") == WORKFLOW_PATH
            and workflow.get("state") == "active", "workflow-identity-mismatch")
    ref = obj(api.get(f"{PREFIX}/git/ref/heads/main"))
    require(ref.get("ref") == "refs/heads/main" and obj(ref.get("object")).get("type") == "commit"
            and obj(ref.get("object")).get("sha") == trusted_sha, "trusted-main-moved")
    if run["event"] == "push":
        require(run.get("head_branch") == DEFAULT_BRANCH and run["head_sha"] == trusted_sha,
                "push-is-not-current-main")
        return Target(run["id"], run["run_attempt"], repo_id, "push", trusted_sha,
                      trusted_sha, trusted_sha, None, None, workflow["id"]), run

    associations = run.get("pull_requests")
    expected_associations = expected.get("pull_requests")
    require(isinstance(associations, list) and len(associations) == 1, "pr-association-ambiguous")
    number = obj(associations[0]).get("number")
    require(positive_int(number) and isinstance(expected_associations, list)
            and len(expected_associations) == 1 and obj(expected_associations[0]).get("number") == number,
            "pr-event-association-mismatch")
    pr = obj(api.get(f"{PREFIX}/pulls/{number}"))
    require(pr.get("number") == number and pr.get("state") == "open" and pr.get("merged") is False,
            "pr-no-longer-open")
    head, base = obj(pr.get("head")), obj(pr.get("base"))
    require(same_repo(head.get("repo"), repo_id) and same_repo(base.get("repo"), repo_id),
            "fork-pr-requires-independent-review")
    require(head.get("sha") == run["head_sha"] and head.get("ref") == run.get("head_branch"),
            "pr-head-moved")
    require(base.get("sha") == trusted_sha and base.get("ref") == DEFAULT_BRANCH, "pr-base-moved")
    merge = pr.get("merge_commit_sha")
    require(pr.get("mergeable") is True and valid_sha(merge), "pr-merge-unavailable")
    merge_ref = obj(api.get(f"{PREFIX}/git/ref/pull/{number}/merge"))
    require(merge_ref.get("ref") == f"refs/pull/{number}/merge"
            and obj(merge_ref.get("object")).get("type") == "commit"
            and obj(merge_ref.get("object")).get("sha") == merge, "pr-merge-ref-moved")
    commit = obj(api.get(f"{PREFIX}/git/commits/{merge}"))
    parents = commit.get("parents")
    tree = obj(commit.get("tree")).get("sha")
    require(commit.get("sha") == merge and valid_sha(tree) and isinstance(parents, list)
            and [obj(parent).get("sha") for parent in parents] == [trusted_sha, head["sha"]],
            "pr-merge-parent-mismatch")
    return Target(run["id"], run["run_attempt"], repo_id, "pull_request", head["sha"],
                  trusted_sha, merge, tree, number, workflow["id"]), run


def verify_workflow_blobs(api, target, trusted_blob):
    require(valid_sha(trusted_blob), "trusted-workflow-blob-invalid", CheckFailure)
    for sha in sorted({target.head, target.base, target.tested}):
        entry = obj(api.get(f"{PREFIX}/contents/{WORKFLOW_PATH}?ref={sha}"))
        size = entry.get("size")
        require(entry.get("type") == "file" and entry.get("path") == WORKFLOW_PATH
                and entry.get("sha") == trusted_blob and positive_int(size) and size <= 128 * 1024,
                "suite-workflow-not-trusted-main", CheckFailure)


def verify_jobs(api, target):
    response = obj(api.get(f"{PREFIX}/actions/runs/{target.run_id}/attempts/{target.attempt}/jobs?per_page=100&page=1"))
    jobs = response.get("jobs")
    require(response.get("total_count") == len(REQUIRED_JOBS) and isinstance(jobs, list)
            and len(jobs) == len(REQUIRED_JOBS), "required-jobs-incomplete", CheckFailure)
    require({obj(job).get("name") for job in jobs} == set(REQUIRED_JOBS), "required-job-names-mismatch", CheckFailure)
    job_ids = [obj(job).get("id") for job in jobs]
    require(all(positive_int(job_id) for job_id in job_ids) and len(set(job_ids)) == len(job_ids),
            "job-ids-invalid", CheckFailure)
    for job in jobs:
        require(job.get("run_id") == target.run_id and job.get("run_attempt") == target.attempt
                and job.get("head_sha") == target.head, "job-run-identity-mismatch", CheckFailure)
        require(job.get("status") == "completed" and job.get("conclusion") == "success",
                "required-job-not-successful", CheckFailure)
        steps = job.get("steps")
        require(isinstance(steps, list) and 2 < len(steps) <= 80
                and all(isinstance(step, dict) for step in steps), "job-steps-invalid", CheckFailure)
        names = [step.get("name") for step in steps]
        numbers = [step.get("number") for step in steps]
        require(all(isinstance(name, str) for name in names) and len(set(names)) == len(names)
                and all(positive_int(number) for number in numbers) and len(set(numbers)) == len(numbers),
                "job-steps-ambiguous", CheckFailure)
        ordered = sorted(steps, key=lambda step: step["number"])
        require(ordered[0]["name"] == "Set up job" and ordered[0]["number"] == 1
                and ordered[1]["name"] == CHECKOUT_STEP and ordered[1]["number"] == 2,
                "checkout-step-not-first", CheckFailure)
        require(set(REQUIRED_JOBS[job["name"]]).issubset(names), "required-step-missing", CheckFailure)
        for step in steps:
            allowed_skip = step["name"] == ALLOWED_SKIPS.get(job["name"])
            require(step.get("status") == "completed" and (
                step.get("conclusion") == "success" or allowed_skip and step.get("conclusion") == "skipped"),
                "required-step-not-successful", CheckFailure)
        tested = checkout_sha(api.log_prefix(job["id"]), ordered[1])
        require(tested == target.tested, "job-tested-another-commit", CheckFailure)
    return sorted(job_ids)


def attest(api, event, trusted_sha, trusted_blob, *, publish=False):
    """Return a bounded proof. Dry-run by default; all writes use a fresh target.

    A failed eligible run can invalidate an older success on the same head. An
    obsolete attempt, moved main/head, closed PR or fork receives no new status.
    There is deliberately no status retry after an unknown delivery result.
    """
    try:
        target, run = bind_target(api, event, trusted_sha)
    except Refused as error:
        return {"state": "refused", "reason": str(error)}
    state, reason, job_ids = "success", "all-required-checks-passed", []
    try:
        require(run.get("conclusion") == "success", "suite-run-not-successful", CheckFailure)
        verify_workflow_blobs(api, target, trusted_blob)
        job_ids = verify_jobs(api, target)
    except CheckFailure as error:
        state, reason = "failure", str(error)
    try:
        latest, _ = bind_target(api, event, trusted_sha)
        require(latest == target, "target-changed-before-status")
        # Rebinding also reads PR/merge objects. Reruns can start during those
        # reads, so put the final attempt check immediately before the write.
        current_run = obj(api.get(f"{PREFIX}/actions/runs/{target.run_id}"))
        require(all(current_run.get(key) == run.get(key) for key in (
            "id", "workflow_id", "run_attempt", "head_sha", "head_branch", "event",
            "path", "name", "status", "conclusion")), "run-changed-before-status")
    except Refused as error:
        return {"state": "refused", "reason": str(error)}
    result = {"state": state, "reason": reason, "runId": target.run_id,
              "runAttempt": target.attempt, "targetSha": target.head,
              "testedSha": target.tested, "testedTree": target.tree,
              "baseSha": target.base, "pullRequest": target.pr_number,
              "workflowBlob": trusted_blob, "jobIds": job_ids, "published": False}
    if publish:
        description = (f"5 trusted jobs; tested {target.tested[:12]} on {target.base[:12]}"
                       if state == "success" else f"Trusted suite proof failed: {reason}")
        api.post(f"{PREFIX}/statuses/{target.head}", {
            "state": state, "context": STATUS_CONTEXT, "description": description[:140],
            "target_url": f"https://github.com/{REPOSITORY}/actions/runs/{target.run_id}/attempts/{target.attempt}",
        })
        result["published"] = True
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, url):
        return None


class GitHubApi:
    def __init__(self, token):
        self.token = token
        self.opener = urllib.request.build_opener(_NoRedirect())

    def _request(self, method, path, payload=None):
        if not isinstance(path, str) or not (path == PREFIX or path.startswith(PREFIX + "/")):
            raise ApiFailure("API path outside fixed repository")
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "Q-PET-trusted-ci-attestation",
                   "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload, separators=(",", ":")).encode()
        return urllib.request.Request(API_ORIGIN + path, data=data, headers=headers, method=method)

    def _json(self, method, path, payload=None):
        try:
            with self.opener.open(self._request(method, path, payload), timeout=30) as response:
                raw = response.read(JSON_LIMIT + 1)
            if len(raw) > JSON_LIMIT:
                raise ApiFailure("GitHub response exceeded bound")
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ApiFailure("GitHub response is not an object")
            return value
        except urllib.error.HTTPError as error:
            raise ApiFailure(f"GitHub {method} HTTP {error.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            raise ApiFailure(f"GitHub {method} transport or JSON failure") from None

    def get(self, path):
        return self._json("GET", path)

    def post(self, path, payload):
        return self._json("POST", path, payload)

    def log_prefix(self, job_id):
        if not positive_int(job_id):
            raise ApiFailure("Invalid job identity")
        request = self._request("GET", f"{PREFIX}/actions/jobs/{job_id}/logs")
        try:
            try:
                response = self.opener.open(request, timeout=30)
            except urllib.error.HTTPError as redirect:
                if redirect.code != 302:
                    raise ApiFailure(f"GitHub log HTTP {redirect.code}") from None
                location = redirect.headers.get("Location", "")
                parts = urllib.parse.urlsplit(location)
                host = parts.hostname or ""
                allowed = host.endswith(".blob.core.windows.net") or host.endswith(".actions.githubusercontent.com")
                if not (parts.scheme == "https" and allowed and parts.port in (None, 443)
                        and parts.username is None and parts.password is None and not parts.fragment):
                    raise ApiFailure("GitHub log redirect host refused")
                # A fresh request deliberately omits Authorization. Never send
                # the repo token to storage, and never follow another redirect.
                download = urllib.request.Request(location, headers={"User-Agent": "Q-PET-trusted-ci-attestation"})
                response = self.opener.open(download, timeout=30)
            with response:
                return response.read(LOG_PREFIX_LIMIT).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as error:
            raise ApiFailure(f"GitHub log HTTP {error.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            raise ApiFailure("GitHub log transport failure") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", type=Path, default=os.environ.get("GITHUB_EVENT_PATH"))
    parser.add_argument("--trusted-sha", default=os.environ.get("QPET_TRUSTED_SHA"))
    parser.add_argument("--publish", action="store_true", help="Write the verified status (default: dry-run)")
    args = parser.parse_args(argv)
    try:
        require(os.environ.get("GITHUB_REPOSITORY") == REPOSITORY
                and os.environ.get("GITHUB_EVENT_NAME") == "workflow_run", "wrong-execution-context")
        require(args.event is not None and args.event.is_file()
                and args.event.stat().st_size <= JSON_LIMIT, "event-file-invalid")
        require(valid_sha(args.trusted_sha), "trusted-sha-invalid")
        root = Path(__file__).resolve().parents[2]
        # These commands inspect only our trusted checkout, never PR contents.
        sha = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], cwd=root, text=True).strip()
        require(sha == args.trusted_sha, "local-checkout-is-not-trusted-sha")
        blob = subprocess.check_output(["git", "rev-parse", "--verify", f"HEAD:{WORKFLOW_PATH}"], cwd=root, text=True).strip()
        event = json.loads(args.event.read_text(encoding="utf-8"))
        token = os.environ.get("GH_TOKEN", "")
        require(not args.publish or bool(token), "status-token-missing")
        result = attest(GitHubApi(token), event, sha, blob, publish=args.publish)
        print(json.dumps(result, sort_keys=True))
        return 1 if result["state"] == "failure" else 0
    except (Refused, ApiFailure) as error:
        print(json.dumps({"state": "refused", "reason": str(error)}))
        return 1
    except (OSError, ValueError, subprocess.CalledProcessError):
        print(json.dumps({"state": "refused", "reason": "trusted-local-input-invalid"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
