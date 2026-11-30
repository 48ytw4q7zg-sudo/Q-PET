#!/usr/bin/env python3
"""Check stable upstream releases and prepare verified, uncommitted worktrees.

Exit 0: checked/current/prepared. Exit 2: explicit review is required.
Exit 1: fetch, integrity, repository or input error. No installed runtime is used.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from source_redactions import RECORD as REDACTION_RECORD, replay_tree as replay_redactions, verify_tree as verify_redactions

from upstream_lib import (API, Blocked, COMPONENT_IDS, OfficialClient, UpdateError, checked_sha,
    check_compatibility, discover, git, json_bytes, merge_trees, read_git_tree,
    read_metadata, rebuild_component_lock, require_manifest_compatibility,
    safe_path, snapshot, stable_version, stage_exact_tree, tree_digest, write_tree)

KNOWN = {
    "llbot": ("LuckyLilliaDev/LuckyLilliaBot", "vendor/llbot-core"),
    "ntqq": ("LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol", "vendor/llbot-ntqq"),
    "onebot11": ("LuckyLilliaDev/lucky-lillia-plugin-onebot11", "vendor/llbot-onebot11"),
    "astrbot": ("AstrBotDevs/AstrBot", "vendor/astrbot"),
    "maibot": ("Mai-with-u/MaiBot", "vendor/maibot"),
    "maiOneBot": ("Mai-with-u/MaiBot-SnowLuma-Adapter", "vendor/maibot-onebot"),
}
ORDER = ("llbot", "ntqq", "onebot11", "astrbot", "maibot", "maiOneBot")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def load_json(path: Path) -> dict:
    try:
        result = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (OSError, ValueError):
        raise UpdateError("Required maintenance JSON file is missing or invalid.") from None


def atomic_json(path: Path, value: dict) -> None:
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise UpdateError("Report destination contains an unsafe symbolic link.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + str(os.getpid()))
    if temporary.exists() or temporary.is_symlink():
        raise UpdateError("Temporary report destination already exists.")
    temporary.write_bytes(json_bytes(value))
    os.replace(temporary, path)


def load_configuration(repo: Path) -> tuple[dict, dict]:
    policy = load_json(repo / "deploy/upstream-policy.json")
    lock = load_json(repo / "deploy/components.lock.json")
    if policy.get("schemaVersion") != 1 or policy.get("channel") != "stable" or not policy.get("enabled"):
        raise Blocked("Stable upstream maintenance is not enabled by repository policy.")
    if set(policy.get("components", {})) != COMPONENT_IDS or set(lock.get("components", {})) != COMPONENT_IDS:
        raise UpdateError("Maintenance policy and component lock must list all six components.")
    if policy.get("reportPath") != "third_party/upstream-status.json" or policy.get("snapshotPath") != "third_party/upstream-snapshots.json":
        raise UpdateError("Maintenance output paths differ from the supported repository contract.")
    if any(policy.get("guards", {}).get(name) is not True for name in ("rejectMajorChanges", "rejectLicenseChanges", "rejectBuildContractChanges")):
        raise Blocked("Automatic maintenance requires all source integration guards enabled.")
    for component_id, (repository, directory) in KNOWN.items():
        component, spec = policy["components"][component_id], lock["components"][component_id]
        if component.get("repository") != repository or component.get("directory") != directory or spec.get("repository") != "https://github.com/" + repository:
            raise UpdateError("Locked source differs from the six approved upstream repositories.")
        if component.get("strategy") != ("npm-tags" if component_id == "onebot11" else "github-releases"):
            raise UpdateError("Unsupported stable-version discovery strategy.")
        expected_artifact = "github-asset" if component_id == "llbot" else "npm" if component_id in ("ntqq", "onebot11") else "pypi" if component_id in ("astrbot", "maibot") else "source-archive"
        if component.get("artifactStrategy") != expected_artifact:
            raise UpdateError("Artifact strategy differs from the supported source-build contract.")
        expected_fallback = {"assetNameTemplate": "luckylillia-dev-plugin-nt-protocol-{version}.tgz", "sourceManifestAsset": "github-source.json"} if component_id == "ntqq" else None
        if component.get("releaseFallback") != expected_fallback:
            raise UpdateError("Official release fallback differs from the reviewed package source policy.")
        if component.get("excludedPaths") != (["native/production"] if component_id == "ntqq" else []):
            raise UpdateError("Source exclusions differ from the reviewed provenance policy.")
        if component_id in ("ntqq", "onebot11", "astrbot", "maibot") and component.get("package") != spec.get("package"):
            raise UpdateError("Package registry identity does not match the locked component.")
        version = stable_version(spec.get("version"))
        if version is None or version[0] != component.get("allowedMajor"):
            raise Blocked("Pinned version is outside its approved stable major family.")
        checked_sha(spec.get("sourceCommit"))
    return policy, lock


def check(repo: Path, client: OfficialClient, policy: dict, lock: dict, previous: dict | None = None) -> dict:
    base = checked_sha(git(repo, "rev-parse", "HEAD").stdout.decode().strip())
    rows = [discover(client, component_id, lock["components"][component_id], policy["components"][component_id]) for component_id in ORDER]
    return {"schemaVersion": 1, "lastAttempt": {"at": now(), "status": "ok"},
            "lastSuccess": {"checkedAt": now(), "baseCommit": base, "components": rows}}


def patch_summary(base: dict, local: dict) -> list[dict]:
    result = []
    for path in sorted(set(base) | set(local)):
        before, after = base.get(path), local.get(path)
        if before == after:
            continue
        result.append({"path": path, "change": "added" if before is None else "deleted" if after is None else "modified"})
    return result


def provenance_entry(spec: dict, component: dict, source: dict, upstream: dict, local: dict) -> dict:
    return {"repository": component["repository"], "directory": component["directory"],
            "version": spec["version"], **source, "excludedPaths": component["excludedPaths"],
            "localTreeSha256": tree_digest(local), "localChanges": patch_summary(upstream, local)}


def merge_component_sources(repo: Path, component_id: str, upstream_base: dict, local: dict, incoming: dict) -> tuple[dict, dict | None]:
    """Merge sanitized public trees; no removed credential enters Git patches."""
    if component_id != "maibot":
        return merge_trees(upstream_base, local, incoming), None
    try:
        base, _ = replay_redactions(repo, upstream_base)
        verify_redactions(repo, local)
        candidate, proof = replay_redactions(repo, incoming)
        merged = merge_trees(base, local, candidate)
        verify_redactions(repo, merged)
        return merged, proof
    except ValueError:
        raise Blocked("The MaiBot provider credential redaction cannot be safely replayed; review its template layout.") from None


def baseline(repo: Path, client: OfficialClient, policy: dict, lock: dict) -> dict:
    """Audit existing imports without relabeling locally patched trees as upstream."""
    head = checked_sha(git(repo, "rev-parse", "HEAD").stdout.decode().strip())
    entries = {}
    for component_id in ORDER:
        spec, component = lock["components"][component_id], policy["components"][component_id]
        upstream, source = snapshot(client, component["repository"], spec["sourceCommit"], component["excludedPaths"])
        local = read_git_tree(repo, head, component["directory"])
        entries[component_id] = provenance_entry(spec, component, source, upstream, local)
    return {"schemaVersion": 1, "verifiedAt": now(), "baseCommit": head, "components": entries}


def rewrite_sources_doc(text: str, lock: dict, updated: dict, component_ids: list[str]) -> str:
    labels = {"llbot": ("LLBot 核心", "LLBot Desktop"), "ntqq": ("NTQQ 协议插件",),
              "onebot11": ("OneBot 11 插件",), "astrbot": ("AstrBot",), "maibot": ("MaiBot",), "maiOneBot": ("MaiBot OneBot 适配器",)}
    for component_id in component_ids:
        old, new = lock["components"][component_id], updated["components"][component_id]
        text = text.replace(old["sourceCommit"], new["sourceCommit"])
        lines = text.splitlines(keepends=True)
        for index, line in enumerate(lines):
            if any(line.startswith("| " + label + " |") for label in labels[component_id]):
                cells = line.split("|")
                cells[2] = cells[2].replace(old["version"], new["version"])
                lines[index] = "|".join(cells)
        text = "".join(lines)
        if component_id == "ntqq":
            text = text.replace("NTQQ " + old["version"], "NTQQ " + new["version"])
    text = re.sub(r"核对日期为 \*\*\d{4}-\d{2}-\d{2}\*\*", "核对日期为 **" + updated["verifiedOn"] + "**", text)
    return text


def prepare(repo: Path, client: OfficialClient, policy: dict, lock: dict, report: dict,
            worktree: Path, branch: str) -> dict:
    base = report["lastSuccess"]["baseCommit"]
    rows = [row for row in report["lastSuccess"]["components"] if row["status"] == "available"]
    report["stage"] = {"status": "unchanged" if not rows else "blocked", "baseCommit": base,
                       "componentIds": [row["id"] for row in rows]}
    if not rows:
        return report
    if not re.fullmatch(r"automation/upstream-[A-Za-z0-9][A-Za-z0-9._-]{0,100}", branch):
        raise UpdateError("Update branch must use the automation/upstream- prefix and a unique safe suffix.")
    if worktree.exists() or worktree.is_symlink() or git(repo, "show-ref", "--verify", "--quiet", "refs/heads/" + branch, check=False).returncode == 0:
        raise UpdateError("Candidate worktree or branch already exists; refusing to replace previous work.")
    if any(parent.is_symlink() for parent in worktree.parents):
        raise UpdateError("Candidate worktree parent contains an unsafe symbolic link.")
    # No uncommitted vendor changes can be dropped: the merge's local side is
    # the exact base commit, which is also the publication base for guarded CI.
    watched = ["deploy/components.lock.json", REDACTION_RECORD, "tools/source_redactions.py"] + [value["directory"] for value in policy["components"].values()]
    if git(repo, "status", "--porcelain", "--untracked-files=all", "--", *watched).stdout:
        raise Blocked("Commit local source/lock changes before preparing an update; uncommitted patches are never ignored.")
    if git(repo, "rev-parse", "HEAD").stdout.decode().strip() != base:
        raise Blocked("Repository HEAD changed since the check; run check again.")
    proposed = {row["id"]: row["candidateVersion"] for row in report["lastSuccess"]["components"]}
    old_snapshots_path = repo / policy["snapshotPath"]
    snapshots = load_json(old_snapshots_path) if old_snapshots_path.exists() else {"schemaVersion": 1, "components": {}}
    updated = copy.deepcopy(lock)
    prepared, provenance = {}, copy.deepcopy(snapshots)
    for row in rows:
        component_id = row["id"]
        spec, component = lock["components"][component_id], policy["components"][component_id]
        upstream_base, _ = snapshot(client, component["repository"], spec["sourceCommit"], component["excludedPaths"])
        incoming, source = snapshot(client, component["repository"], row["candidateCommit"], component["excludedPaths"])
        local = read_git_tree(repo, base, component["directory"])
        check_compatibility(component_id, component, lock, upstream_base, incoming, row, proposed)
        merged, redaction = merge_component_sources(repo, component_id, upstream_base, local, incoming)
        # Local metadata edits survive the merge, but cannot silently negate
        # the source builder's version/license/runtime compatibility gates.
        check_compatibility(component_id, component, lock, local, merged, row, proposed)
        updated["components"][component_id] = rebuild_component_lock(client, spec, component, row, source, incoming)
        prepared[component_id] = merged
        provenance.setdefault("components", {})[component_id] = provenance_entry(updated["components"][component_id], component, source, incoming, merged)
        if redaction is not None:
            provenance["components"][component_id]["sourceRedactions"] = [redaction]
    # Existing source edits may have landed since the previous maintenance
    # manifest. Refresh their evidence without reimporting unchanged sources.
    for component_id in ORDER:
        if component_id in prepared:
            continue
        spec, component = lock["components"][component_id], policy["components"][component_id]
        local = read_git_tree(repo, base, component["directory"])
        previous = provenance.setdefault("components", {}).get(component_id, {})
        if previous.get("sourceCommit") != spec["sourceCommit"] or previous.get("localTreeSha256") != tree_digest(local):
            upstream, source = snapshot(client, component["repository"], spec["sourceCommit"], component["excludedPaths"])
            provenance["components"][component_id] = provenance_entry(spec, component, source, upstream, local)
    # Even an unchanged adapter/bridge must accept the new MaiBot host version.
    if "maibot" in prepared or "maiOneBot" in prepared:
        adapter = prepared.get("maiOneBot") or read_git_tree(repo, base, policy["components"]["maiOneBot"]["directory"])
        require_manifest_compatibility(read_metadata(adapter, "_manifest.json"), proposed["maibot"], lock["bootstrap"]["maiPluginSdk"]["version"])
        bridge_bytes = git(repo, "show", base + ":integrations/maibot-qpet-bridge/_manifest.json").stdout
        require_manifest_compatibility(json.loads(bridge_bytes), proposed["maibot"], lock["bootstrap"]["maiPluginSdk"]["version"])
    # Tags may be retargeted while archives download. Recheck exactly the
    # selected candidates before writing any tracked source into a worktree.
    fresh = check(repo, client, policy, lock)
    if fresh["lastSuccess"]["baseCommit"] != base:
        raise Blocked("Repository HEAD changed during preparation; retry from the new committed source.")
    if [(row["id"], row["candidateVersion"], row["candidateCommit"]) for row in fresh["lastSuccess"]["components"]] != [(row["id"], row["candidateVersion"], row["candidateCommit"]) for row in report["lastSuccess"]["components"]]:
        raise Blocked("Stable upstream candidates changed during preparation; retry with a fresh report.")
    updated["verifiedOn"] = now()[:10]
    provenance.update({"schemaVersion": 1, "verifiedAt": now(), "baseCommit": base})
    # All downloads, immutable source proofs, compatibility gates and merges
    # finish before an isolated candidate branch is created.
    worktree.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        git(repo, "worktree", "add", "--quiet", "-b", branch, str(worktree), base)
        created = True
        paths = []
        for component_id, tree in prepared.items():
            directory = policy["components"][component_id]["directory"]
            destination = worktree / directory
            if destination.is_symlink() or not destination.is_dir() or any(parent.is_symlink() for parent in destination.parents):
                raise UpdateError("Candidate source destination is not a plain directory.")
            shutil.rmtree(destination)
            write_tree(tree, destination)
            paths.append(directory)
        (worktree / "deploy/components.lock.json").write_bytes(json_bytes(updated))
        atomic_json(worktree / policy["snapshotPath"], provenance)
        document = worktree / "third_party/UPSTREAMS.md"
        document.write_text(rewrite_sources_doc(document.read_text(encoding="utf-8"), lock, updated, list(prepared)), encoding="utf-8", newline="")
        if "maiOneBot" in prepared:
            (worktree / "third_party/licenses/MaiBot-OneBot-manifest.json").write_bytes(prepared["maiOneBot"]["_manifest.json"][1])
            paths.append("third_party/licenses/MaiBot-OneBot-manifest.json")
        public_report = copy.deepcopy(report)
        public_report["stage"] = {"status": "ready", "baseCommit": base, "componentIds": list(prepared), "branch": branch}
        atomic_json(worktree / policy["reportPath"], public_report)
        paths += ["deploy/components.lock.json", policy["snapshotPath"], policy["reportPath"], "third_party/UPSTREAMS.md"]
        git(worktree, "add", "--", *paths)
        # Prove that the actual Git index still contains the exact verified
        # merge, including ignored upstream paths, links and executable modes.
        for component_id, tree in prepared.items():
            stage_exact_tree(worktree, policy["components"][component_id]["directory"], tree)
        result = subprocess.run([sys.executable, str(worktree / "tools/file-checksums.py"), "--write"], cwd=worktree, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            raise UpdateError("Candidate resource checksum generation failed.")
        git(worktree, "add", "--", "SHA256SUMS.txt")
        if git(worktree, "diff", "--cached", "--check", "--", "deploy/components.lock.json", "third_party/UPSTREAMS.md", policy["snapshotPath"], policy["reportPath"], "SHA256SUMS.txt", check=False).returncode:
            raise Blocked("Candidate integration metadata contains whitespace errors; review before publication.")
        result = subprocess.run([sys.executable, str(worktree / "tools/file-checksums.py")], cwd=worktree, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            raise UpdateError("Candidate resource checksum verification failed.")
    except Exception:
        if created:
            git(repo, "worktree", "remove", "--force", str(worktree), check=False)
            git(repo, "branch", "-D", branch, check=False)
        raise
    report["stage"] = {"status": "ready", "worktree": str(worktree), "baseCommit": base,
                       "componentIds": list(prepared), "branch": branch}
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "apply", "baseline"))
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--worktree", type=Path)
    parser.add_argument("--branch")
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args(argv)
    repo, report_path = args.repo.resolve(), args.report.absolute()
    previous, report = {}, {}
    try:
        previous = load_json(report_path) if report_path.exists() else {}
        report = copy.deepcopy(previous)
        policy, lock = load_configuration(repo)
        client = OfficialClient(args.cache or repo / ".runtime/upstream-cache")
        if args.command == "baseline":
            atomic_json(report_path, baseline(repo, client, policy, lock))
            print("Verified six source baselines and recorded local modifications.")
            return 0
        report = check(repo, client, policy, lock, previous)
        if args.command == "apply":
            if args.worktree is None or args.branch is None:
                raise UpdateError("apply requires an isolated --worktree and unique --branch.")
            report = prepare(repo, client, policy, lock, report, args.worktree.absolute(), args.branch)
        atomic_json(report_path, report)
        count = sum(row["status"] == "available" for row in report["lastSuccess"]["components"])
        print(f"Stable upstream check succeeded: {count} component update(s)." + (" Stage: " + report["stage"]["status"] + "." if "stage" in report else ""))
        return 0
    except (UpdateError, OSError, ValueError, KeyError, TypeError) as error:
        diagnostic = str(error) if isinstance(error, UpdateError) else "Upstream preparation encountered invalid metadata or a local I/O error."
        if args.command == "baseline":
            print(diagnostic, file=sys.stderr)
            return 2 if isinstance(error, Blocked) else 1
        report = report if report.get("lastSuccess") else previous
        report["schemaVersion"] = 1
        report["lastAttempt"] = {"at": now(), "status": "blocked" if isinstance(error, Blocked) else "failed", "error": diagnostic}
        if args.command == "apply":
            report.setdefault("stage", {})["status"] = "blocked"
            report["stage"].pop("worktree", None)
        atomic_json(report_path, report)
        print(diagnostic, file=sys.stderr)
        return 2 if isinstance(error, Blocked) else 1


if __name__ == "__main__":
    raise SystemExit(main())
