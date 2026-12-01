"""Publish upstream maintenance reports and merge only an exactly tested PR.

Source discovery and three-way import live in manage.py. This module does not
execute upstream code. Write credentials are used only in the publication and
finalization jobs, never passed to the reusable build/runtime test workflow.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

try:
    from tools.upstream import weekly_report
except ImportError:
    import weekly_report

SHA = re.compile(r"^[0-9a-f]{40}$")
REPOSITORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
COMPONENT_DIRECTORIES = ("llbot-core", "llbot-ntqq", "llbot-onebot11", "astrbot", "maibot", "maibot-onebot")
MARKER = "<!-- qpet-upstream-maintenance:v1 -->"
STATUS_REF = "refs/notes/qpet-upstream-status"
STATUS_PATH = "third_party/upstream-status.json"
LEGACY_STATUS_BRANCH = "automation/upstream-status"
MAIN_VALIDATION_JOB = "Run independent checks for merged main"
MAIN_VALIDATION_STEP = "Dispatch or locate the exact merged main suite run"


class WorkflowError(RuntimeError):
    pass


class GitHubRequestError(WorkflowError):
    def __init__(self, message: str, *, uncertain: bool = False, reason: str = "unknown"):
        super().__init__(message)
        self.uncertain = uncertain
        self.reason = reason


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Publication carries a repository write token. Redirect targets must
        # never receive that header, even if an API response supplies one.
        return None


def github_error_diagnostics(error: HTTPError) -> dict[str, str]:
    """Classify a bounded GitHub error without reflecting server-controlled text."""
    reason = "unknown"
    try:
        payload = error.read(16 * 1024)
        # A full buffer may be a truncated response. Do not parse or echo it.
        value = json.loads(payload) if len(payload) < 16 * 1024 else None
        message = value.get("message", "") if isinstance(value, dict) else ""
        message = message.casefold() if isinstance(message, str) else ""
        denied_scope = message.partition(" without ")[2]
        if (error.code == 403 and message.startswith("refusing to allow ") and "workflow" in message
                and "workflow" in denied_scope and ("permission" in denied_scope or "scope" in denied_scope)):
            reason = "workflow-write-restricted"
        elif error.code in (403, 422) and "github actions is not permitted to create or approve pull requests" in message:
            reason = "actions-pr-creation-disabled"
        elif error.code == 429 or (error.code == 403 and ("rate limit exceeded" in message or "secondary rate limit" in message)):
            reason = "rate-limited"
        elif error.code == 403 and message.startswith(("resource not accessible by integration",
                                                      "resource not accessible by personal access token")):
            reason = "integration-permission-denied"
        elif any(term in message for term in ("protected branch", "protected reference", "repository rule violations")):
            reason = "protected-reference"
        elif error.code in (409, 422) and any(term in message for term in (
                "not a fast forward", "reference already exists", "reference update failed")):
            reason = "reference-conflict"
    except (HTTPException, OSError, ValueError, TypeError, RecursionError):
        pass
    details = {"reason": reason}
    permission = r"(?:actions|administration|checks|contents|issues|metadata|pull_requests|statuses|workflows)=(?:read|write|none)"
    allowed_headers = {
        "X-Accepted-GitHub-Permissions": permission + r"(?:[,;] *" + permission + r")*",
        "X-GitHub-Request-Id": r"[0-9a-fA-F]{1,16}(?::[0-9a-fA-F]{1,16}){4}",
        "Retry-After": r"[0-9]{1,10}",
        "X-RateLimit-Remaining": r"[0-9]{1,10}",
        "X-RateLimit-Reset": r"[0-9]{1,10}",
    }
    for name, pattern in allowed_headers.items():
        value = error.headers.get(name) if error.headers is not None else None
        if (isinstance(value, str) and 0 < len(value) <= 256
                and all(32 <= ord(character) <= 126 for character in value)
                and re.fullmatch(pattern, value.strip())):
            details[name] = value.strip()
    return details


class GitHub:
    def __init__(self, repository: str, token: str):
        if not REPOSITORY.fullmatch(repository) or not token:
            raise WorkflowError("A valid repository and GitHub Actions token are required.")
        self.repository, self.token = repository, token
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(), NoRedirect())

    def request(self, method: str, path: str, body=None, *, missing=False):
        if not path.startswith("/") or ".." in path or "\r" in path or "\n" in path:
            raise WorkflowError("Invalid GitHub API path.")
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        request = Request("https://api.github.com/repos/" + self.repository + path, data=data, method=method,
                          headers={"Authorization": "Bearer " + self.token,
                                   "Accept": "application/vnd.github+json", "Content-Type": "application/json",
                                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Q-PET-upstream-maintenance"})
        try:
            with self.opener.open(request, timeout=45) as response:
                payload = response.read(8 * 1024 * 1024 + 1)
                if len(payload) > 8 * 1024 * 1024:
                    raise GitHubRequestError("GitHub API response exceeded the maintenance limit.", uncertain=True)
                return json.loads(payload) if payload else None
        except HTTPError as error:
            if missing and error.code == 404:
                return None
            # Only fixed reason names and validated public response metadata
            # are printable. Never reflect a response message, URL or token.
            diagnostic = github_error_diagnostics(error)
            details = json.dumps(diagnostic, sort_keys=True)
            raise GitHubRequestError(
                f"GitHub API returned HTTP {error.code} for {method} {path.split('?')[0]}. Diagnostics: {details}",
                uncertain=500 <= error.code <= 599, reason=diagnostic["reason"]) from None
        except (OSError, HTTPException, ValueError):
            raise GitHubRequestError(
                f"GitHub API did not confirm {method} {path.split('?')[0]} because the response could not be verified.",
                uncertain=True) from None


def git(directory: Path, *arguments: str, env=None) -> str:
    result = subprocess.run(["git", "-C", str(directory), *arguments], capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=180,
                            env=env, check=False)
    if result.returncode:
        raise WorkflowError("Git maintenance step failed: " + " ".join(arguments[:2]) +
                            "; " + result.stderr[-1500:])
    return result.stdout.strip()


def policy_at(root: Path) -> dict:
    policy = json.loads((root / "deploy/upstream-policy.json").read_text("utf-8-sig"))
    if policy.get("schemaVersion") != 1 or not REPOSITORY.fullmatch(policy.get("repository", "")):
        raise WorkflowError("Unsupported upstream policy.")
    expected = os.environ.get("GITHUB_REPOSITORY")
    if expected and policy["repository"] != expected:
        raise WorkflowError("Set upstream-policy.json repository to this fork before enabling its maintenance.")
    return policy


def output(**values) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        print(json.dumps(values, ensure_ascii=False))
        return
    with open(path, "a", encoding="utf-8", newline="\n") as stream:
        for name, value in values.items():
            text = str(value).lower() if isinstance(value, bool) else str(value)
            if not re.fullmatch(r"[a-z_]+", name) or "\n" in text or "\r" in text:
                raise WorkflowError("Unsafe workflow output.")
            stream.write(name + "=" + text + "\n")


def allowed_source_change(name: str) -> bool:
    if "\\" in name or ".." in name.split("/") or name.startswith("/"):
        return False
    if any(name.startswith("vendor/" + directory + "/") for directory in COMPONENT_DIRECTORIES):
        return not any(part in {".git", ".runtime", "node_modules", ".venv"} for part in name.split("/"))
    return name in {"deploy/components.lock.json", "third_party/UPSTREAMS.md",
                    "third_party/upstream-status.json", "third_party/upstream-snapshots.json",
                    "third_party/licenses/MaiBot-OneBot-manifest.json", "SHA256SUMS.txt"}


def load_report(path: Path) -> dict:
    if path.stat().st_size > 1024 * 1024:
        raise WorkflowError("Upstream report is too large.")
    value = json.loads(path.read_text("utf-8"))
    if value.get("schemaVersion") != 1 or not isinstance(value.get("lastAttempt"), dict):
        raise WorkflowError("Upstream report format is invalid.")
    return value


def save_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def status_ref(policy: dict) -> str:
    # Reports have one fixed non-branch destination. An older policy may still
    # carry statusBranch, but that field is accepted only as a read fallback.
    if (policy.get("statusRef", STATUS_REF) != STATUS_REF or policy.get("reportPath", STATUS_PATH) != STATUS_PATH
            or policy.get("statusBranch", LEGACY_STATUS_BRANCH) != LEGACY_STATUS_BRANCH):
        raise WorkflowError("Upstream reports must use the fixed Q-PET notes reference and report path.")
    return STATUS_REF


def legacy_report_ref(api: GitHub, policy: dict) -> dict | None:
    status_ref(policy)
    reference = "refs/heads/" + LEGACY_STATUS_BRANCH
    value = api.request("GET", "/git/ref/heads/" + LEGACY_STATUS_BRANCH, missing=True)
    if value is not None and (not isinstance(value, dict) or value.get("ref") != reference
            or value.get("object", {}).get("type") != "commit" or not SHA.fullmatch(value.get("object", {}).get("sha", ""))):
        raise WorkflowError("The legacy upstream report branch has an invalid commit identity.")
    return value


def decode_report(remote) -> dict:
    if not isinstance(remote, dict) or remote.get("encoding") != "base64" or not isinstance(remote.get("content"), str):
        raise WorkflowError("The upstream report content is invalid.")
    payload = base64.b64decode(remote["content"], validate=False)
    if len(payload) > 1024 * 1024:
        raise WorkflowError("Upstream report is too large.")
    value = json.loads(payload)
    if not isinstance(value, dict) or value.get("schemaVersion") != 1 or not isinstance(value.get("lastAttempt"), dict):
        raise WorkflowError("Upstream report format is invalid.")
    return value


def report_at(api: GitHub, policy: dict) -> dict | None:
    reference = status_ref(policy)
    ref = api.request("GET", "/git/ref/" + reference[5:], missing=True)
    if ref is not None:
        identity = ref.get("object", {})
        if (ref.get("ref") != reference or identity.get("type") != "commit"
                or not SHA.fullmatch(identity.get("sha", ""))):
            raise WorkflowError("The upstream report notes reference has an invalid commit identity.")
        remote = api.request("GET", "/contents/" + STATUS_PATH + "?ref=" + identity["sha"])
    else:
        legacy = legacy_report_ref(api, policy)
        if legacy is None:
            return None
        remote = api.request("GET", "/contents/" + STATUS_PATH + "?ref=" + legacy["object"]["sha"])
    return decode_report(remote)


def restore_report(api: GitHub, policy: dict, path: Path) -> None:
    value = report_at(api, policy)
    if value is not None:
        save_report(path, value)


def report_main_sha(api: GitHub) -> str:
    reference = api.request("GET", "/git/ref/heads/main")
    identity = reference.get("object") if isinstance(reference, dict) else None
    if (not isinstance(reference, dict) or reference.get("ref") != "refs/heads/main"
            or not isinstance(identity, dict) or identity.get("type") != "commit"
            or not isinstance(identity.get("sha"), str) or not SHA.fullmatch(identity["sha"])):
        raise WorkflowError("The main reference has an invalid commit identity.")
    return identity["sha"]


def publish_report(api: GitHub, policy: dict, report: dict, *, expected_legacy: str | None = None) -> str:
    """Overlay report data on verified main while retaining the notes history."""
    reference = status_ref(policy)
    if policy.get("defaultBranch", "main") != "main":
        raise WorkflowError("Upstream report snapshots must use the fixed main branch.")
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if len(payload.encode("utf-8")) > 1024 * 1024 or report.get("schemaVersion") != 1 or not isinstance(report.get("lastAttempt"), dict):
        raise WorkflowError("Upstream report format or size is invalid.")
    weekly = report.get("weekly")
    if weekly is not None:
        weekly_report.validate(weekly)
        weekly_report.validate_notification_state(weekly, report.get("weeklyNotification"))
        weekly_report.validate_source_notification_state(weekly, report.get("weeklySourceNotification"))
    previous_tree = None
    old = api.request("GET", "/git/ref/" + reference[5:], missing=True)
    parents = []
    if old is not None:
        if expected_legacy is not None:
            raise WorkflowError("Another writer already created the report notes; migration was not retried.")
        identity = old.get("object") if isinstance(old, dict) else None
        if (not isinstance(old, dict) or old.get("ref") != reference or not isinstance(identity, dict)
                or identity.get("type") != "commit" or not isinstance(identity.get("sha"), str)
                or not SHA.fullmatch(identity["sha"])):
            raise WorkflowError("The previous upstream report has an invalid commit identity.")
        parents = [identity["sha"]]
    else:
        legacy = legacy_report_ref(api, policy)
        if legacy is not None:
            parents = [legacy["object"]["sha"]]
        if expected_legacy is not None and parents != [expected_legacy]:
            raise WorkflowError("The legacy report branch changed during migration; it was retained.")
    if parents:
        parent = api.request("GET", "/git/commits/" + parents[0])
        if (not isinstance(parent, dict) or parent.get("sha") != parents[0]
                or not isinstance(parent.get("tree"), dict)
                or not isinstance(parent["tree"].get("sha"), str)
                or not SHA.fullmatch(parent["tree"]["sha"])):
            raise WorkflowError("The previous upstream report has an invalid tree identity.")
        previous_tree = parent["tree"]["sha"]
    main = report_main_sha(api)
    source = api.request("GET", "/git/commits/" + main)
    if (not isinstance(source, dict) or source.get("sha") != main
            or not isinstance(source.get("tree"), dict)
            or not isinstance(source["tree"].get("sha"), str) or not SHA.fullmatch(source["tree"]["sha"])):
        raise WorkflowError("The main commit has an invalid tree identity.")
    base_tree = source["tree"]["sha"]
    # Carry forward only bounded, regular, generated weekly Markdown blobs.
    # Source/workflow files always come from current trusted main, never from
    # the historical notes tree. Preserve history even if this attempt failed
    # before a new weekly report could be generated.
    history = weekly_report.history_entries(api, previous_tree)
    blob = api.request("POST", "/git/blobs", {"content": payload, "encoding": "utf-8"})
    if not SHA.fullmatch(blob.get("sha", "")):
        raise WorkflowError("GitHub did not confirm the report blob.")
    # Only the report differs from this trusted main snapshot. Inheriting the
    # historical notes tree would also republish obsolete workflow blobs after
    # their former branches are deleted. Main is a tree source, never a parent
    # or write destination; the sole previous notes/legacy parent keeps history.
    entries = [{"path": STATUS_PATH, "mode": "100644", "type": "blob", "sha": blob["sha"]}]
    if weekly is not None:
        path = weekly_report.report_path(weekly["week"])
        markdown = api.request("POST", "/git/blobs", {"content": weekly_report.render(weekly), "encoding": "utf-8"})
        if not isinstance(markdown, dict) or not SHA.fullmatch(markdown.get("sha", "")):
            raise WorkflowError("GitHub did not confirm the weekly Markdown blob.")
        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": markdown["sha"]})
        history = [entry for entry in history if entry["path"] != path]
    tree_body = {"base_tree": base_tree, "tree": entries + history}
    tree = api.request("POST", "/git/trees", tree_body)
    if not SHA.fullmatch(tree.get("sha", "")):
        raise WorkflowError("GitHub did not confirm the report tree.")
    committed = api.request("POST", "/git/commits", {"message": "Record Q-PET upstream maintenance result",
        "tree": tree["sha"], "parents": parents})
    head = committed.get("sha", "")
    if (not SHA.fullmatch(head) or committed.get("tree", {}).get("sha") != tree["sha"]
            or [parent.get("sha") for parent in committed.get("parents", [])] != parents):
        raise WorkflowError("GitHub did not confirm the report commit identity.")
    if report_main_sha(api) != main:
        raise WorkflowError("The main branch changed during report publication; no reference was updated.")
    if old is None:
        updated = api.request("POST", "/git/refs", {"ref": reference, "sha": head})
    else:
        # Sibling writers cannot overwrite each other: only a child of the
        # observed notes commit may advance this reference. Never force/retry.
        updated = api.request("PATCH", "/git/refs/" + reference[5:], {"sha": head, "force": False})
    if updated.get("ref") != reference or updated.get("object", {}).get("sha") != head:
        raise WorkflowError("GitHub did not confirm the upstream report reference update.")
    output(report_commit=head)
    return head


def publish_summary(api: GitHub, policy: dict, report: dict) -> str:
    commit = publish_report(api, policy, report)
    weekly = report.get("weekly")
    if weekly is None:
        return ""
    report_url = "https://github.com/" + api.repository + "/blob/" + commit + "/" + weekly_report.report_path(weekly["week"])
    return " Weekly rules report: " + report_url + ". Conditional notification is handled by the separate least-privilege job."


def migrate_legacy_report(api: GitHub, policy: dict, expected_head: str) -> str:
    """Preserve the legacy report and its complete history before any cleanup."""
    status_ref(policy)
    if not SHA.fullmatch(expected_head):
        raise WorkflowError("Report migration requires an exact legacy branch commit.")
    legacy = legacy_report_ref(api, policy)
    if legacy is None or legacy["object"]["sha"] != expected_head:
        raise WorkflowError("The legacy report branch changed before migration; it was retained.")
    remote = api.request("GET", "/contents/" + STATUS_PATH + "?ref=" + expected_head)
    return publish_report(api, policy, decode_report(remote), expected_legacy=expected_head)


def update_stage_report(api: GitHub, policy: dict, number: int, head: str, **changes) -> None:
    report = report_at(api, policy)
    if report is None:
        return
    stage = report.get("stage", {})
    if stage.get("prNumber") != number or stage.get("candidateCommit") != head:
        return
    stage.update(changes)
    stage["completedAt"] = dt.datetime.now(dt.timezone.utc).isoformat()
    publish_report(api, policy, report)


def summary(report: dict, extra: str = "") -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    attempt = report.get("lastAttempt", {})
    lines = ["## Q-PET upstream maintenance", "", "Last attempt: **" + str(attempt.get("status", "unknown")) + "**", ""]
    if attempt.get("error"):
        lines += [str(attempt["error"])[:2000].replace("<", "&lt;"), ""]
    lines += ["| Component | Current | Candidate | Result |", "| --- | --- | --- | --- |"]
    for item in report.get("lastSuccess", {}).get("components", []):
        values = [str(item.get(name, "—")).replace("|", "\\|").replace("\n", " ")
                  for name in ("id", "currentVersion", "candidateVersion", "status")]
        lines.append("| " + " | ".join(values) + " |")
    lines += ["", extra]
    with open(target, "a", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")


def prepare(root: Path, report_path: Path, worktree: Path, mode: str) -> int:
    policy = policy_at(root)
    base = git(root, "rev-parse", "HEAD")
    if not SHA.fullmatch(base):
        raise WorkflowError("Invalid base commit.")
    output(base_sha=base, ready=False, policy_auto_merge=bool(policy.get("autoMerge")))
    if not policy.get("enabled"):
        save_report(report_path, {"schemaVersion": 1, "lastAttempt": {
            "at": dt.datetime.now(dt.timezone.utc).isoformat(), "status": "disabled"}})
        return 0
    token = os.environ.get("GH_TOKEN")
    if token:
        restore_report(GitHub(policy["repository"], token), policy, report_path)
    command = [sys.executable, str(root / "tools/upstream/manage.py"), "check", "--repo", str(root), "--report", str(report_path)]
    result = subprocess.run(command, check=False)
    if result.returncode:
        report = load_report(report_path) if report_path.is_file() else {"schemaVersion": 1}
        if report.get("lastAttempt", {}).get("status") not in {"failed", "blocked"}:
            report["lastAttempt"] = {"at": dt.datetime.now(dt.timezone.utc).isoformat(), "status": "failed",
                                     "error": "The upstream checker stopped before completing a fresh result."}
        report.pop("stage", None)
        save_report(report_path, report)
        return result.returncode
    report = load_report(report_path)
    available = [item for item in report.get("lastSuccess", {}).get("components", []) if item.get("status") == "available"]
    if mode == "check" or not available:
        summary(report, "Read-only check; no source update was installed or merged.")
        return 0
    branch = "automation/upstream-" + base[:12] + "-" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S")
    result = subprocess.run([sys.executable, str(root / "tools/upstream/manage.py"), "apply", "--repo", str(root),
                             "--report", str(report_path), "--worktree", str(worktree), "--branch", branch], check=False)
    if result.returncode:
        return result.returncode
    report = load_report(report_path)
    if report.get("stage", {}).get("status") == "ready":
        output(ready=True, branch=branch)
    return 0


def record_publication_failure(api: GitHub, policy: dict, report_path: Path, report: dict,
                               error: Exception) -> None:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    # Only GitHub.request's fixed diagnostics are suitable for the public report.
    # Other exceptions can include runner paths or command output.
    detail = str(error)
    if not isinstance(error, WorkflowError) or not detail.startswith(("GitHub API returned HTTP ", "GitHub API did not confirm ")):
        detail = "Candidate publication did not complete. See the workflow log for the failed step."
    report["lastAttempt"] = {"at": now, "status": "failed", "error": detail}
    report["stage"].update({"status": "failed", "completedAt": now})
    stage = report["stage"]
    extra = (f"Candidate branch: `{stage['branch']}`. Candidate: `{stage['candidateCommit']}`. "
             "This run did not start validation or merging. The candidate branch may already exist.")
    if isinstance(error, GitHubRequestError) and error.reason == "actions-pr-creation-disabled":
        extra += (" GitHub explicitly denied Actions-created pull requests. Check Settings → Actions → General → "
                  "Workflow permissions, or use check-only mode. No setting was changed.")
    # Every destination is independent, and a secondary reporting failure must
    # never replace the publication error that stopped the validation gate.
    for destination, action in (
            ("the local report", lambda: save_report(report_path, report)),
            ("the job summary", lambda: summary(report, extra)),
            ("the report notes reference", lambda: publish_report(api, policy, report))):
        try:
            action()
        except Exception:
            print("Could not record the publication failure in " + destination + "; the original failure is retained.", file=sys.stderr)


def create_candidate_pr(api: GitHub, *, branch: str, default_branch: str, base: str,
                        candidate: str, tree: str, body: str) -> dict:
    try:
        pr = api.request("POST", "/pulls", {"title": "Update compatible upstream sources", "head": branch,
                                           "base": default_branch, "body": body})
        if not isinstance(pr, dict) or type(pr.get("number")) is not int or pr["number"] < 1:
            raise GitHubRequestError("GitHub did not confirm POST /pulls with a valid candidate PR number.", uncertain=True)
    except GitHubRequestError as error:
        if not error.uncertain:
            raise
        # A dropped or unparseable acknowledgement can still mean GitHub
        # created the PR. Never retry the write or adopt an unverified PR.
        query = urlencode({"state": "open", "head": api.repository.split("/")[0] + ":" + branch,
                           "base": default_branch, "per_page": 2})
        try:
            matches = api.request("GET", "/pulls?" + query)
            if not isinstance(matches, list) or len(matches) != 1:
                raise WorkflowError("No unique candidate PR was observed.")
            pr = matches[0]
            current_main = api.request("GET", "/git/ref/heads/" + default_branch)["object"]["sha"]
            actual_tree = api.request("GET", "/git/commits/" + candidate)["tree"]["sha"]
            verify_candidate_identity(pr, current_main, base=base, head=candidate, tree=tree,
                                      actual_tree=actual_tree, repository=api.repository, default_branch=default_branch)
            if pr["head"]["ref"] != branch:
                raise WorkflowError("The observed PR points to a different branch.")
        except (WorkflowError, KeyError, TypeError, AttributeError, ValueError):
            raise error from None
    number = pr.get("number") if isinstance(pr, dict) else None
    if type(number) is not int or number < 1:
        raise WorkflowError("GitHub did not return a valid candidate PR number.")
    return {"number": number, "html_url": f"https://github.com/{api.repository}/pull/{number}"}


def publish(root: Path, report_path: Path, worktree: Path) -> None:
    policy = policy_at(root)
    api = GitHub(policy["repository"], os.environ.get("GH_TOKEN", ""))
    report = load_report(report_path)
    stage = report.get("stage", {})
    if stage.get("status") != "ready" or report["lastAttempt"].get("status") not in {"ok", "success"}:
        notification = publish_summary(api, policy, report)
        summary(report, "No candidate PR was published. Existing source remains unchanged." + notification)
        output(candidate_sha="", pr_number="")
        return
    base, branch = stage.get("baseCommit", ""), stage.get("branch", "")
    if not SHA.fullmatch(base) or not re.fullmatch(r"automation/upstream-[a-z0-9-]+", branch):
        raise WorkflowError("Candidate provenance is invalid.")
    if git(worktree, "rev-parse", "HEAD") != base or git(worktree, "branch", "--show-current") != branch:
        raise WorkflowError("The prepared worktree no longer matches its report.")
    if api.request("GET", "/git/ref/heads/" + policy["defaultBranch"])["object"]["sha"] != base:
        raise WorkflowError("The default branch changed during preparation; rerun the update from its new head.")
    # NUL-delimited output preserves Chinese paths without Git C-quoting.
    # Inspect the index independently: a restored worktree can hide an already
    # staged change from a HEAD-to-worktree diff.
    changed = [name for name in git(worktree, "diff", "--name-only", "-z", "HEAD", "--").split("\0") if name]
    changed += [name for name in git(worktree, "diff", "--cached", "--name-only", "-z", "--").split("\0") if name]
    changed += [name for name in git(worktree, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if name]
    if not changed or any(not allowed_source_change(name) for name in changed):
        raise WorkflowError("The candidate includes files outside vendored sources and provenance records.")
    # Import already staged deletions. Re-adding those exact paths fails because
    # they no longer exist in either the index or the worktree. Stage only the
    # outstanding worktree changes; keep the verified staged snapshot intact.
    pending = [name for name in git(worktree, "diff", "--name-only", "-z", "--").split("\0") if name]
    pending += [name for name in git(worktree, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if name]
    if pending:
        git(worktree, "--literal-pathspecs", "add", "--all", "--", *sorted(set(pending)))
    staged = [name for name in git(worktree, "diff", "--cached", "--name-only", "-z", "--").split("\0") if name]
    if not staged or any(not allowed_source_change(name) for name in staged):
        raise WorkflowError("The staged candidate includes files outside the allowed source update scope.")
    subprocess.run([sys.executable, str(worktree / "tools/file-checksums.py"), "--write"], cwd=worktree, check=True)
    git(worktree, "add", "--", "SHA256SUMS.txt")
    # Preserve verified upstream bytes, including upstream whitespace style.
    # Apply our formatting gate to the integration metadata we generate.
    git(worktree, "diff", "--cached", "--check", "--", "deploy/components.lock.json",
        "third_party/UPSTREAMS.md", "third_party/upstream-status.json", "third_party/upstream-snapshots.json",
        "third_party/licenses/MaiBot-OneBot-manifest.json", "SHA256SUMS.txt")
    git(worktree, "-c", "user.name=Q-PET upstream maintenance", "-c",
        "user.email=41898282+github-actions[bot]@users.noreply.github.com", "commit", "-m", "Update pinned upstream sources with Q-PET integration patches")
    candidate, tree = git(worktree, "rev-parse", "HEAD"), git(worktree, "rev-parse", "HEAD^{tree}")
    # Retain the exact candidate even when its push or PR creation is rejected.
    report["stage"].update({"candidateCommit": candidate, "candidateTree": tree})
    save_report(report_path, report)
    environment = os.environ.copy()
    auth = base64.b64encode(("x-access-token:" + api.token).encode()).decode()
    environment.update({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "2",
                        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader", "GIT_CONFIG_VALUE_0": "AUTHORIZATION: basic " + auth,
                        "GIT_CONFIG_KEY_1": "credential.helper", "GIT_CONFIG_VALUE_1": ""})
    body = MARKER + "\n\n## Upstream source update\n\n"
    body += "Pinned stable upstream sources were three-way merged with the current Q-PET vendor tree. Local integration changes are preserved; conflicts and contract/license changes stop the import.\n\n"
    body += f"Base: `{base}`\nCandidate: `{candidate}`\n\n"
    body += "The weekly workflow will validate this exact commit using the complete Windows/Linux, actual runtime and full source-install gates before merging. Runtime credentials and chat data are excluded.\n"
    try:
        git(worktree, "push", "https://github.com/" + policy["repository"] + ".git", "HEAD:refs/heads/" + branch, env=environment)
        pr = create_candidate_pr(api, branch=branch, default_branch=policy["defaultBranch"], base=base,
                                 candidate=candidate, tree=tree, body=body)
        report["stage"].update({"prNumber": pr["number"], "prUrl": pr["html_url"], "status": "testing"})
        save_report(report_path, report)
        notification = publish_summary(api, policy, report)
    except (OSError, ValueError, WorkflowError, weekly_report.EvidenceError, subprocess.SubprocessError) as error:
        record_publication_failure(api, policy, report_path, report, error)
        raise
    summary(report, "Candidate PR: " + pr["html_url"] + ". Installation has not changed." + notification)
    output(candidate_sha=candidate, candidate_tree=tree, base_sha=base, pr_number=pr["number"])


def verify_candidate_identity(pr: dict, current_main: str, *, base: str, head: str, tree: str,
                              actual_tree: str, repository: str, default_branch: str) -> None:
    if not all(SHA.fullmatch(item) for item in (base, head, tree, actual_tree, current_main)):
        raise WorkflowError("Invalid validation identity.")
    if (pr.get("base", {}).get("ref") != default_branch or
            pr.get("base", {}).get("repo", {}).get("full_name") != repository or
            pr.get("head", {}).get("repo", {}).get("full_name") != repository or
            not re.fullmatch(r"automation/upstream-[a-z0-9-]+", pr.get("head", {}).get("ref", ""))):
        raise WorkflowError("The PR does not belong to the expected maintenance repository and branches.")
    if current_main != base or pr.get("base", {}).get("sha") != base:
        raise WorkflowError("The base branch changed after validation; the PR remains open for a fresh run.")
    if pr.get("head", {}).get("sha") != head or actual_tree != tree:
        raise WorkflowError("The PR content changed after validation.")
    if pr.get("state") != "open" or pr.get("draft") or MARKER not in (pr.get("body") or ""):
        raise WorkflowError("This is not an open Q-PET maintenance candidate.")


def eligible_for_merge(pr: dict, current_main: str, *, base: str, head: str, tree: str,
                       actual_tree: str, validation: str, repository: str = "48ytw4q7zg-sudo/Q-PET",
                       default_branch: str = "main") -> None:
    if validation != "success":
        raise WorkflowError("Full reusable validation did not succeed.")
    verify_candidate_identity(pr, current_main, base=base, head=head, tree=tree, actual_tree=actual_tree,
                              repository=repository, default_branch=default_branch)


def finalize(root: Path, number: int, head: str, base: str, tree: str, validation: str, auto_merge: bool) -> None:
    policy = policy_at(root)
    api = GitHub(policy["repository"], os.environ.get("GH_TOKEN", ""))
    pr = api.request("GET", f"/pulls/{number}")
    main = api.request("GET", "/git/ref/heads/" + policy["defaultBranch"])["object"]["sha"]
    actual_tree = api.request("GET", "/git/commits/" + head)["tree"]["sha"]
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not re.fullmatch(r"[0-9]+", run_id) or validation not in {"success", "failure", "cancelled", "skipped"}:
        raise WorkflowError("The workflow run identity or validation result is invalid.")
    # Identity is required before posting any success proof, even if the user
    # chose review-only mode. A changed PR cannot borrow another commit's CI.
    try:
        verify_candidate_identity(pr, main, base=base, head=head, tree=tree, actual_tree=actual_tree,
                                  repository=policy["repository"], default_branch=policy["defaultBranch"])
    except WorkflowError as error:
        update_stage_report(api, policy, number, head, status="identity_changed", validation=validation, error=str(error))
        raise
    run_url = "https://github.com/" + policy["repository"] + "/actions/runs/" + run_id
    note = "\n\n## Full integration validation\n\nResult: **" + validation + "**. " + run_url + "\n"
    api.request("PATCH", f"/pulls/{number}", {"body": (pr.get("body") or "") + note})
    status = {"state": "success" if validation == "success" else "failure",
              "context": "qpet/upstream-integration", "target_url": run_url,
              "description": "Full source-install and cooperative runtime validation: " + validation}
    api.request("POST", "/statuses/" + head, status)
    if not auto_merge or not policy.get("autoMerge"):
        update_stage_report(api, policy, number, head,
                            status="awaiting_review" if validation == "success" else "validation_failed", validation=validation)
        print("Automatic merge is disabled; the candidate and its validation result remain available for review.")
        return
    try:
        eligible_for_merge(pr, main, base=base, head=head, tree=tree, actual_tree=actual_tree, validation=validation,
                           repository=policy["repository"], default_branch=policy["defaultBranch"])
    except WorkflowError as error:
        update_stage_report(api, policy, number, head, status="validation_failed", validation=validation, error=str(error))
        raise
    # Build an ordinary no-ff merge with the exact tested tree. A non-forced
    # ref update is atomic in Git: if main advances outside these ancestors,
    # GitHub rejects the update instead of silently merging untested changes.
    # Repository protections still apply; no force or administrator fallback
    # is attempted when the ref update is denied.
    merged = api.request("POST", "/git/commits", {
        "message": f"Merge pull request #{number} from {policy['repository'].split('/')[0]}/{pr['head']['ref']}\n\nUpdate verified upstream sources",
        "tree": tree, "parents": [base, head]})
    merged_sha = merged.get("sha", "")
    if (not SHA.fullmatch(merged_sha) or merged.get("tree", {}).get("sha") != tree or
            [parent.get("sha") for parent in merged.get("parents", [])] != [base, head]):
        raise WorkflowError("The proposed merge does not contain the exact validated tree and parents.")
    api.request("POST", "/statuses/" + merged_sha, status)
    try:
        result = api.request("PATCH", "/git/refs/heads/" + policy["defaultBranch"],
                             {"sha": merged_sha, "force": False})
        if result.get("object", {}).get("sha") != merged_sha:
            raise WorkflowError("GitHub did not confirm the exact merge ref update.")
    except WorkflowError as error:
        # A failed acknowledgement is not evidence that the write failed.
        # Resolve the exact ref before reporting a block; never retry the write.
        observed = api.request("GET", "/git/ref/heads/" + policy["defaultBranch"])["object"]["sha"]
        if observed != merged_sha:
            update_stage_report(api, policy, number, head, status="merge_blocked", validation=validation, error=str(error))
            raise
    # Preserve the confirmed main identity before secondary PR/report writes.
    # GITHUB_TOKEN ref updates do not trigger push CI, so a separate job must
    # dispatch the complete main suite even if those later writes fail.
    output(main_commit=merged_sha)
    # GitHub also closes PRs merged through an ordinary Git merge. Its PR
    # index can lag the ref, so describe an unconfirmed PR separately while
    # preserving the fact that the exact tested tree already reached main.
    confirmed = False
    for attempt in range(4):
        if attempt:
            time.sleep(1)
        current_pr = api.request("GET", f"/pulls/{number}")
        if current_pr.get("merged") and current_pr.get("merge_commit_sha") == merged_sha:
            confirmed = True
            break
    cleanup_result = None
    if policy.get("cleanupMergedBranches") is True:
        cleanup_result = {"status": "awaiting_pr_confirmation"}
        if confirmed:
            # Publishing a tested merge never authorizes branch deletion.
            # The separately run cleanup workflow produces an exact archive
            # and confirmation plan for the maintainer.
            cleanup_result = {"status": "awaiting_manual_archive_and_confirmation",
                              "name": pr["head"]["ref"], "sha": head, "mainCommit": merged_sha}
    changes = {"status": "merged" if confirmed else "main_updated_pending_pr", "validation": validation,
               "mergeCommit": merged_sha}
    if cleanup_result is not None:
        changes["branchCleanup"] = cleanup_result
    update_stage_report(api, policy, number, head, **changes)
    print(json.dumps({"mainUpdated": True, "merged": confirmed, "commit": merged_sha, "pr": number}))


def exact_main_suite_run(api: GitHub, commit: str, workflow_id: int) -> dict | None:
    values = api.request("GET", f"/actions/workflows/{workflow_id}/runs?branch=main&head_sha={commit}&per_page=100")
    rows = values.get("workflow_runs") if isinstance(values, dict) else None
    total = values.get("total_count") if isinstance(values, dict) else None
    if (not isinstance(rows, list) or type(total) is not int or total != len(rows) or not 0 <= total < 100):
        raise WorkflowError("The exact-main suite run inventory is incomplete; no duplicate dispatch was attempted.")
    eligible = []
    for run in rows:
        if (not isinstance(run, dict) or type(run.get("id")) is not int or run["id"] < 1
                or run.get("workflow_id") != workflow_id or run.get("path") != ".github/workflows/suite.yml"
                or run.get("repository", {}).get("full_name") != api.repository
                or run.get("head_repository", {}).get("full_name") != api.repository
                or run.get("head_sha") != commit or run.get("head_branch") != "main"):
            raise WorkflowError("The observed suite run does not match the merged main source identity.")
        if run.get("event") not in {"push", "workflow_dispatch"}:
            continue
        if (run.get("status") not in {"queued", "in_progress", "completed", "waiting", "pending", "requested"}
                or run.get("conclusion") not in {None, "success", "failure", "cancelled", "timed_out", "action_required",
                                                 "neutral", "skipped", "stale", "startup_failure"}):
            raise WorkflowError("The observed suite run state could not be verified.")
        eligible.append(run)
    return max(eligible, key=lambda item: item["id"]) if eligible else None


def previous_main_dispatch_started(api: GitHub) -> bool:
    run_id, attempt = os.environ.get("GITHUB_RUN_ID", ""), os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    if not re.fullmatch(r"[1-9][0-9]*", run_id) or not re.fullmatch(r"[1-9][0-9]*", attempt) or int(attempt) > 10:
        raise WorkflowError("The dispatch attempt identity is invalid or exceeds its safe readback limit.")
    # A rerun must not POST again after a lost acknowledgement or process exit.
    # Previous job steps are durable evidence that the dispatcher may have run;
    # if its suite run is not visible yet, preserve uncertainty instead of retrying.
    for prior in range(int(attempt) - 1, 0, -1):
        value = api.request("GET", f"/actions/runs/{run_id}/attempts/{prior}/jobs?per_page=100")
        jobs = value.get("jobs") if isinstance(value, dict) else None
        total = value.get("total_count") if isinstance(value, dict) else None
        if not isinstance(jobs, list) or type(total) is not int or total != len(jobs) or not 0 <= total < 100:
            raise WorkflowError("The previous dispatcher job inventory is incomplete; no dispatch was retried.")
        for job in jobs:
            if not isinstance(job, dict):
                raise WorkflowError("The previous dispatcher job identity is invalid.")
            if job.get("name") != MAIN_VALIDATION_JOB:
                continue
            if not isinstance(job.get("steps"), list):
                raise WorkflowError("The previous dispatcher steps could not be verified.")
            if any(isinstance(step, dict) and step.get("name") == MAIN_VALIDATION_STEP
                   and step.get("status") in {"in_progress", "completed"} and step.get("conclusion") != "skipped"
                   for step in job["steps"]):
                return True
    return False


def dispatch_main_validation(root: Path, commit: str) -> dict:
    policy = policy_at(root)
    if policy.get("defaultBranch") != "main" or not SHA.fullmatch(commit):
        raise WorkflowError("Independent suite validation requires the exact merged main commit.")
    api = GitHub(policy["repository"], os.environ.get("GH_TOKEN", ""))

    def unchanged_main():
        if report_main_sha(api) != commit:
            raise WorkflowError("Main changed before independent suite validation was confirmed; no other commit was claimed.")

    def result(dispatch, run=None):
        return {"commit": commit, "dispatch": dispatch,
                "runId": run["id"] if run else None,
                "runUrl": f"https://github.com/{api.repository}/actions/runs/{run['id']}" if run else "",
                "runStatus": run["status"] if run else "unknown" if dispatch == "unconfirmed" else "pending",
                "conclusion": run.get("conclusion") if run else None}

    unchanged_main()
    identity = api.request("GET", "/actions/workflows/suite.yml")
    if (not isinstance(identity, dict) or type(identity.get("id")) is not int or identity["id"] < 1
            or identity.get("path") != ".github/workflows/suite.yml" or identity.get("state") != "active"):
        raise WorkflowError("The independent suite workflow identity is unavailable.")
    workflow_id = identity["id"]
    existing = exact_main_suite_run(api, commit, workflow_id)
    unchanged_main()
    if existing:
        return result("existing", existing)
    prior_started = previous_main_dispatch_started(api)
    acknowledged = False
    if not prior_started:
        unchanged_main()
        try:
            # A main dispatch without a checkout override binds github.sha to
            # the actual default-branch source. The suite's source-binding
            # steps and all gates must still pass before stable updates accept it.
            api.request("POST", "/actions/workflows/suite.yml/dispatches", {"ref": "main"})
            acknowledged = True
        except GitHubRequestError as error:
            if not error.uncertain:
                raise
    # GitHub may acknowledge the event before its run is listed. Bounded reads
    # reconcile that delay and uncertain writes; never repeat the dispatch POST.
    for attempt in range(3):
        if attempt:
            time.sleep(1)
        unchanged_main()
        observed = exact_main_suite_run(api, commit, workflow_id)
        unchanged_main()
        if observed:
            return result("requested" if acknowledged else "recovered", observed)
    return result("accepted-run-pending" if acknowledged else "unconfirmed")


def report_main_validation(value: dict) -> None:
    output(suite_dispatch=value["dispatch"], suite_run_id=value["runId"] or "", suite_run_url=value["runUrl"],
           suite_run_status=value["runStatus"])
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        lines = ["## Independent validation of merged main", "", "Commit: `" + value["commit"] + "`.", "",
                 "Dispatch: **" + value["dispatch"] + "**; observed run state: **" + value["runStatus"] + "**.", ""]
        if value["runUrl"]:
            lines += ["[Exact-source suite run](" + value["runUrl"] + ")", "",
                      "Observed workflow conclusion: " + (value["conclusion"] or "pending") + ".", ""]
        else:
            lines += ["An exact-source run has not been observed. No successful validation is claimed and no dispatch was retried.", ""]
        lines += ["Stable upgrades independently verify source binding and every required gate; a dispatch response is not validation proof.", ""]
        with open(path, "a", encoding="utf-8") as stream:
            stream.write("\n".join(lines))
    print(json.dumps(value))


def notify_weekly(root: Path, commit: str) -> None:
    policy = policy_at(root)
    reference = status_ref(policy)
    if not policy.get("enabled"):
        return
    if not SHA.fullmatch(commit):
        raise WorkflowError("Weekly notification report identity is invalid.")
    api = GitHub(policy["repository"], os.environ.get("GH_TOKEN", ""))
    def unchanged_notes():
        notes = api.request("GET", "/git/ref/" + reference[5:])
        if (not isinstance(notes, dict) or notes.get("ref") != reference
                or not isinstance(notes.get("object"), dict)
                or notes["object"].get("type") != "commit" or notes["object"].get("sha") != commit):
            raise WorkflowError("The weekly report notes advanced; this stale notification was not published.")
    unchanged_notes()
    identity = api.request("GET", "/git/commits/" + commit)
    if (not isinstance(identity, dict) or identity.get("sha") != commit
            or not isinstance(identity.get("tree"), dict) or not isinstance(identity["tree"].get("sha"), str)
            or not SHA.fullmatch(identity["tree"]["sha"])
            or not isinstance(identity.get("parents"), list) or len(identity["parents"]) > 1):
        raise WorkflowError("Weekly notification report commit was not confirmed.")
    report = decode_report(api.request("GET", "/contents/" + STATUS_PATH + "?ref=" + commit))
    if report.get("weekly") is not None:
        previous = None
        if identity["parents"]:
            parent = identity["parents"][0]
            previous_sha = parent.get("sha") if isinstance(parent, dict) else None
            if not isinstance(previous_sha, str) or not SHA.fullmatch(previous_sha) or previous_sha == commit:
                raise WorkflowError("The preceding weekly observation has an invalid commit identity.")
            previous_identity = api.request("GET", "/git/commits/" + previous_sha)
            if (not isinstance(previous_identity, dict) or previous_identity.get("sha") != previous_sha
                    or not isinstance(previous_identity.get("tree"), dict)
                    or not isinstance(previous_identity["tree"].get("sha"), str)
                    or not SHA.fullmatch(previous_identity["tree"]["sha"])):
                raise WorkflowError("The preceding weekly observation commit was not confirmed.")
            prior_report = decode_report(api.request("GET", "/contents/" + STATUS_PATH + "?ref=" + previous_sha))
            previous = prior_report.get("weekly")
        # The sole notes parent contains even a quiet observation. Comparing
        # only prior issues loses A -> no impact -> A recurrences. Invalid or
        # unavailable predecessor data fails visibly instead of adopting an
        # unrelated old report as the latest observation.
        unchanged_notes()
        outcome = weekly_report.sync_issue(api, report["weekly"], commit, previous=previous,
                                          notification_state=report.get("weeklyNotification"),
                                          source_notification_state=report.get("weeklySourceNotification"))
        print(json.dumps({"reportCommit": commit, "notification": outcome}, ensure_ascii=False))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "publish", "finalize", "notify", "validate-main"))
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--report", type=Path)
    parser.add_argument("--report-sha", default="")
    parser.add_argument("--worktree", type=Path)
    parser.add_argument("--mode", choices=("check", "update"), default="check")
    parser.add_argument("--pr", type=int)
    parser.add_argument("--head", default="")
    parser.add_argument("--base", default="")
    parser.add_argument("--tree", default="")
    parser.add_argument("--validation", default="failure")
    parser.add_argument("--auto-merge", choices=("true", "false"), default="false")
    args = parser.parse_args()
    try:
        if args.command in {"prepare", "publish"} and (args.report is None or args.worktree is None):
            raise WorkflowError("The report and isolated worktree paths are required.")
        if args.command == "prepare":
            return prepare(args.repo.resolve(), args.report, args.worktree, args.mode)
        if args.command == "publish":
            publish(args.repo.resolve(), args.report, args.worktree)
        elif args.command == "notify":
            notify_weekly(args.repo.resolve(), args.report_sha)
        elif args.command == "validate-main":
            result = dispatch_main_validation(args.repo.resolve(), args.head)
            report_main_validation(result)
            return 1 if result["dispatch"] == "unconfirmed" else 0
        else:
            if not args.pr or args.pr < 1:
                raise WorkflowError("A positive pull request number is required.")
            finalize(args.repo.resolve(), args.pr, args.head, args.base, args.tree, args.validation, args.auto_merge == "true")
        return 0
    except (OSError, ValueError, WorkflowError, weekly_report.EvidenceError, subprocess.SubprocessError) as error:
        print("Maintenance stopped: " + str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
