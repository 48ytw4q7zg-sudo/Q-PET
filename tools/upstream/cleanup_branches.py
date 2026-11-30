"""Remove only unchanged, unprotected branches whose commits are already in main.

Inventory and ancestry checks are read-only by default. --apply enables one
leased Git deletion per eligible branch. The lease names the exact observed
SHA, so a concurrent push is preserved even after the last API check.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import quote

if __package__:
    from .workflow import (GitHub, WorkflowError, SHA, policy_at, status_ref,
                           STATUS_REF, STATUS_PATH, LEGACY_STATUS_BRANCH, migrate_legacy_report)
else:
    from workflow import (GitHub, WorkflowError, SHA, policy_at, status_ref,
                          STATUS_REF, STATUS_PATH, LEGACY_STATUS_BRANCH, migrate_legacy_report)

REPOSITORY = "48ytw4q7zg-sudo/Q-PET"


def environment(token: str = "") -> dict:
    result = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    result.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    if token:
        auth = base64.b64encode(("x-access-token:" + token).encode()).decode()
        result.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                      GIT_CONFIG_VALUE_0="AUTHORIZATION: basic " + auth)
    return result


def git(root: Path, *args: str, token: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), "-c", "core.hooksPath=" + os.devnull,
        "-c", "core.fsmonitor=false", "-c", "credential.helper=", "-c", "http.followRedirects=false",
        *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        env=environment(token))


def branch_name(root: Path, name) -> str:
    if not isinstance(name, str) or not name or len(name) > 1024 or any(char in name for char in "\r\n"):
        raise WorkflowError("Invalid branch name in cleanup inventory.")
    if git(root, "check-ref-format", "refs/heads/" + name).returncode:
        raise WorkflowError("Invalid branch reference in cleanup inventory.")
    return name


def checked_sha(value) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise WorkflowError("Branch cleanup requires an exact commit SHA.")
    return value


def pages(api: GitHub, path: str) -> list:
    entries = []
    separator = "&" if "?" in path else "?"
    for page in range(1, 101):
        values = api.request("GET", f"{path}{separator}per_page=100&page={page}")
        if not isinstance(values, list) or len(values) > 100 or any(not isinstance(item, dict) for item in values):
            raise WorkflowError("GitHub returned an incomplete branch/PR inventory.")
        entries.extend(values)
        if len(values) < 100:
            return entries
    raise WorkflowError("Branch/PR pagination exceeded the cleanup limit; nothing further was deleted.")


def open_pr_branches(api: GitHub) -> set[str]:
    names = set()
    for item in pages(api, "/pulls?state=open"):
        for side in ("head", "base"):
            value = item.get(side)
            if not isinstance(value, dict) or not isinstance(value.get("ref"), str):
                raise WorkflowError("An open PR has an unknown branch; cleanup stopped.")
            # Even an external fork PR with the same head name is retained.
            # This intentionally favors keeping an ambiguous branch.
            names.add(value["ref"])
    return names


def main_sha(api: GitHub) -> str:
    reference = api.request("GET", "/git/ref/heads/main")
    if (not isinstance(reference, dict) or reference.get("ref") != "refs/heads/main"
            or reference.get("object", {}).get("type") != "commit"):
        raise WorkflowError("GitHub did not confirm the main branch identity.")
    return checked_sha(reference["object"].get("sha"))


def branch_at(api: GitHub, name: str) -> dict | None:
    value = api.request("GET", "/branches/" + quote(name, safe=""), missing=True)
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("name") != name:
        raise WorkflowError("GitHub returned a different branch than the requested cleanup target.")
    checked_sha(value.get("commit", {}).get("sha"))
    return value


def ensure_commits(root: Path, api: GitHub, *commits: str) -> None:
    missing = [sha for sha in dict.fromkeys(map(checked_sha, commits)) if git(root, "cat-file", "-e", sha + "^{commit}").returncode]
    if missing:
        # The exact GitHub-observed commits may postdate actions/checkout.
        # Fetch only those immutable objects from the one fixed repository.
        fetched = git(root, "fetch", "--no-tags", "--no-recurse-submodules",
                      "https://github.com/" + REPOSITORY + ".git", *missing, token=api.token)
        if fetched.returncode:
            raise WorkflowError("The observed commits could not be fetched for ancestry verification.")


def is_ancestor(root: Path, api: GitHub, head: str, main: str) -> bool:
    ensure_commits(root, api, head, main)
    result = git(root, "merge-base", "--is-ancestor", head, main)
    if result.returncode not in (0, 1):
        raise WorkflowError("Git could not establish branch ancestry; the branch was retained.")
    return result.returncode == 0


def notes_sha(api: GitHub, policy: dict) -> str | None:
    status_ref(policy)
    reference = api.request("GET", "/git/ref/" + STATUS_REF[5:], missing=True)
    if reference is None:
        return None
    if (reference.get("ref") != STATUS_REF or reference.get("object", {}).get("type") != "commit"):
        raise WorkflowError("GitHub did not confirm the archived report identity.")
    return checked_sha(reference["object"].get("sha"))


def legacy_archived(root: Path, api: GitHub, policy: dict, head: str) -> bool:
    notes = notes_sha(api, policy)
    return notes is not None and is_ancestor(root, api, head, notes)


def legacy_report_only(root: Path, api: GitHub, head: str, main: str) -> bool:
    ensure_commits(root, api, head, main)
    common = git(root, "merge-base", head, main)
    if common.returncode:
        return False
    difference = git(root, "diff", "--name-only", "-z", checked_sha(common.stdout.strip()), head)
    if difference.returncode:
        raise WorkflowError("The legacy branch changes could not be verified.")
    # This is the sole exception to main ancestry: all unique work must be
    # the report, and its whole commit history must first survive in notes.
    return set(difference.stdout.rstrip("\0").split("\0")) <= {"", STATUS_PATH}


def report_cleanup_status(root: Path, api: GitHub, policy: dict, head: str, main: str, apply: bool) -> str:
    if not legacy_report_only(root, api, head, main):
        return "kept_unique_source"
    notes = notes_sha(api, policy)
    if notes is None:
        if not apply:
            return "eligible_after_report_migration"
        notes = migrate_legacy_report(api, policy, head)
    return "eligible" if is_ancestor(root, api, head, notes) else "kept_report_not_archived"


def delete_with_lease(api: GitHub, name: str, expected: str) -> subprocess.CompletedProcess:
    # A fresh bare directory has no checked-out source, repository hooks,
    # local URL rewrite or inherited credential helper to execute on push.
    with tempfile.TemporaryDirectory(prefix="qpet-branch-delete-") as directory:
        root = Path(directory)
        if git(root, "init", "--bare", "--quiet").returncode:
            raise WorkflowError("Could not initialize an isolated branch deletion client.")
        return git(root, "push", "--porcelain", "--no-follow-tags",
            "--force-with-lease=refs/heads/" + name + ":" + checked_sha(expected),
            "https://github.com/" + REPOSITORY + ".git", ":refs/heads/" + name, token=api.token)


def cleanup(root: Path, api: GitHub, policy: dict, *, apply: bool = False,
            selected: str | None = None, expected_head: str | None = None,
            expected_main: str | None = None) -> dict:
    if api.repository != REPOSITORY or policy.get("repository") != REPOSITORY or policy.get("defaultBranch") != "main":
        raise WorkflowError("Branch cleanup is restricted to Q-PET and its main branch.")
    report = {"schemaVersion": 1, "repository": REPOSITORY, "apply": apply, "branches": []}
    if policy.get("cleanupMergedBranches") is not True:
        report["status"] = "disabled"
        return report
    if bool(selected) != bool(expected_head) or bool(selected) != bool(expected_main):
        raise WorkflowError("A specific branch requires its exact expected head and main commits.")
    if selected:
        branch_name(root, selected)
        checked_sha(expected_head)
        checked_sha(expected_main)
    main = main_sha(api)
    report["mainCommit"] = main
    if expected_main and main != expected_main:
        report.update(status="main_changed", branches=[{"name": selected, "sha": expected_head, "status": "kept_main_changed"}])
        return report
    opened = open_pr_branches(api)
    inventory = pages(api, "/branches") if selected is None else [branch_at(api, selected)]
    seen = set()
    for item in inventory:
        if item is None:
            report["branches"].append({"name": selected, "sha": expected_head, "status": "already_absent"})
            continue
        name = branch_name(root, item.get("name"))
        if name in seen:
            raise WorkflowError("Branch pagination repeated an entry; cleanup stopped.")
        seen.add(name)
        head = checked_sha(item.get("commit", {}).get("sha"))
        entry = {"name": name, "sha": head, "status": "retained"}
        report["branches"].append(entry)
        if name == "main":
            entry["status"] = "kept_main"
        elif item.get("protected") is not False:
            entry["status"] = "kept_protected"
        elif name in opened:
            entry["status"] = "kept_open_pr"
        elif expected_head and head != expected_head:
            entry["status"] = "kept_head_changed"
        else:
            if name == LEGACY_STATUS_BRANCH:
                eligibility = report_cleanup_status(root, api, policy, head, main, apply)
            else:
                eligibility = "eligible" if is_ancestor(root, api, head, main) else "kept_unmerged"
            if eligibility != "eligible" or not apply:
                entry["status"] = eligibility
                continue
            # Refresh every destructive precondition, then let the Git server
            # enforce the expected branch SHA atomically during deletion.
            current = branch_at(api, name)
            if current is None:
                entry["status"] = "already_absent"
            elif current["commit"]["sha"] != head:
                entry["status"] = "kept_head_changed"
            elif current.get("protected") is not False:
                entry["status"] = "kept_protected"
            elif name in open_pr_branches(api):
                entry["status"] = "kept_open_pr"
            elif main_sha(api) != main:
                entry["status"] = "kept_main_changed"
            elif name == LEGACY_STATUS_BRANCH and not legacy_archived(root, api, policy, head):
                entry["status"] = "kept_report_not_archived"
            else:
                result = delete_with_lease(api, name, head)
                observed = branch_at(api, name)
                if observed is None:
                    entry["status"] = "deleted" if result.returncode == 0 else "absent_after_deletion_attempt"
                elif observed["commit"]["sha"] != head:
                    entry["status"] = "kept_head_changed"
                else:
                    entry["status"] = "kept_deletion_rejected"
    report["status"] = "complete"
    return report


def write_summary(report: dict) -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    lines = ["## Q-PET merged branch cleanup", "", "Mode: " + ("apply" if report["apply"] else "read-only plan"), "",
             "Only commits preserved by main are eligible. The legacy report-only branch also requires its whole history archived in notes. Protected, open-PR and concurrently changed branches are retained.", "",
             "| Branch | Result |", "| --- | --- |"]
    for item in report["branches"]:
        name = item["name"].replace("|", "\\|").replace("`", "&#96;").replace("<", "&lt;")
        lines.append("| " + name + " | " + item["status"] + " |")
    with open(target, "a", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--apply", action="store_true", help="Delete eligible branches with exact SHA leases; otherwise plan only")
    parser.add_argument("--branch")
    parser.add_argument("--expected-head")
    parser.add_argument("--expected-main")
    args = parser.parse_args()
    try:
        root = args.repo.resolve()
        policy = policy_at(root)
        api = GitHub(REPOSITORY, os.environ.get("GH_TOKEN", ""))
        report = cleanup(root, api, policy, apply=args.apply, selected=args.branch,
                         expected_head=args.expected_head, expected_main=args.expected_main)
        print(json.dumps(report, ensure_ascii=False))
        write_summary(report)
        return 0
    except (WorkflowError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print(str(error) if isinstance(error, WorkflowError) else "Branch cleanup could not be confirmed; no deletion was retried.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
