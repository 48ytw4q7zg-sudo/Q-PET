"""Plan, archive and explicitly confirm removal of branches preserved by main.

Automatic events are read-only. Manual --archive and --apply require an exact
JSON plan and its SHA-256. Archive tags are never overwritten; --apply requires
every tag to exist and point to the reviewed head before any leased deletion.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import quote

if __package__:
    from .workflow import GitHub, WorkflowError, SHA, policy_at
else:
    from workflow import GitHub, WorkflowError, SHA, policy_at

REPOSITORY = "48ytw4q7zg-sudo/Q-PET"
MAX_PLAN_BYTES = 512 * 1024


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


def plan_digest(plan: dict) -> str:
    data = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def validate_plan(root: Path, plan: dict | None, digest: str | None) -> dict:
    if not isinstance(plan, dict) or not isinstance(digest, str) or not digest:
        raise WorkflowError("Manual archive/deletion requires a reviewed confirmation plan and its SHA-256.")
    if (len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest)
            or plan_digest(plan) != digest):
        raise WorkflowError("The confirmation plan SHA-256 does not match the reviewed plan.")
    if (set(plan) != {"schemaVersion", "repository", "defaultBranch", "mainCommit", "archiveDate", "branches"}
            or type(plan["schemaVersion"]) is not int or plan["schemaVersion"] != 1
            or plan["repository"] != REPOSITORY or plan["defaultBranch"] != "main"):
        raise WorkflowError("The confirmation plan does not describe Q-PET main.")
    checked_sha(plan["mainCommit"])
    date = plan["archiveDate"]
    try:
        valid_date = isinstance(date, str) and dt.date.fromisoformat(date).isoformat() == date
    except ValueError:
        valid_date = False
    if not valid_date:
        raise WorkflowError("The archive date must be YYYY-MM-DD.")
    if not isinstance(plan["branches"], list) or len(plan["branches"]) > 1024:
        raise WorkflowError("The confirmation plan branch list is invalid or too large.")
    seen = set()
    for item in plan["branches"]:
        if not isinstance(item, dict) or set(item) != {"name", "sha", "archiveTag"}:
            raise WorkflowError("Each confirmed branch requires its name, exact SHA and archive tag.")
        name = branch_name(root, item["name"])
        checked_sha(item["sha"])
        if name == "main" or name in seen:
            raise WorkflowError("The confirmation plan cannot delete main or repeat a branch.")
        seen.add(name)
        if item["archiveTag"] != f"archive/{date}/{name}":
            raise WorkflowError("The archive tag must match the exact date and branch in the confirmation plan.")
        if git(root, "check-ref-format", "refs/tags/" + item["archiveTag"]).returncode:
            raise WorkflowError("The confirmation plan contains an invalid archive tag.")
    return plan


def archive_at(api: GitHub, item: dict) -> dict | None:
    reference = "refs/tags/" + item["archiveTag"]
    value = api.request("GET", "/git/ref/tags/" + quote(item["archiveTag"], safe="/"), missing=True)
    if value is not None and (not isinstance(value, dict) or value.get("ref") != reference
            or value.get("object", {}).get("type") != "commit"
            or value["object"].get("sha") != item["sha"]):
        raise WorkflowError("An archive tag differs from the reviewed branch SHA; no tag was overwritten.")
    return value


def create_archive(api: GitHub, item: dict) -> None:
    if archive_at(api, item) is None:
        # Create-only API: a concurrent tag creation must fail, never overwrite.
        api.request("POST", "/git/refs", {"ref": "refs/tags/" + item["archiveTag"], "sha": item["sha"]})
    if archive_at(api, item) is None:
        raise WorkflowError("Archive tag creation could not be read back; no branches were deleted.")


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


def retention_reason(root: Path, api: GitHub, item: dict, expected: str, main: str,
                     opened: set[str]) -> str | None:
    name = branch_name(root, item.get("name"))
    head = checked_sha(item.get("commit", {}).get("sha"))
    if name == "main":
        return "kept_main"
    if item.get("protected") is not False:
        return "kept_protected"
    if name in opened:
        return "kept_open_pr"
    if head != expected:
        return "kept_head_changed"
    if not is_ancestor(root, api, head, main):
        return "kept_unmerged"
    return None


def cleanup(root: Path, api: GitHub, policy: dict, *, apply: bool = False,
            archive: bool = False, confirmation: dict | None = None,
            confirmation_sha256: str | None = None, selected: str | None = None,
            expected_head: str | None = None, expected_main: str | None = None) -> dict:
    if api.repository != REPOSITORY or policy.get("repository") != REPOSITORY or policy.get("defaultBranch") != "main":
        raise WorkflowError("Branch cleanup is restricted to Q-PET and its main branch.")
    if apply and archive:
        raise WorkflowError("Archiving and confirmed deletion are separate manual operations.")
    mutation = apply or archive
    if mutation:
        if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
            raise WorkflowError("Automatic events may only plan branch cleanup; manual confirmation is required.")
        plan = validate_plan(root, confirmation, confirmation_sha256)
        if selected is not None or expected_head is not None or expected_main is not None:
            raise WorkflowError("A confirmed operation uses only its exact plan, without branch overrides.")
    elif confirmation is not None or confirmation_sha256 is not None:
        raise WorkflowError("A confirmation plan is only accepted for a manual archive or apply operation.")
    report = {"schemaVersion": 2, "repository": REPOSITORY, "apply": apply,
              "mode": "apply" if apply else "archive" if archive else "plan", "branches": []}
    if policy.get("cleanupMergedBranches") is not True:
        report["status"] = "disabled"
        return report
    if not mutation and (bool(selected) != bool(expected_head) or bool(selected) != bool(expected_main)):
        raise WorkflowError("A specific branch requires its exact expected head and main commits.")
    if selected:
        branch_name(root, selected)
        checked_sha(expected_head)
        checked_sha(expected_main)
    main = main_sha(api)
    report["mainCommit"] = main
    reviewed_main = plan["mainCommit"] if mutation else expected_main
    if reviewed_main and main != reviewed_main:
        branches = plan["branches"] if mutation else [{"name": selected, "sha": expected_head}]
        report.update(status="main_changed", branches=[{**item, "status": "kept_main_changed"} for item in branches])
        return report
    opened = open_pr_branches(api)
    if mutation:
        # Preflight every branch and archive before the first write. A stale
        # approval is never silently narrowed into a different deletion batch.
        for item in plan["branches"]:
            current = branch_at(api, item["name"])
            reason = retention_reason(root, api, current, item["sha"], main, opened) if current else "already_absent"
            report["branches"].append({**item, "status": reason or "eligible"})
        if any(item["status"] not in {"eligible", "already_absent"} for item in report["branches"]):
            report["status"] = "blocked"
            return report
        for item in plan["branches"]:
            found = archive_at(api, item)
            if apply and found is None:
                raise WorkflowError("Every confirmed branch must first have its exact archive tag; run --archive and review before --apply.")
        for entry in report["branches"]:
            if entry["status"] == "already_absent":
                continue
            # Recheck mutable conditions immediately before each write. The
            # server also enforces the exact head lease during deletion.
            current = branch_at(api, entry["name"])
            reason = retention_reason(root, api, current, entry["sha"], main, open_pr_branches(api)) if current else "already_absent"
            if main_sha(api) != main:
                reason = "kept_main_changed"
            if reason:
                entry["status"] = reason
                report["status"] = "blocked"
                return report
            if archive:
                create_archive(api, entry)
                entry["status"] = "archived"
                continue
            if archive_at(api, entry) is None:
                raise WorkflowError("An archive tag disappeared before deletion; remaining branches were retained.")
            result = delete_with_lease(api, entry["name"], entry["sha"])
            observed = branch_at(api, entry["name"])
            if observed is None:
                entry["status"] = "deleted" if result.returncode == 0 else "absent_after_deletion_attempt"
            elif observed["commit"]["sha"] != entry["sha"]:
                entry["status"] = "kept_head_changed"
            else:
                entry["status"] = "kept_deletion_rejected"
            if entry["status"] != "deleted":
                report["status"] = "blocked"
                return report
        report["status"] = "complete"
        return report
    inventory = pages(api, "/branches") if selected is None else [branch_at(api, selected)]
    seen = set()
    date = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    plan = {"schemaVersion": 1, "repository": REPOSITORY, "defaultBranch": "main",
            "mainCommit": main, "archiveDate": date, "branches": []}
    for item in inventory:
        if item is None:
            report["branches"].append({"name": selected, "sha": expected_head, "status": "already_absent"})
            continue
        name = branch_name(root, item.get("name"))
        if name in seen:
            raise WorkflowError("Branch pagination repeated an entry; cleanup stopped.")
        seen.add(name)
        head = checked_sha(item.get("commit", {}).get("sha"))
        reason = retention_reason(root, api, item, expected_head or head, main, opened)
        entry = {"name": name, "sha": head, "status": reason or "eligible"}
        if reason is None:
            entry["archiveTag"] = f"archive/{date}/{name}"
            plan["branches"].append({key: entry[key] for key in ("name", "sha", "archiveTag")})
        report["branches"].append(entry)
    plan["branches"].sort(key=lambda item: item["name"])
    report.update(status="complete", confirmationPlan=plan, confirmationSha256=plan_digest(plan))
    return report


def write_summary(report: dict) -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    lines = ["## Q-PET merged branch cleanup", "", "Mode: " + report["mode"], "",
             "Only commits preserved by main are eligible. Automatic events never delete branches. Manual deletion requires reviewed exact SHAs and matching archive tags. Protected, open-PR and concurrently changed branches are retained.", "",
             "| Branch | Result |", "| --- | --- |"]
    for item in report["branches"]:
        name = item["name"].replace("|", "\\|").replace("`", "&#96;").replace("<", "&lt;")
        lines.append("| " + name + " | " + item["status"] + " |")
    if "confirmationPlan" in report:
        lines.extend(["", "Plan SHA-256: `" + report["confirmationSha256"] + "`", "",
                      "Download cleanup-plan.json, review every name/SHA/archive tag, archive first, then obtain deletion confirmation.",
                      "", "```json", json.dumps(report["confirmationPlan"], ensure_ascii=True, indent=2), "```"])
    with open(target, "a", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")


def unique_keys(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise WorkflowError("The confirmation plan contains duplicate JSON keys.")
        result[key] = value
    return result


def read_plan(path: Path | None) -> dict | None:
    if path is None:
        return None
    with path.open("rb") as stream:
        data = stream.read(MAX_PLAN_BYTES + 1)
    if len(data) > MAX_PLAN_BYTES:
        raise WorkflowError("The confirmation plan exceeds the size limit.")
    return json.loads(data, object_pairs_hook=unique_keys)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Delete only the explicitly confirmed, already archived branch plan")
    mode.add_argument("--archive", action="store_true", help="Create and read back the plan's archive tags without deleting branches")
    parser.add_argument("--confirmation-file", type=Path)
    parser.add_argument("--confirm-plan-sha256")
    parser.add_argument("--plan-output", type=Path, help="Write the read-only confirmation plan to a JSON file")
    parser.add_argument("--branch")
    parser.add_argument("--expected-head")
    parser.add_argument("--expected-main")
    args = parser.parse_args()
    try:
        root = args.repo.resolve()
        policy = policy_at(root)
        api = GitHub(REPOSITORY, os.environ.get("GH_TOKEN", ""))
        report = cleanup(root, api, policy, apply=args.apply, archive=args.archive,
                         confirmation=read_plan(args.confirmation_file), confirmation_sha256=args.confirm_plan_sha256,
                         selected=args.branch,
                         expected_head=args.expected_head, expected_main=args.expected_main)
        if args.plan_output and "confirmationPlan" in report:
            args.plan_output.write_text(json.dumps(report["confirmationPlan"], indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
        write_summary(report)
        return 0 if report["status"] in {"complete", "disabled"} else 1
    except (WorkflowError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print(str(error) if isinstance(error, WorkflowError) else "Branch cleanup could not be confirmed; no deletion was retried.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
