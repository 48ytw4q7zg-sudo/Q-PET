"""Bounded, immutable local update previews and exact Q-PET CI evidence.

The public preview contains no local paths, credentials or file contents.
Only the fixed Q-PET repository may supply a stable candidate. Advanced
candidates retain the existing verified three-way upstream preparation.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

import manage
from upstream_lib import API, OfficialClient, UpdateError, git, read_git_tree, safe_path, snapshot, tree_digest, validate_tree

REPOSITORY = "48ytw4q7zg-sudo/Q-PET"
WORKFLOW = ".github/workflows/suite.yml"
ID = re.compile(r"[a-f0-9]{32}\Z")
SHA = re.compile(r"[a-f0-9]{40}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
PREVIEW_STATE = "state/local-upstream-preview.json"
TTL = dt.timedelta(hours=24)
# Leave space for the transaction/status envelope around the complete preview.
MAX_PUBLIC_BYTES = 2 * 1024 * 1024 - 16 * 1024
MAX_FILES = 10_000
CHECK_STEPS = {
    "Verify tracked resources", "Compile Q-PET", "Core and real loopback protocol checks",
    "Actual suite HTTP endpoints and request guards", "Component configuration and archive checks",
    "Actual MaiBot SDK and HTTP plugin contracts", "Parse PowerShell scripts",
    "Program generation ownership, hashes and rollback resolution",
}
REQUIRED_JOBS = {
    "check (ubuntu-latest)": CHECK_STEPS | {"Installer boundary checks"},
    "check (windows-latest)": CHECK_STEPS | {"Windows PowerShell and managed process lifecycle"},
    "Actual MaiBot source backend and SDK runtime (ubuntu-latest)": {
        "Build the actual backend with its pinned runtime dependencies",
        "Exercise real Host, Planner, tool discovery and gateway callbacks"},
    "Actual MaiBot source backend and SDK runtime (windows-latest)": {
        "Build the actual backend with its pinned runtime dependencies",
        "Exercise real Host, Planner, tool discovery and gateway callbacks"},
    "Build and install the complete Windows source suite": {
        "Build vendored frontends and backends, install into one folder",
        "Verify actual installed source products without account login",
        "Exercise installed LLBot manager and local plugins without QQ login",
        "Exercise private Git, FFmpeg, ffprobe and actual AstrBot media processing",
        "Exercise installed AstrBot Agent, generated credentials and Q-PET tools",
        "Exercise installed MaiBot Host, Planner and duplex Q-PET gateway",
        "Exercise actual Q-PET, MaiBot and AstrBot as one desktop chain",
        "Update a real installed generation and roll back while preserving private data",
        "Move the complete project, repair paths and run actual components again"},
}


class PreviewFailure(UpdateError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def _plain(path: Path) -> Path:
    path = Path(os.path.abspath(path))
    for parent in (path, *path.parents):
        if parent.exists() or parent.is_symlink():
            item = parent.lstat()
            if stat.S_ISLNK(item.st_mode) or getattr(item, "st_file_attributes", 0) & 0x400:
                raise PreviewFailure("preview_changed")
    return path


def _read(path: Path, maximum=32 * 1024 * 1024):
    path = _plain(path)
    if not path.is_file() or path.stat().st_size > maximum:
        raise PreviewFailure("preview_changed")
    value = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(value, dict):
        raise PreviewFailure("preview_changed")
    return value


def _write(path: Path, value):
    manage.atomic_json(_plain(path), value)
    if os.name != "nt":
        path.chmod(0o600)


def _sha(value, code="ci_unverified"):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise PreviewFailure(code)
    return value


def _number(value):
    if type(value) is not int or value <= 0:
        raise PreviewFailure("ci_unverified")
    return value


def _object(value):
    return value if isinstance(value, dict) else {}


def verify_ci(client, commit: str, run_id: int) -> dict:
    """Verify the exact run attempt, required jobs and substantive steps."""
    commit, run_id = _sha(commit), _number(run_id)
    run = client.get_json(API + f"repos/{REPOSITORY}/actions/runs/{run_id}")
    if (not isinstance(run, dict) or run.get("id") != run_id or run.get("head_sha") != commit
            or run.get("path") != WORKFLOW or run.get("event") != "push" or run.get("head_branch") != "main"
            or _object(run.get("repository")).get("full_name") != REPOSITORY
            or _object(run.get("head_repository")).get("full_name") != REPOSITORY
            or run.get("status") != "completed" or run.get("conclusion") != "success"):
        raise PreviewFailure("ci_unverified")
    attempt = _number(run.get("run_attempt"))
    jobs = []
    for page in range(1, 11):
        response = client.get_json(API + f"repos/{REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100&page={page}")
        if not isinstance(response, dict) or not isinstance(response.get("jobs"), list):
            raise PreviewFailure("ci_unverified")
        jobs.extend(response["jobs"])
        if len(response["jobs"]) < 100:
            if response.get("total_count") != len(jobs):
                raise PreviewFailure("ci_unverified")
            break
    else:
        raise PreviewFailure("ci_unverified")
    selected, proof = {}, []
    for job in jobs:
        if (not isinstance(job, dict) or job.get("run_id") != run_id or job.get("head_sha") != commit
                or job.get("run_attempt", attempt) != attempt or job.get("status") != "completed"
                or job.get("conclusion") != "success"):
            raise PreviewFailure("ci_unverified")
        name = job.get("name")
        if not isinstance(name, str) or name in selected:
            raise PreviewFailure("ci_unverified")
        selected[name] = job
        if name in REQUIRED_JOBS:
            steps = job.get("steps")
            if not isinstance(steps, list):
                raise PreviewFailure("ci_unverified")
            for expected in REQUIRED_JOBS[name]:
                matches = [step for step in steps if isinstance(step, dict) and step.get("name") == expected]
                if len(matches) != 1 or matches[0].get("status") != "completed" or matches[0].get("conclusion") != "success":
                    raise PreviewFailure("ci_unverified")
            proof.append({"id": _number(job.get("id")), "name": name, "steps": sorted(REQUIRED_JOBS[name])})
    if not set(REQUIRED_JOBS).issubset(selected):
        raise PreviewFailure("ci_unverified")
    # A rerun may start while job pages are being read. Bind the current attempt
    # again instead of accepting success from an obsolete attempt.
    fresh = client.get_json(API + f"repos/{REPOSITORY}/actions/runs/{run_id}")
    if (not isinstance(fresh, dict) or fresh.get("head_sha") != commit or fresh.get("run_attempt") != attempt
            or any(fresh.get(key) != run.get(key) for key in ("id", "path", "event", "head_branch", "repository", "head_repository"))
            or fresh.get("status") != "completed" or fresh.get("conclusion") != "success"):
        raise PreviewFailure("ci_unverified")
    return {"runId": run_id, "runAttempt": attempt, "url": f"https://github.com/{REPOSITORY}/actions/runs/{run_id}",
            "jobsDigest": _digest(sorted(proof, key=lambda row: row["name"]))}


def _ancestor(client, older: str, newer: str) -> None:
    if older == newer:
        return
    comparison = client.get_json(API + f"repos/{REPOSITORY}/compare/{older}...{newer}")
    if (not isinstance(comparison, dict) or comparison.get("status") not in {"ahead", "identical"}
            or _object(comparison.get("base_commit")).get("sha") != older
            or _object(comparison.get("merge_base_commit")).get("sha") != older):
        raise PreviewFailure("stable_diverged")


def stable_candidate(client, installed_commit: str) -> dict:
    """Use a successful main commit, never a release title or unproven tag."""
    installed_commit = _sha(installed_commit, "stable_diverged")
    ref = client.get_json(API + f"repos/{REPOSITORY}/git/ref/heads/main")
    if not isinstance(ref, dict) or _object(ref.get("object")).get("type") != "commit":
        raise PreviewFailure("ci_unverified")
    head = _sha(ref["object"].get("sha"))
    response = client.get_json(API + f"repos/{REPOSITORY}/actions/workflows/suite.yml/runs?branch=main&event=push&status=success&per_page=100&page=1")
    rows = response.get("workflow_runs") if isinstance(response, dict) else None
    if not isinstance(rows, list) or not rows:
        raise PreviewFailure("ci_unverified")
    # A workflow can claim success after a required job was skipped. Search a
    # bounded recent window for actual complete evidence instead of trusting
    # the newest green label or blocking access to the last verified version.
    for row in rows[:10]:
        try:
            commit = _sha(_object(row).get("head_sha"))
            evidence = verify_ci(client, commit, _number(row.get("id")))
        except PreviewFailure as error:
            if error.code != "ci_unverified": raise
            continue
        _ancestor(client, commit, head)
        _ancestor(client, installed_commit, commit)
        evidence.update(mainHeadCommit=head, usingPreviousVerified=commit != head)
        return {"commit": commit, "ci": evidence}
    raise PreviewFailure("ci_unverified")


def write_source(tree: dict, destination: Path, commit: str) -> None:
    """Materialize portable files plus a verified Git mode/provenance index."""
    validate_tree(tree)
    _sha(commit, "source_invalid")
    if _plain(destination).exists() or {"RELEASE-GIT-INDEX.json", "RELEASE-MANIFEST.json"}.intersection(tree):
        raise PreviewFailure("source_invalid")
    destination.mkdir(parents=True)
    index = {}
    for name, (mode, content) in sorted(tree.items()):
        target = _plain(destination / safe_path(name))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        if mode == "100755":
            target.chmod(0o755)
        index[name] = {"mode": mode, "blob": hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()}
    _write(destination / "RELEASE-GIT-INDEX.json", {"schemaVersion": 1, "commit": commit, "files": index})
    _write(destination / "RELEASE-MANIFEST.json", {"schemaVersion": 1, "commit": commit})


def source_records(tree):
    return {name: {"mode": mode, "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
            for name, (mode, content) in sorted(tree.items())}


def verify_source(source: Path, records: dict, *, commit: str | None = None, allow_build_outputs=False) -> dict:
    if not isinstance(records, dict) or not records:
        raise PreviewFailure("preview_changed")
    tree = {}
    for name, record in records.items():
        path = _plain(source / safe_path(name))
        if (not isinstance(record, dict) or record.get("mode") not in {"100644", "100755", "120000"}
                or not path.is_file() or path.stat().st_size != record.get("bytes")):
            raise PreviewFailure("preview_changed")
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != record.get("sha256"):
            raise PreviewFailure("preview_changed")
        tree[name] = record["mode"], content
    manifest = _read(source / "RELEASE-MANIFEST.json")
    index = _read(source / "RELEASE-GIT-INDEX.json")
    revision = _sha(manifest.get("commit"), "preview_changed")
    expected_index = {name: {"mode": mode,
        "blob": hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()}
        for name, (mode, content) in sorted(tree.items())}
    if (commit is not None and revision != commit or manifest != {"schemaVersion": 1, "commit": revision}
            or index != {"schemaVersion": 1, "commit": revision, "files": expected_index}):
        raise PreviewFailure("preview_changed")
    if not allow_build_outputs:
        expected = set(records) | {"RELEASE-GIT-INDEX.json", "RELEASE-MANIFEST.json"}
        actual = set()
        for path in source.rglob("*"):
            _plain(path)
            if path.is_file(): actual.add(path.relative_to(source).as_posix())
        if actual != expected:
            raise PreviewFailure("preview_changed")
    return tree


def risk(files, channel):
    names = [row["path"].lower() for row in files]
    reasons = []
    if channel == "advanced": reasons.append("直接上游候选尚未通过 Q-PET 云端整套 CI，必须本机构建和契约测试通过后切换。")
    if any(any(part in name for part in ("license", "notice", "copying")) for name in names):
        reasons.append("变更包含许可证或第三方声明，需要核对相应授权边界。")
    if any(name.startswith(("panel/", "desktop/", "tools/", "deploy/")) for name in names):
        reasons.append("变更涉及 Q-PET 本体、安装或运行接口，将构建独立程序代际并验证重启。")
    return ("high" if channel == "advanced" or any("授权" in item for item in reasons) else "medium" if reasons else "low"), reasons


class PreviewManager:
    def __init__(self, transaction, snapshot_source, client=None, clock=None):
        self.tx = transaction
        self.anchor, self.home = _plain(transaction.anchor), _plain(transaction.home)
        self.snapshot_source = snapshot_source
        self.client = client or OfficialClient(self.anchor / "cache/local-upstream")
        self.clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))

    def capture(self, destination):
        self.snapshot_source(_plain(Path(self.tx.old_state["repository"])), destination)
        return read_git_tree(destination, "HEAD", isolated=True)

    def create(self, channel):
        if channel not in {"stable", "advanced"} or not ID.fullmatch(self.tx.job):
            raise PreviewFailure("preview_required")
        directory = _plain(self.anchor / "updates/previews" / self.tx.job)
        if directory.exists(): raise PreviewFailure("preview_changed")
        directory.mkdir(parents=True)
        if os.name != "nt": directory.chmod(0o700)
        base = directory / "base"
        old_tree = self.capture(base)
        source, ci, upstream = directory / "source", None, None
        if channel == "stable":
            selected = stable_candidate(self.client, self.tx.report["fromCommit"])
            commit, ci = selected["commit"], selected["ci"]
            original, _ = snapshot(self.client, REPOSITORY, self.tx.report["fromCommit"], [])
            if tree_digest(original) != tree_digest(old_tree):
                raise PreviewFailure("source_modified")
            tree, _ = snapshot(self.client, REPOSITORY, commit, [])
        else:
            policy, lock = manage.load_configuration(base)
            checked = manage.check(base, self.client, policy, lock)
            upstream = [{key: row.get(key) for key in ("id", "candidateVersion", "candidateCommit")}
                        for row in checked["lastSuccess"]["components"]]
            worktree = directory / "prepared"
            if any(row["status"] == "available" for row in checked["lastSuccess"]["components"]):
                prepared = manage.prepare(base, self.client, policy, lock, checked, worktree,
                                           "automation/upstream-local-" + self.tx.job)
                if prepared.get("stage", {}).get("status") != "ready": raise PreviewFailure("prepare_failed")
                git(worktree, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "Previewed local upstream candidate", isolated=True)
                commit = git(worktree, "rev-parse", "HEAD", isolated=True).stdout.decode().strip()
                tree = read_git_tree(worktree, "HEAD", isolated=True)
            else:
                commit, tree = self.tx.report["fromCommit"], old_tree
        write_source(tree, source, commit)
        changed = manage.patch_summary(old_tree, tree)
        if len(changed) > MAX_FILES: raise PreviewFailure("preview_too_large")
        at = self.clock()
        level, reasons = risk(changed, channel)
        public = {"id": self.tx.job, "channel": channel, "fromCommit": self.tx.report["fromCommit"],
                  "candidateCommit": commit, "createdAt": at.isoformat(), "expiresAt": (at + TTL).isoformat(),
                  "riskLevel": level, "reasons": reasons, "files": changed, "ci": ci}
        if len(canonical(public)) > MAX_PUBLIC_BYTES: raise PreviewFailure("preview_too_large")
        record = {"schemaVersion": 1, "public": public, "binding": {
            "anchor": str(self.anchor), "home": str(self.home), "active": str(self.tx.old),
            "data": str(getattr(self.tx, "data_home", self.home)),
            "source": self.tx.old_state["repository"], "baseTreeSha256": tree_digest(old_tree)},
            "files": source_records(tree), "upstream": upstream}
        record["digest"] = _digest(record)
        _write(directory / "preview.json", record)
        result = {**public, "digest": record["digest"]}
        _write(self.anchor / PREVIEW_STATE, {"schemaVersion": 1, "preview": result})
        return result

    def validate(self, preview_id, expected_digest, confirm_advanced):
        if (not isinstance(preview_id, str) or not ID.fullmatch(preview_id)
                or not isinstance(expected_digest, str) or not DIGEST.fullmatch(expected_digest)):
            raise PreviewFailure("preview_required")
        current = _read(self.anchor / PREVIEW_STATE).get("preview", {})
        if current.get("id") != preview_id or current.get("digest") != expected_digest:
            raise PreviewFailure("preview_changed")
        directory = _plain(self.anchor / "updates/previews" / preview_id)
        record = _read(directory / "preview.json")
        recorded_digest = record.pop("digest", None)
        if recorded_digest != expected_digest or _digest(record) != expected_digest or record.get("schemaVersion") != 1:
            raise PreviewFailure("preview_changed")
        public, binding = record["public"], record["binding"]
        try:
            created, expires = (dt.datetime.fromisoformat(public[key]) for key in ("createdAt", "expiresAt"))
            if (created.tzinfo is None or expires.tzinfo is None or expires - created != TTL
                    or self.clock() < created - dt.timedelta(minutes=1) or self.clock() >= expires):
                raise PreviewFailure("preview_expired")
        except (ValueError, TypeError):
            raise PreviewFailure("preview_expired") from None
        if (public.get("id") != preview_id or public.get("fromCommit") != self.tx.report["fromCommit"]
                or binding.get("anchor") != str(self.anchor) or binding.get("home") != str(self.home)
                or binding.get("data") != str(getattr(self.tx, "data_home", self.home))
                or binding.get("active") != str(self.tx.old) or binding.get("source") != self.tx.old_state["repository"]):
            raise PreviewFailure("preview_changed")
        if public.get("channel") == "advanced" and confirm_advanced is not True:
            raise PreviewFailure("advanced_confirmation_required")
        if public.get("channel") not in {"stable", "advanced"}:
            raise PreviewFailure("preview_changed")
        used = directory / "consumed.json"
        if used.exists() and _read(used).get("jobId") != self.tx.job:
            raise PreviewFailure("preview_changed")
        tree = verify_source(directory / "source", record["files"], commit=public["candidateCommit"])
        with tempfile.TemporaryDirectory(prefix="qpet-preview-check-", dir=directory) as temporary:
            base = Path(temporary) / "base"
            current_tree = self.capture(base)
            if tree_digest(current_tree) != binding["baseTreeSha256"]:
                raise PreviewFailure("preview_changed")
            if public["channel"] == "stable":
                fresh = stable_candidate(self.client, public["fromCommit"])
                if fresh["commit"] != public["candidateCommit"] or fresh["ci"] != public["ci"]:
                    raise PreviewFailure("preview_changed")
            else:
                policy, lock = manage.load_configuration(base)
                fresh = manage.check(base, self.client, policy, lock)
                candidates = [{key: row.get(key) for key in ("id", "candidateVersion", "candidateCommit")}
                              for row in fresh["lastSuccess"]["components"]]
                if candidates != record["upstream"]: raise PreviewFailure("preview_changed")
        if manage.patch_summary(current_tree, tree) != public["files"]:
            raise PreviewFailure("preview_changed")
        record["digest"] = recorded_digest
        return record

    def stage(self, record):
        public = record["public"]
        directory = _plain(self.anchor / "updates/previews" / public["id"])
        tree = verify_source(directory / "source", record["files"], commit=public["candidateCommit"])
        write_source(tree, self.tx.source, public["candidateCommit"])
        _write(directory / "consumed.json", {"jobId": self.tx.job, "digest": record["digest"]})
        self.tx.report.update(toCommit=public["candidateCommit"], channel=public["channel"],
                              preview={**public, "digest": record["digest"]})
        return {"stage": {"status": "ready"}}
