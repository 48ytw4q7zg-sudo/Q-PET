"""Transactional local upstream updates for an installed Windows source suite.

The stable installation is an anchor. Candidate source and runtimes are built
beside it, never over it. A single atomic pointer publishes a health-checked
generation; a durable journal permits recovery after a killed worker/reboot.
No private configuration or process output is included in the public report.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import ExitStack, contextmanager
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from typing import Callable

import manage
from upstream_lib import Blocked, OfficialClient, UpdateError, git, safe_path, snapshot, read_git_tree, tree_digest, git_blob_sha
import stable_release
from suite_program import ProgramError, current_owner, prepare as prepare_program, switch as switch_program, recover_desktop_directory

JOB = re.compile(r"[0-9a-f]{32}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
TOTAL_SECONDS = 7200
REPORT = "state/local-upstream-update.json"
POINTER = "state/local-upstream-active.json"
JOURNAL = "state/local-upstream-transaction.json"
TERMINAL = {"completed", "rolled_back", "recovered", "failed", "conflict", "no_updates", "preview_ready"}
PLAN_PROTOCOL = 1
WHOLE_SUITE_PROTOCOL = 1
PLAN_FILE = "plan.json"
PLAN_SECONDS = 24 * 60 * 60
PLAN_BYTE_LIMIT = 1536 * 1024  # Keep the full public report within its 2 MiB worker limit.
SKIP_ROOT = {"runtime", "control", "cache", "updates", "apps"}
MANAGED_STATE = {"owner.json", "install.json", "processes.json", "control.lock", "relocation-pending.json"}


class LocalFailure(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def plain(path: Path) -> Path:
    """Do not resolve links: rejecting them must precede every read or write."""
    path = Path(os.path.abspath(path))
    for parent in (path, *path.parents):
        if parent.exists() or parent.is_symlink():
            item = parent.lstat()
            if stat.S_ISLNK(item.st_mode) or getattr(item, "st_file_attributes", 0) & 0x400:
                raise LocalFailure("invalid_installation")
    return path


def read(path: Path, maximum: int = 2 * 1024 * 1024) -> dict:
    path = plain(path)
    if not path.is_file() or path.stat().st_size > maximum:
        raise LocalFailure("invalid_installation")
    result = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(result, dict):
        raise LocalFailure("invalid_installation")
    return result


def digest(path: Path) -> str:
    with plain(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def supervisor_identity() -> dict:
    import ctypes
    from ctypes import wintypes
    created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    library.GetCurrentProcess.restype = wintypes.HANDLE
    library.GetProcessTimes.argtypes = [wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4)]
    if not library.GetProcessTimes(library.GetCurrentProcess(), ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)):
        raise LocalFailure("internal_error")
    ticks = created.dwHighDateTime << 32 | created.dwLowDateTime
    seconds, fraction = divmod(ticks, 10_000_000)
    stamp = dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=seconds)
    return {"workerPid": os.getpid(), "workerStartedAt": stamp.strftime("%Y-%m-%dT%H:%M:%S") + f".{fraction:07d}+00:00",
            "deadlineAt": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=TOTAL_SECONDS)).isoformat()}


def atomic(path: Path, value: dict) -> None:
    plain(path)
    manage.atomic_json(path, value)
    if os.name != "nt":
        path.chmod(0o600)


def installed(root: Path, home: Path) -> dict:
    root, home = plain(root), plain(home)
    state = read(root / "state/install.json")
    owner = read(root / "state/owner.json")
    if (state.get("schemaVersion") != 1 or state.get("sourceMode") != "Vendor"
            or plain(Path(state.get("root", ""))) != root
            or plain(Path(state.get("qpetHome", ""))) != home
            or owner.get("application") != "Q-PET Suite" or owner.get("schemaVersion") != 1
            or (root / "state/relocation-pending.json").exists()):
        raise LocalFailure("invalid_installation")
    return state


def panel_data_home(home: Path, anchor: Path, configured: str | None = None) -> Path:
    """Validate the panel's explicit data override without moving user data."""
    value = os.environ.get("Q_PET_DATA_DIR", "") if configured is None else configured
    if not value:
        return home
    try:
        if not Path(value).is_absolute() or any(char in value for char in ("\0", "\r", "\n")):
            raise LocalFailure("external_data_unverified")
        data = plain(Path(value))
        if not data.is_dir() or data == Path(data.anchor):
            raise LocalFailure("external_data_unverified")
        # These directories contain switchable program files, not the stable
        # panel data subtree. A backup alone cannot keep a relocated data path
        # usable when desktop is atomically replaced during a whole update.
        if any(data.is_relative_to(home / name) for name in (
                "desktop", ".desktop-program-old", ".desktop-program-next", "program-generations", "builds")):
            raise LocalFailure("external_data_unverified")
        if not data.is_relative_to(home) and (data.is_relative_to(anchor) or anchor.is_relative_to(data)):
            raise LocalFailure("external_data_unverified")
        return data
    except (OSError, ValueError, LocalFailure):
        raise LocalFailure("external_data_unverified") from None


def generation_root(anchor: Path, value: str, home: Path) -> Path:
    root = plain(Path(value))
    if root == anchor:
        installed(root, home)
        return root
    generation = root.parent.name
    if not JOB.fullmatch(generation) or root != anchor / "updates" / generation / "suite":
        raise LocalFailure("invalid_installation")
    record = installed(root, home)
    owner = read(root / "state/local-upstream-owner.json")
    if (record.get("localUpdateRoot") != str(anchor) or owner.get("schemaVersion") != 1
            or owner.get("anchorRoot") != str(anchor) or owner.get("generation") != generation):
        raise LocalFailure("invalid_installation")
    return root


def active_root(anchor: Path, home: Path) -> Path:
    installed(anchor, home)
    path = anchor / POINTER
    if not path.exists():
        return anchor
    pointer = read(path)
    generation = pointer.get("generation", "")
    if (pointer.get("schemaVersion") != 1 or pointer.get("anchorRoot") != str(anchor)
            or pointer.get("qpetHome") != str(home) or not JOB.fullmatch(generation)
            or pointer.get("activeRoot") != str(anchor / "updates" / generation / "suite")):
        raise LocalFailure("invalid_installation")
    return generation_root(anchor, pointer["activeRoot"], home)


@contextmanager
def exclusive(path: Path):
    path = plain(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        stream = path.open("a+b")
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            if stream.read(1) == b"":
                stream.write(b"\0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        if "stream" in locals():
            stream.close()
        raise LocalFailure("update_busy") from None
    try:
        yield
    finally:
        stream.close()


class LifecycleLocks:
    """Keep every participating generation locked through activation/recovery.

    The supervisor owns the anchor lock across worker termination. A replacement
    worker must reacquire generation locks without waiting: another lifecycle
    command may have acquired one during handoff, so recovery must then stop
    before touching either installation, its processes or the activation pointer.
    """
    def __init__(self, anchor: Path, home: Path, *, anchor_held: bool = False):
        self.anchor, self.home = plain(anchor), plain(home)
        self.anchor_held = anchor_held
        self.stack = ExitStack()
        self.roots: set[Path] = set()
        self.entered = False

    def __enter__(self):
        if self.entered:
            raise LocalFailure("update_busy")
        self.entered = True
        if self.anchor_held:
            self.roots.add(self.anchor)
        try:
            self.hold(self.anchor)
        except BaseException:
            self.close()
            raise
        return self

    def hold(self, *roots: Path):
        if not self.entered:
            raise LocalFailure("invalid_installation")
        for root in roots:
            root = generation_root(self.anchor, str(root), self.home)
            if root not in self.roots:
                self.stack.enter_context(exclusive(root / "state/control.lock"))
                self.roots.add(root)

    def close(self):
        self.stack.close()
        self.roots.clear()
        self.entered = False

    def __exit__(self, *_):
        self.close()


def files(root: Path):
    """Enumerate ordinary files, including unknown user data, without links."""
    if not root.exists():
        return
    for directory, names, leaves in os.walk(plain(root), followlinks=False):
        for name in names + leaves:
            path = plain(Path(directory) / name)
            if path.is_file():
                yield path
            elif not path.is_dir():
                raise LocalFailure("data_copy_failed")


def copy_verified(source: Path, destination: Path) -> tuple[str, int]:
    source, destination = plain(source), plain(destination)
    before = digest(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    if digest(destination) != before or digest(source) != before:
        raise LocalFailure("data_copy_failed")
    return before, source.stat().st_size


def source_modes(source: Path, names: set[str]) -> dict[str, str]:
    modes = {}
    if (source / ".git").exists():
        top = git(source, "rev-parse", "--show-toplevel", isolated=True).stdout.decode().strip()
        # Git expands Windows 8.3 names such as RUNNER~1 while Python may
        # retain them. Reject links first, then compare directory identity.
        if not plain(Path(top)).samefile(source):
            raise LocalFailure("source_invalid")
        raw = git(source, "-c", "core.fsmonitor=false", "ls-files", "--stage", "-z", isolated=True).stdout
        for entry in raw.split(b"\0"):
            if not entry:
                continue
            metadata, name = entry.split(b"\t", 1)
            mode, _, stage = metadata.decode("ascii").split()
            name = name.decode("utf-8")
            if stage != "0" or mode not in {"100644", "100755", "120000"}:
                raise LocalFailure("source_invalid")
            modes[name] = mode
    elif (source / "RELEASE-GIT-INDEX.json").exists():
        index = read(source / "RELEASE-GIT-INDEX.json", 32 * 1024 * 1024)
        manifest = read(source / "RELEASE-MANIFEST.json")
        if (index.get("schemaVersion") != 1 or not COMMIT.fullmatch(index.get("commit", ""))
                or index["commit"] != manifest.get("commit") or not isinstance(index.get("files"), dict)):
            raise LocalFailure("source_invalid")
        for name, record in index["files"].items():
            if not isinstance(record, dict) or record.get("mode") not in {"100644", "100755", "120000"} or not COMMIT.fullmatch(record.get("blob", "")):
                raise LocalFailure("source_invalid")
            modes[name] = record["mode"]
    else:
        # The legacy Q-PET ZIP predates a mode index and contained regular
        # files. Preserve filesystem execute bits when available; new releases
        # always carry the exact Git modes, including Windows link placeholders.
        return {name: "100755" if plain(source / name).stat().st_mode & 0o111 else "100644" for name in names}
    if set(modes) != names:
        raise LocalFailure("source_invalid")
    return modes


def blob_digest(path: Path) -> str:
    value = hashlib.sha1(b"blob " + str(path.stat().st_size).encode() + b"\0")
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def source_snapshot(source: Path, destination: Path) -> str:
    """Import only the public resource ledger into an independent local Git repo.

    This is also the ZIP path: no .git, credential helper, remote, user Git
    settings, ignored runtime files or outer repository is copied or consulted.
    Changed source bytes are retained as the local side of the three-way merge.
    """
    source, destination = plain(source), plain(destination)
    ledger = plain(source / "SHA256SUMS.txt")
    if destination.exists() or ledger.stat().st_size > 8 * 1024 * 1024:
        raise LocalFailure("source_invalid")
    entries, seen = [], set()
    for line in ledger.read_text("utf-8").splitlines():
        checksum, separator, name = line.partition("  ")
        if not separator or not re.fullmatch(r"[0-9a-f]{64}", checksum):
            raise LocalFailure("source_invalid")
        safe_path(name)
        parts = Path(name).parts
        if (name.casefold() in seen or any(part.casefold() in {".git", ".runtime", ".venv", "__pycache__", "node_modules"} for part in parts)
                or any(part.casefold() == ".env" or part.casefold().startswith(".env.") and part.casefold() not in {".env.example", ".env.template"} for part in parts)
                or name in {"deploy/suite.json", "SHA256SUMS.txt"} or name.startswith("deploy/local/")):
            raise LocalFailure("source_invalid")
        seen.add(name.casefold())
        entries.append(name)
    required = {"tools/Install-QPetSuite.ps1", "tools/upstream/manage.py", "deploy/components.lock.json", "deploy/upstream-policy.json"}
    if not required.issubset(entries) or len(entries) > 100_000:
        raise LocalFailure("source_invalid")
    names = set(entries) | {"SHA256SUMS.txt"}
    modes = source_modes(source, names)
    destination.mkdir(parents=True)
    for name in sorted(names):
        origin, target = source / name, destination / name
        if modes[name] == "120000":
            plain(origin.parent)
            payload = os.readlink(origin).encode("utf-8") if origin.is_symlink() else plain(origin).read_bytes()
            text = payload.decode("utf-8")
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), text))
            if (not text or text.startswith("/") or "\\" in text or ":" in text or "\0" in text
                    or resolved in {".", ".."} or resolved.startswith("../")):
                raise LocalFailure("source_invalid")
            target.parent.mkdir(parents=True, exist_ok=True)
            # Stage a portable placeholder, then restore its exact Git mode.
            target.write_bytes(payload)
        else:
            copy_verified(origin, target)
    git(destination, "init", "--quiet", "--initial-branch=local-base", isolated=True)
    git(destination, "config", "core.autocrlf", "false", isolated=True)
    git(destination, "config", "core.longpaths", "true", isolated=True)
    git(destination, "config", "core.filemode", "false", isolated=True)
    git(destination, "config", "core.symlinks", "false", isolated=True)
    git(destination, "add", "--force", "--all", isolated=True)
    restored = bytearray()
    for entry in git(destination, "ls-files", "--stage", "-z", isolated=True).stdout.split(b"\0"):
        if not entry:
            continue
        metadata, name_bytes = entry.split(b"\t", 1)
        _, blob, stage = metadata.decode("ascii").split()
        name = name_bytes.decode("utf-8")
        if stage != "0" or name not in modes or blob != blob_digest(destination / name):
            raise LocalFailure("source_invalid")
        restored.extend(modes[name].encode() + b" " + blob.encode() + b"\t" + name_bytes + b"\0")
    git(destination, "update-index", "-z", "--index-info", data=bytes(restored), isolated=True)
    # A fresh local base contains actual current source bytes. It does not
    # pretend that locally changed source still matches an old release SHA.
    git(destination, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "Local installed source snapshot", isolated=True)
    return git(destination, "rev-parse", "HEAD", isolated=True).stdout.decode().strip()


def source_commit(state: dict) -> str:
    value = state.get("repositoryCommit", "")
    if isinstance(value, str) and COMMIT.fullmatch(value):
        return value
    manifest = Path(state.get("repository", "")) / "RELEASE-MANIFEST.json"
    if manifest.is_file():
        value = read(manifest).get("commit", "")
        if isinstance(value, str) and COMMIT.fullmatch(value):
            return value
    return ""


def plan_digest(plan: dict) -> str:
    return hashlib.sha256(json.dumps({key: value for key, value in plan.items() if key != "planHash"},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def verified_resource_tree(tree: dict) -> None:
    """Verify the committed source ledger without executing downloaded code."""
    try:
        entries = {}
        for line in tree["SHA256SUMS.txt"][1].decode("utf-8").splitlines():
            checksum, separator, name = line.partition("  ")
            safe_path(name)
            if (not separator or not re.fullmatch(r"[0-9a-f]{64}", checksum) or name in entries
                    or name not in tree or hashlib.sha256(tree[name][1]).hexdigest() != checksum):
                raise LocalFailure("source_invalid")
            entries[name] = checksum
        if set(entries) | {"SHA256SUMS.txt"} != set(tree):
            raise LocalFailure("source_invalid")
    except (KeyError, UnicodeError, ValueError):
        raise LocalFailure("source_invalid") from None


def require_plan_protocol(tree: dict) -> None:
    # A stable switch must not replace the controller with a pre-preview
    # version that would reject the still-running panel's confirmation API.
    try:
        module = ast.parse(tree["tools/upstream/local_update.py"][1])
        versions = [node.value.value for node in module.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "PLAN_PROTOCOL" for target in node.targets)
                    and isinstance(node.value, ast.Constant)]
        if versions != [PLAN_PROTOCOL]:
            raise LocalFailure("updater_unsupported")
    except (KeyError, SyntaxError, UnicodeError):
        raise LocalFailure("updater_unsupported") from None


def require_whole_suite_protocol(tree: dict) -> None:
    """Do not execute a historic installer that writes directly to live data."""
    try:
        module = ast.parse(tree["tools/upstream/local_update.py"][1])
        versions = [node.value.value for node in module.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "WHOLE_SUITE_PROTOCOL" for target in node.targets)
                    and isinstance(node.value, ast.Constant)]
        if versions != [WHOLE_SUITE_PROTOCOL] or b"[switch]$StageQPet" not in tree["tools/Install-QPetSuite.ps1"][1]:
            raise LocalFailure("updater_unsupported")
    except (KeyError, SyntaxError, UnicodeError):
        raise LocalFailure("updater_unsupported") from None


def program_commit(anchor: Path, home: Path, state: dict) -> str:
    # Component-only generations change repositoryCommit without rebuilding
    # Q-PET. The original anchor is the fallback for pre-provenance installs.
    value = state.get("qpetProgramCommit") or source_commit(installed(anchor, home))
    if not isinstance(value, str) or not COMMIT.fullmatch(value):
        raise LocalFailure("invalid_installation")
    return value


def write_verified_source(tree: dict, destination: Path, commit: str) -> None:
    """Portable source checkout with a Git index binding every immutable blob."""
    if destination.exists(): raise LocalFailure("source_invalid")
    destination.mkdir(parents=True)
    for name, (mode, payload) in tree.items():
        target = destination / safe_path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)  # Links stay portable, inert placeholders.
        if mode == "100755": target.chmod(0o755)
    atomic(destination / "RELEASE-MANIFEST.json", {"schemaVersion": 1, "commit": commit, "sourceMode": "Vendor"})
    atomic(destination / "RELEASE-GIT-INDEX.json", {"schemaVersion": 1, "commit": commit,
        "files": {name: {"mode": mode, "blob": git_blob_sha(payload)} for name, (mode, payload) in tree.items()}})


def candidate_versions(before: dict, after: dict) -> list[dict]:
    rows = []
    for ident in manage.ORDER:
        old, new = before.get("components", {}).get(ident, {}), after.get("components", {}).get(ident, {})
        if not new: continue
        rows.append({"id": ident, "fromVersion": old.get("version", ""), "toVersion": new.get("version", ""),
                     "fromCommit": old.get("sourceCommit", ""), "toCommit": new.get("sourceCommit", "")})
    return rows


def candidates(report: dict) -> list[dict]:
    return [{key: row[key] for key in ("id", "candidateVersion", "candidateCommit")}
            for row in report["lastSuccess"]["components"]]


def personal_files(root: Path):
    for child in root.iterdir():
        plain(child)
        if child.name in SKIP_ROOT:
            continue
        for path in ([child] if child.is_file() else files(child)):
            relative = path.relative_to(root)
            if relative.parts[0] == "state" and (path.name in MANAGED_STATE or path.name.startswith(("installed-", "local-upstream-"))):
                continue
            yield path, relative


def require_preserved(before, after) -> None:
    """Every existing personal setting must survive, including unknown fields.

    A new version may add defaults. It may not silently drop or alter a saved
    key, account, scope, persona, capability, native choice, or future setting.
    Original files also remain in the stopped generation and hashed backup.
    """
    if isinstance(before, dict) and isinstance(after, dict):
        for key, value in before.items():
            if key not in after:
                raise LocalFailure("configuration_failed")
            require_preserved(value, after[key])
    elif type(before) is not type(after) or before != after:
        raise LocalFailure("configuration_failed")


def plugin_sources(root: Path, state: dict) -> dict[Path, str]:
    result = {}
    for field in ("astrbotBridge", "maibotBridge"):
        value = state.get("paths", {}).get(field)
        if not value:
            raise LocalFailure("invalid_installation")
        directory = plain(Path(value))
        if not directory.is_relative_to(root / "instances"):
            raise LocalFailure("invalid_installation")
        marker = read(directory / ".qpet-managed.json")
        for name, checksum in marker.get("files", {}).items():
            safe_path(name)
            result[directory / name] = checksum
    source = plain(Path(state["repository"]))
    spec = read(source / "deploy/components.lock.json")["components"]["maiOneBot"]
    directory = root / "instances/maibot/plugins" / safe_path(spec["pluginDirectory"])
    for path in files(source / "vendor/maibot-onebot"):
        relative = path.relative_to(source / "vendor/maibot-onebot")
        if not any(part in {"__pycache__", ".git", "node_modules", ".venv"} for part in relative.parts) and path.suffix not in {".pyc", ".pyo"}:
            result[directory / relative] = digest(path)
    return result


def preserve_personal(old: Path, new: Path, home: Path, backup: Path, data_home: Path | None = None) -> dict:
    """Copy stopped user data exactly and retain an independently verified copy.

    Existing managed plugin source is overlaid with verified candidate code.
    A locally edited managed source file blocks the update instead of silently
    replacing it; custom plugins/settings/database/session files are copied.
    """
    old_state, new_state = installed(old, home), installed(new, home)
    old_plugins, new_plugins = plugin_sources(old, old_state), plugin_sources(new, new_state)
    for path, checksum in old_plugins.items():
        if not path.is_file() or digest(path) != checksum:
            raise LocalFailure("configuration_failed")
    new_plugin_bytes = {path: path.read_bytes() for path in new_plugins}
    # A newly managed source path may collide with existing untracked plugin
    # configuration/data. It is not an old managed file we may replace. Refuse
    # the switch instead of silently overwriting it after copying personal data.
    old_managed = set(old_plugins)
    for field in ("astrbotBridge", "maibotBridge"):
        old_managed.add(Path(old_state["paths"][field]) / ".qpet-managed.json")
        marker = Path(new_state["paths"][field]) / ".qpet-managed.json"
        new_plugin_bytes[marker] = plain(marker).read_bytes()
    for path, content in new_plugin_bytes.items():
        previous = plain(old / path.relative_to(new))
        if previous not in old_managed and previous.exists():
            if not previous.is_file() or previous.read_bytes() != content:
                raise LocalFailure("configuration_failed")
    items = list(personal_files(old))
    qpet_items = list(files(home))
    data_items = [] if data_home is None or data_home.is_relative_to(home) else [
        path for path in files(data_home) if not path.is_relative_to(home)]
    needed = sum(path.stat().st_size for path, _ in items) * 2 + sum(path.stat().st_size for path in qpet_items + data_items)
    if shutil.disk_usage(new).free < needed + 256 * 1024 * 1024:
        raise LocalFailure("data_copy_failed")
    inventory = {"suite": {}, "qpet": {}, "llbot": {}}
    for path, relative in items:
        checksum, size = copy_verified(path, backup / "suite" / relative)
        copy_verified(backup / "suite" / relative, new / relative)
        inventory["suite"][relative.as_posix()] = {"sha256": checksum, "bytes": size}
    # The Q-PET home stays in place. Its full stopped snapshot includes unknown
    # files as well as settings, chats, session references and desktop profiles.
    for path in qpet_items:
        relative = path.relative_to(home)
        checksum, size = copy_verified(path, backup / "qpet" / relative)
        inventory["qpet"][relative.as_posix()] = {"sha256": checksum, "bytes": size}
    if data_home is not None and not data_home.is_relative_to(home):
        inventory["data"] = {}
        for path in data_items:
            relative = path.relative_to(data_home)
            checksum, size = copy_verified(path, backup / "data" / relative)
            inventory["data"][relative.as_posix()] = {"sha256": checksum, "bytes": size}
    old_core = plain(Path(old_state["paths"]["llbot"]).parent)
    new_core = plain(Path(new_state["paths"]["llbot"]).parent)
    if not old_core.is_relative_to(old / "apps") or not new_core.is_relative_to(new / "apps"):
        raise LocalFailure("invalid_installation")
    managed = read(old_core.parent.parent / "artifacts.sha256.json", 32 * 1024 * 1024)
    for relative, checksum in managed.items():
        path = plain(old_core / safe_path(relative))
        if not path.is_file() or digest(path) != checksum:
            # Deleting a managed file is also a local modification; preserve
            # that decision in the old generation and require explicit review.
            raise LocalFailure("configuration_failed")
    for path in files(old_core):
        relative = path.relative_to(old_core)
        if relative.as_posix() in managed:
            continue
        checksum, size = copy_verified(path, backup / "llbot" / relative)
        if (new_core / relative).exists() and digest(new_core / relative) != checksum:
            raise LocalFailure("configuration_failed")
        copy_verified(backup / "llbot" / relative, new_core / relative)
        inventory["llbot"][relative.as_posix()] = {"sha256": checksum, "bytes": size}
    for path in old_plugins:
        target = new / path.relative_to(old)
        if target not in new_plugins and target.exists():
            target.unlink()
    for path, content in new_plugin_bytes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    atomic(backup / "inventory.json", inventory)
    return {"backupVerified": True, "personalFilesPreserved": sum(len(items) for items in inventory.values())}


def retain_backups(anchor: Path, home: Path, keep: int = 3) -> dict:
    """Retain N completed snapshots, pruning only proven redundant backup children.

    Interrupted, changed, unrecognized and unique snapshots remain. Live panel
    data is mutable after activation, so it is never the sole proof that an old
    snapshot is redundant. Program and component generations are never removed.
    """
    if type(keep) is not int or not 1 <= keep <= 100:
        raise ValueError("Invalid backup retention count")
    updates = plain(anchor / "updates")
    current = active_root(anchor, home)
    candidates, protected = [], []
    for directory in sorted(updates.iterdir()) if updates.exists() else []:
        if not JOB.fullmatch(directory.name):
            continue
        backup = directory / "backup"
        if not backup.exists() and not backup.is_symlink():
            continue
        try:
            plain(backup)
            receipt = read(directory / "completion.json")
            if (receipt.get("schemaVersion") != 1 or receipt.get("kind") != "qpet-local-update-backup"
                    or receipt.get("jobId") != directory.name or receipt.get("anchorRoot") != str(anchor)
                    or receipt.get("qpetHome") != str(home) or receipt.get("status") != "completed"
                    or receipt.get("nextRoot") != str(directory / "suite")
                    or receipt.get("inventorySha256") != digest(backup / "inventory.json")):
                raise LocalFailure("data_copy_failed")
            generation_root(anchor, receipt["nextRoot"], home)
            stamp = dt.datetime.fromisoformat(receipt["retainedAt"].replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                raise ValueError("Unbound backup timestamp")
            original = generation_root(anchor, receipt["oldRoot"], home)
            state = installed(original, home)
            core = plain(Path(state["paths"]["llbot"]).parent)
            if not core.is_relative_to(original / "apps"):
                raise LocalFailure("invalid_installation")
            inventory = read(backup / "inventory.json", 32 * 1024 * 1024)
            if set(inventory) not in ({"suite", "qpet", "llbot"}, {"suite", "qpet", "llbot", "data"}):
                raise LocalFailure("data_copy_failed")
            if "data" in inventory:
                value = receipt.get("dataRoot", "")
                if not isinstance(value, str) or not value:
                    raise LocalFailure("data_copy_failed")
                panel_data_home(home, anchor, value)
            # Only stopped retained generations may stand in for another
            # backup. Shared home and external data can change while apps run.
            roots = {"suite": original, "llbot": core} if original != current else {}
            entries = {}
            for group, values in inventory.items():
                if not isinstance(values, dict):
                    raise LocalFailure("data_copy_failed")
                for name, identity in values.items():
                    safe_path(name)
                    if (not isinstance(identity, dict) or type(identity.get("bytes")) is not int or identity["bytes"] < 0
                            or not isinstance(identity.get("sha256"), str)
                            or not re.fullmatch(r"[a-f0-9]{64}", identity["sha256"])):
                        raise LocalFailure("data_copy_failed")
                    entries[f"{group}/{name}"] = identity
            actual = {path.relative_to(backup).as_posix() for path in files(backup)}
            if actual != set(entries) | {"inventory.json"}:
                raise LocalFailure("data_copy_failed")
            candidates.append((stamp, directory.name, backup, entries, roots))
        except (LocalFailure, UpdateError, OSError, ValueError, KeyError, TypeError):
            protected.append(backup)
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    kept, removed = candidates[:keep], 0
    for _, _, backup, entries, roots in candidates[keep:]:
        redundant = True
        try:
            for name, identity in entries.items():
                original_backup = plain(backup / name)
                if (not original_backup.is_file() or original_backup.stat().st_size != identity["bytes"]
                        or digest(original_backup) != identity["sha256"]):
                    redundant = False
                    break
                group, relative = name.split("/", 1)
                locations = [roots[group] / relative] if group in roots else []
                locations.extend(other[2] / name for other in kept if other[3].get(name) == identity)
                found = False
                for location in locations:
                    plain(location)
                    if (location.is_file() and location.stat().st_size == identity["bytes"]
                            and digest(location) == identity["sha256"]):
                        found = True
                        break
                if not found:
                    redundant = False
                    break
            if redundant:
                plain(backup)
                shutil.rmtree(backup)  # Only this verified backup child, never its generation or user originals.
                removed += 1
        except (LocalFailure, UpdateError, OSError, ValueError, KeyError, TypeError):
            redundant = False
        if not redundant:
            protected.append(backup)
    known = {value[2] for value in candidates}
    retained = len(candidates) + sum(item not in known for item in protected) - removed
    return {"backupRetention": keep, "backupsRetained": retained, "retentionProtected": retained > keep}


class WindowsRuntime:
    def __init__(self, anchor: Path, home: Path, deadline: float):
        self.anchor, self.home, self.deadline = anchor, home, deadline
        self.shell = str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")
        self.log_directory = None
        self.log_number = 0

    def run(self, argv: list[str], code: str, timeout: int = 1800, output: bool = False, log: bool = False) -> str:
        remaining = min(timeout, int(self.deadline - time.monotonic()))
        if remaining < 1:
            raise LocalFailure("timeout")
        environment = os.environ.copy()
        for key in tuple(environment):
            if key.upper().startswith("GIT_") or key.upper().endswith(("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")):
                environment.pop(key)
        environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        # Only clean-source build and synthetic fixture logs are retained. The
        # private-config/start/stop stages never log native output. Retention is
        # bounded in memory and on disk, and never exposed by the panel API.
        tail = bytearray()
        guard = threading.Lock()
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if output or log else subprocess.DEVNULL,
            stderr=subprocess.STDOUT if log else subprocess.DEVNULL, env=environment)
        def drain():
            try:
                while True:
                    chunk = process.stdout.read(16 * 1024)
                    if not chunk:
                        break
                    with guard:
                        tail.extend(chunk)
                        if len(tail) > 1024 * 1024:
                            del tail[:-1024 * 1024]
            except OSError:
                pass
        reader = threading.Thread(target=drain, daemon=True) if log else None
        if reader:
            reader.start()
        stdout = None
        try:
            if log:
                process.wait(timeout=remaining)
            else:
                stdout, _ = process.communicate(timeout=remaining)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
            process.wait(timeout=20)
            raise LocalFailure("timeout") from None
        finally:
            if reader:
                reader.join(timeout=5)
                if self.log_directory:
                    directory = plain(self.log_directory)
                    directory.mkdir(parents=True, exist_ok=True)
                    if os.name != "nt":
                        directory.chmod(0o700)
                    self.log_number += 1
                    destination = directory / f"{self.log_number:02d}-{code}.log"
                    with guard:
                        destination.write_bytes(tail)
                    if os.name != "nt":
                        destination.chmod(0o600)
        if process.returncode:
            raise LocalFailure(code)
        if output and len(stdout) > 16 * 1024:
            raise LocalFailure(code)
        return stdout.decode("utf-8-sig").strip() if output else ""

    def operation(self, action: str, root: Path, code: str, state: dict | None = None):
        argv = [self.shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(Path(__file__).with_name("local_runtime.ps1")),
                "-Action", action, "-Root", str(root), "-AnchorRoot", str(self.anchor), "-QPetHome", str(self.home)]
        if state and state.get("components"):
            argv += ["-Components", ",".join(state["components"])]
        if state and state.get("desktop"):
            argv += ["-Desktop"]
        result = self.run(argv, code, 160, action == "Inspect")
        return json.loads(result) if result else None

    def inspect(self, root):
        return self.operation("Inspect", root, "stop_failed")

    def stop(self, root):
        self.operation("Stop", root, "stop_failed")

    def stop_panel(self, root):
        self.operation("PanelStop", root, "stop_failed")

    def start(self, root, state):
        self.operation("Start", root, "health_failed", state)

    def panel(self, root, state):
        self.operation("PanelStart", root, "health_failed", state)

    def build(self, source: Path, root: Path, whole: bool = False):
        self.run([self.shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(source / "tools/Install-QPetSuite.ps1"),
                  "-Root", str(root), "-QPetHome", str(self.home), "-SourceMode", "Vendor", "-NoStart", "-StageQPet" if whole else "-SkipQPet", "-NoBind"], "build_failed", 5400, log=True)

    def configure(self, source: Path, root: Path):
        state = installed(root, self.home)
        self.run([state["paths"]["python"], str(root / "control/tools/suite/configure.py"), "--root", str(root), "init"], "configuration_failed", 120)

    def test(self, source: Path, root: Path):
        state = installed(root, self.home)
        python, paths = state["paths"]["python"], state["paths"]
        tests = source / "tools/suite/tests"
        astr = root / "runtime/uv-tools/astrbot/Scripts/python.exe"
        mai = root / "runtime/uv-tools/maibot/Scripts/python.exe"
        staged = root / "qpet-program/desktop/runtime.json"
        desktop = read(staged if staged.is_file() else self.home / "desktop/runtime.json")
        cases = [
            [str(tests / "smoke_llbot_runtime.py"), "--node", paths["llbotExecutable"], "--core", str(Path(paths["llbot"]).parent)],
            [str(tests / "smoke_native_runtimes.py"), "--suite-root", str(root)],
            [str(tests / "smoke_astrbot_runtime.py"), "--python", str(astr)],
            [str(tests / "smoke_maibot_runtime.py"), "--python", str(mai)],
            [str(tests / "smoke_cooperative_runtime.py"), "--astrbot-python", str(astr), "--maibot-python", str(mai),
             "--qpet-dll", desktop["assembly"], "--dotnet", desktop["dotnet"]],
        ]
        for case in cases:
            self.run([python, *case], "test_failed", 600, log=True)


class Transaction:
    def __init__(self, anchor: Path, home: Path, job: str, runtime, rollback: bool = False, *, whole: bool = False, locks: LifecycleLocks):
        if not JOB.fullmatch(job):
            raise LocalFailure("invalid_installation")
        self.anchor, self.home, self.job, self.runtime = plain(anchor), plain(home), job, runtime
        if not locks.entered or locks.anchor != self.anchor or locks.home != self.home:
            raise LocalFailure("invalid_installation")
        self.locks = locks
        self.old = active_root(self.anchor, self.home)
        self.old_state = installed(self.old, self.home)
        self.directory = self.anchor / "updates" / job
        self.runtime.log_directory = self.directory / "logs"
        self.source, self.new = self.directory / "source", self.directory / "suite"
        self.rollback = rollback
        self.whole = whole
        self.data_home = self.home
        self.report = {"schemaVersion": 1, "jobId": job, "action": "rollback" if rollback else "update", "status": "running",
            "stage": "validating", "startedAt": manage.now(), "updatedAt": manage.now(), "finishedAt": None,
            "rollbackAvailable": (self.anchor / POINTER).exists(), "errorCode": None,
            "fromCommit": source_commit(self.old_state), "toCommit": "", "activated": False, "healthVerified": False,
            "fromGeneration": "" if self.old == self.anchor else self.old.parent.name,
            "checkVerified": False, "backupVerified": False, "dataPolicy": "preserve-current-data", "retainedNewerData": False,
            "backupRetention": 3, "backupsRetained": 0, "retentionProtected": False}
        identity = json.loads(os.environ.get("QPET_LOCAL_UPDATE_IDENTITY", "{}"))
        self.report.update({key: identity[key] for key in ("workerPid", "workerStartedAt", "deadlineAt") if key in identity})

    def stage(self, name: str, **values):
        self.report.update(stage=name, updatedAt=manage.now(), **values)
        atomic(self.anchor / REPORT, self.report)

    def finish(self, status: str, **values):
        self.stage("done", status=status, finishedAt=manage.now(), **values)

    def journal(self, **values):
        record = read(self.anchor / JOURNAL) if (self.anchor / JOURNAL).exists() else {}
        record.update(values)
        atomic(self.anchor / JOURNAL, record)

    def record_completion(self, completion: dict):
        # Health is already committed in the verified journal. Optional backup
        # cleanup must never turn a healthy activation into a rollback.
        try:
            inventory = self.directory / "backup/inventory.json"
            if completion["status"] == "completed" and inventory.exists():
                journal = read(self.anchor / JOURNAL)
                receipt_path = self.directory / "completion.json"
                receipt = {"schemaVersion": 1, "kind": "qpet-local-update-backup", "jobId": self.job,
                    "anchorRoot": str(self.anchor), "qpetHome": str(self.home), "status": "completed",
                    "oldRoot": journal["oldRoot"], "nextRoot": journal["nextRoot"], "dataRoot": str(self.data_home),
                    "inventorySha256": digest(inventory)}
                if receipt_path.exists():
                    existing = read(receipt_path)
                    if any(existing.get(key) != value for key, value in receipt.items()):
                        raise LocalFailure("data_copy_failed")
                else:
                    atomic(receipt_path, {**receipt, "retainedAt": dt.datetime.now(dt.timezone.utc).isoformat()})
            completion.update(retain_backups(self.anchor, self.home))
        except (LocalFailure, UpdateError, OSError, ValueError, KeyError, TypeError):
            completion.update(retentionProtected=True)
        self.report = completion
        self.journal(phase="verified", completion=completion)
        atomic(self.anchor / REPORT, completion)
        self.journal(phase="completed")

    def pointer(self, target: Path, previous: Path, commit: str):
        path = self.anchor / POINTER
        if target == self.anchor:
            # Rename rather than rewrite: an absent pointer is the original
            # generation, and the retired record remains available for audit.
            if path.exists():
                os.replace(path, self.directory / "retired-pointer.json")
        else:
            atomic(path, {"schemaVersion": 1, "anchorRoot": str(self.anchor), "activeRoot": str(target),
                "previousRoot": str(previous), "qpetHome": str(self.home), "generation": target.parent.name,
                "activatedAt": manage.now(), "sourceCommit": commit})

    def activate(self, target: Path, state: dict):
        self.stage("activating")
        self.journal(phase="activating")
        program = read(self.anchor / JOURNAL).get("nextProgram")
        if program:
            switch_program(self.home, program)
        if self.rollback:
            # A retained installation can predate the exact-root wrapper.
            # Its wrapper follows the anchor, so select the rollback target
            # before starting it. The journal still owns recovery until health
            # checks pass; no successful report is emitted at this point.
            self.pointer(target, self.old, self.report["toCommit"])
        self.runtime.start(target, state)
        if not self.rollback:
            self.pointer(target, self.old, self.report["toCommit"])
        self.journal(phase="published")
        self.stage("restarting")
        self.runtime.panel(target, state)
        self.stage("verifying")
        if active_root(self.anchor, self.home) != target:
            raise LocalFailure("activation_failed")
        completion = {**self.report, "stage": "done", "status": "rolled_back" if self.rollback else "completed",
            "activated": True, "healthVerified": True, "rollbackAvailable": target != self.anchor,
            "finishedAt": manage.now(), "updatedAt": manage.now()}
        # The verified journal record is the commit point. A crash between
        # these two atomic files can replay the evidence without rolling back
        # a generation that already passed both running health checks.
        self.journal(phase="verified", completion=completion)
        self.record_completion(completion)

    def preview(self, mode: str = "stable", client=None):
        """Prepare an inspectable, immutable source plan; never build or stop."""
        if mode not in {"stable", "advanced"}: raise LocalFailure("plan_invalid")
        self.data_home = panel_data_home(self.home, self.anchor)
        self.locks.hold(self.old)
        if active_root(self.anchor, self.home) != self.old or self.directory.exists():
            raise LocalFailure("update_busy")
        pending = read(self.anchor / JOURNAL) if (self.anchor / JOURNAL).exists() else {}
        if pending.get("phase") not in {None, "completed", "recovered"}:
            raise LocalFailure("recovery_required")
        self.report.update(action="preview", mode=mode)
        self.directory.mkdir(parents=True)
        if os.name != "nt": self.directory.chmod(0o700)
        self.stage("checking")
        client = client or OfficialClient(self.anchor / "cache/local-upstream")
        base = self.directory / "base"
        source_snapshot(plain(Path(self.old_state["repository"])), base)
        original = read_git_tree(base, "HEAD", isolated=True)
        old_lock = read(base / "deploy/components.lock.json")
        checked, evidence = None, None
        if mode == "stable":
            evidence = stable_release.verified_main(client)
            incoming, _ = snapshot(client, stable_release.PROJECT, evidence["commit"], [])
            verified_resource_tree(incoming)
            require_plan_protocol(incoming)
            # Stable means the exact CI-tested tree, not an untested merge with
            # local source edits. Keep all originals untouched and require the
            # advanced channel for an explicitly patched source installation.
            verified_resource_tree(original)
            write_verified_source(incoming, self.source, evidence["commit"])
            commit = evidence["commit"]
        else:
            policy, lock = manage.load_configuration(base)
            checked = manage.check(base, client, policy, lock)
            if not any(row["status"] == "available" for row in checked["lastSuccess"]["components"]):
                self.finish("no_updates", checkVerified=True)
                return
            self.stage("preparing")
            ready = manage.prepare(base, client, policy, lock, checked, self.source, "automation/upstream-local-" + self.job)
            if ready.get("stage", {}).get("status") != "ready": raise LocalFailure("prepare_failed")
            git(self.source, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "Previewed local upstream candidate", isolated=True)
            commit = git(self.source, "rev-parse", "HEAD", isolated=True).stdout.decode().strip()
            incoming = read_git_tree(self.source, "HEAD", isolated=True)
            verified_resource_tree(incoming)
            require_plan_protocol(incoming)
        if self.whole:
            require_whole_suite_protocol(incoming)
        changes = [{"path": name, "status": "added" if name not in original else "removed" if name not in incoming else "modified"}
                   for name in sorted(set(original) | set(incoming)) if original.get(name) != incoming.get(name)]
        previous_program = program_commit(self.anchor, self.home, self.old_state) if self.whole else None
        if self.whole and previous_program != commit and not any(row["path"] == "desktop/runtime.json" for row in changes):
            changes.append({"path": "desktop/runtime.json", "status": "modified"})
        if not changes:
            self.finish("no_updates", checkVerified=True, toCommit=commit)
            return
        if len(changes) > 10000: raise LocalFailure("plan_too_large")
        high = mode == "advanced" or any(re.search(r"(?i)(license|notice|schema|config|requirements|lock\.|package\.json|pyproject)", row["path"]) for row in changes)
        now = dt.datetime.now(dt.timezone.utc)
        plan = {"schemaVersion": PLAN_PROTOCOL, "planId": self.job, "mode": mode,
                "createdAt": now.isoformat(), "expiresAt": (now + dt.timedelta(seconds=PLAN_SECONDS)).isoformat(),
                "anchorRoot": str(self.anchor), "qpetHome": str(self.home), "activeRoot": str(self.old),
                "fromCommit": source_commit(self.old_state), "candidateCommit": commit,
                "originalSha256": tree_digest(original), "sourceSha256": tree_digest(incoming),
                "risk": "high" if high else "medium", "changes": changes,
                "versions": candidate_versions(old_lock, read(self.source / "deploy/components.lock.json")),
                "validation": evidence, "upstreamCandidates": candidates(checked) if checked else [],
                "scope": "whole-suite" if self.whole else "upstream-components-and-controller",
                "panelDataRoot": str(self.data_home)}
        if self.whole:
            plan.update(fromProgramCommit=previous_program, fromProgramOwner=current_owner(self.home))
        plan["planHash"] = plan_digest(plan)
        if len(json.dumps(plan, ensure_ascii=False, indent=2).encode("utf-8")) + 1 > PLAN_BYTE_LIMIT:
            raise LocalFailure("plan_too_large")
        atomic(self.directory / PLAN_FILE, plan)
        self.finish("preview_ready", checkVerified=True, toCommit=commit,
            preview={key: plan[key] for key in ("planId", "planHash", "mode", "expiresAt", "candidateCommit", "risk", "changes", "versions", "validation", "scope", "fromProgramCommit") if key in plan})

    def consume_plan(self, plan_id: str, plan_hash: str, advanced_confirmed: bool, client=None) -> dict:
        if not JOB.fullmatch(plan_id or "") or not re.fullmatch(r"[0-9a-f]{64}", plan_hash or "") or plan_id == self.job:
            raise LocalFailure("preview_required")
        directory = plain(self.anchor / "updates" / plan_id)
        plan = read(directory / PLAN_FILE, 8 * 1024 * 1024)
        if (plan.get("schemaVersion") != PLAN_PROTOCOL or plan.get("planId") != plan_id or plan.get("planHash") != plan_hash
                or plan_digest(plan) != plan_hash or plan.get("anchorRoot") != str(self.anchor) or plan.get("qpetHome") != str(self.home)
                or plan.get("activeRoot") != str(self.old) or plan.get("fromCommit") != source_commit(self.old_state)
                or plan.get("panelDataRoot", str(self.home)) != str(self.data_home)
                or plan.get("mode") not in {"stable", "advanced"}
                or plan.get("scope") not in {"whole-suite", "upstream-components-and-controller"}):
            raise LocalFailure("plan_changed")
        try:
            created, expires = (dt.datetime.fromisoformat(plan[key]) for key in ("createdAt", "expiresAt"))
            now = dt.datetime.now(dt.timezone.utc)
            if created.tzinfo is None or expires.tzinfo is None or not created <= now < expires or (expires - created).total_seconds() != PLAN_SECONDS:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise LocalFailure("plan_expired") from None
        if plan["mode"] == "advanced" and advanced_confirmed is not True:
            raise LocalFailure("advanced_confirmation_required")
        if (directory / "plan-consumed.json").exists(): raise LocalFailure("plan_changed")
        self.whole = plan["scope"] == "whole-suite"
        if self.whole and (plan.get("fromProgramCommit") != program_commit(self.anchor, self.home, self.old_state)
                           or plan.get("fromProgramOwner") != current_owner(self.home)):
            raise LocalFailure("plan_changed")
        # Compare actual current source bytes and modes, not a stale version
        # label. This also rejects source edits made after the user saw preview.
        source_snapshot(plain(Path(self.old_state["repository"])), self.directory / "base")
        original = read_git_tree(self.directory / "base", "HEAD", isolated=True)
        if tree_digest(original) != plan.get("originalSha256"): raise LocalFailure("plan_changed")
        source_snapshot(plain(directory / "source"), self.source)
        selected = read_git_tree(self.source, "HEAD", isolated=True)
        if tree_digest(selected) != plan.get("sourceSha256"): raise LocalFailure("plan_changed")
        verified_resource_tree(selected)
        require_plan_protocol(selected)
        if self.whole:
            require_whole_suite_protocol(selected)
        client = client or OfficialClient(self.anchor / "cache/local-upstream")
        try:
            if plan["mode"] == "stable":
                if self.whole:
                    stable_release.verified_commit(client, plan["candidateCommit"], expected=plan.get("validation"))
                else:
                    stable_release.verified_main(client, expected=plan.get("validation"))
                if plan["candidateCommit"] != plan["validation"]["commit"]: raise LocalFailure("plan_changed")
            else:
                policy, lock = manage.load_configuration(self.directory / "base")
                fresh = manage.check(self.directory / "base", client, policy, lock)
                if candidates(fresh) != plan.get("upstreamCandidates"): raise LocalFailure("plan_changed")
        except Blocked:
            raise LocalFailure("plan_changed") from None
        atomic(directory / "plan-consumed.json", {"schemaVersion": PLAN_PROTOCOL, "jobId": self.job, "planHash": plan_hash})
        self.report.update(toCommit=plan["candidateCommit"], mode=plan["mode"], scope=plan["scope"], planId=plan_id, planHash=plan_hash)
        return {"stage": {"status": "ready"}}

    def execute(self, prepare: Callable | None = None, *, plan_id: str = "", plan_hash: str = "", advanced_confirmed: bool = False, client=None):
        self.data_home = panel_data_home(self.home, self.anchor)
        self.locks.hold(self.old)
        if active_root(self.anchor, self.home) != self.old:
            raise LocalFailure("update_busy")
        self.old_state = installed(self.old, self.home)
        self.report.update(fromCommit=source_commit(self.old_state),
            fromGeneration="" if self.old == self.anchor else self.old.parent.name)
        self.stage("validating")
        if self.directory.exists():
            raise LocalFailure("update_busy")
        self.directory.mkdir(parents=True)
        if os.name != "nt":
            self.directory.chmod(0o700)
        previous = read(self.anchor / POINTER) if (self.anchor / POINTER).exists() else None
        if self.rollback:
            if previous is None:
                raise LocalFailure("rollback_failed")
            target = generation_root(self.anchor, previous.get("previousRoot", ""), self.home)
            if target == self.old:
                raise LocalFailure("rollback_failed")
            self.report.update(toCommit=source_commit(installed(target, self.home)), dataPolicy="previous-generation-snapshot", retainedNewerData=True)
        else:
            self.stage("checking")
            if prepare:
                ready = prepare(self)
            else:
                ready = self.consume_plan(plan_id, plan_hash, advanced_confirmed, client)
            if ready.get("stage", {}).get("status") != "ready":
                raise LocalFailure("prepare_failed")
            self.stage("building", checkVerified=True)
            if self.whole:
                self.runtime.build(self.source, self.new, whole=True)
            else:
                self.runtime.build(self.source, self.new)
            record = installed(self.new, self.home)
            record["localUpdateRoot"] = str(self.anchor)
            record["qpetProgramCommit"] = self.report["toCommit"] if self.whole else program_commit(self.anchor, self.home, self.old_state)
            if self.whole:
                record["wholeSuiteProgram"] = self.job
            elif self.old_state.get("wholeSuiteProgram"):
                record["wholeSuiteProgram"] = self.old_state["wholeSuiteProgram"]
            if not prepare:
                record["repositoryCommit"] = self.report["toCommit"]
                record["repositoryDirty"] = False
                record["localUpdateChannel"] = self.report["mode"]
            atomic(self.new / "state/install.json", record)
            atomic(self.new / "state/local-upstream-owner.json", {"schemaVersion": 1, "anchorRoot": str(self.anchor), "generation": self.job})
            self.stage("testing")
            self.runtime.test(self.source, self.new)
            if self.whole:
                prepare_program(self.home, self.new / "qpet-program", self.job)
            target = self.new
        # The candidate installer needs its own root lock while building. Take
        # over only after build/tests finish, but before stopping old processes
        # or publishing a pointer that public lifecycle commands can follow.
        self.locks.hold(self.old, target)
        state = self.runtime.inspect(self.old)
        if (not isinstance(state, dict) or not isinstance(state.get("components"), list)
                or any(value not in {"llbot", "astrbot", "maibot"} for value in state["components"]) or not isinstance(state.get("desktop"), bool)):
            raise LocalFailure("stop_failed")
        has_program = self.whole or self.old_state.get("wholeSuiteProgram") or installed(target, self.home).get("wholeSuiteProgram")
        old_program = current_owner(self.home) if has_program else None
        next_program = installed(target, self.home).get("wholeSuiteProgram", "legacy") if has_program else None
        if has_program and old_program != self.old_state.get("wholeSuiteProgram", "legacy"):
            raise LocalFailure("invalid_installation")
        self.journal(schemaVersion=1, jobId=self.job, phase="quiescing", oldRoot=str(self.old), nextRoot=str(target),
                     qpetHome=str(self.home), dataRoot=str(self.data_home), previousPointer=previous, restart=state,
                     oldProgram=old_program, nextProgram=next_program)
        self.stage("quiescing")
        self.runtime.stop_panel(self.old)
        self.runtime.stop(self.old)
        if not self.rollback:
            self.journal(phase="copying")
            self.stage("copying")
            evidence = preserve_personal(self.old, self.new, self.home, self.directory / "backup", self.data_home)
            self.stage("configuring", **evidence)
            original_config = read(self.old / "config/suite.json", 8 * 1024 * 1024)
            self.runtime.configure(self.source, self.new)
            require_preserved(original_config, read(self.new / "config/suite.json", 8 * 1024 * 1024))
        else:
            # The newer generation and stable Q-PET data are retained. Explicit
            # rollback chooses the previous generation's pre-update snapshot;
            # it never overwrites newer databases with an older database file.
            self.stage("rollback")
        self.activate(target, state)

    def recover(self, code: str):
        path = self.anchor / JOURNAL
        restored = False
        if path.exists():
            journal = read(path)
            if journal.get("jobId") == self.job and journal.get("phase") != "recovered":
                self.data_home = panel_data_home(self.home, self.anchor)
                if journal.get("dataRoot", str(self.home)) != str(self.data_home):
                    raise LocalFailure("external_data_unverified")
                old = generation_root(self.anchor, journal["oldRoot"], self.home)
                target = generation_root(self.anchor, journal["nextRoot"], self.home)
                # Acquire both before even the verified-record replay. A killed
                # worker released its handles; never race a command that took
                # over either generation before the recovery worker arrived.
                self.locks.hold(old, target)
            if journal.get("jobId") == self.job and journal.get("phase") in {"verified", "completed"} and journal.get("completion"):
                if active_root(self.anchor, self.home) != target:
                    raise LocalFailure("rollback_failed")
                self.record_completion(journal["completion"])
                return
            if journal.get("jobId") == self.job and journal.get("phase") not in {"completed", "recovered"}:
                self.stage("recovery")
                if journal.get("phase") in {"activating", "published"}:
                    if journal.get("oldProgram"):
                        recover_desktop_directory(self.home)
                    self.runtime.stop_panel(target)
                    self.runtime.stop(target)
                if journal.get("oldProgram") and journal.get("phase") in {"activating", "published"}:
                    switch_program(self.home, journal["oldProgram"])
                previous = journal.get("previousPointer")
                if previous is None:
                    if (self.anchor / POINTER).exists():
                        os.replace(self.anchor / POINTER, self.directory / "failed-pointer.json")
                else:
                    atomic(self.anchor / POINTER, previous)
                self.runtime.start(old, journal["restart"])
                self.runtime.panel(old, journal["restart"])
                if active_root(self.anchor, self.home) != old:
                    raise LocalFailure("rollback_failed")
                self.journal(phase="recovered")
                restored = True
        self.finish("conflict" if code == "upstream_blocked" else "failed", errorCode=code,
                    activated=False, healthVerified=False, autoRolledBack=restored, recoveryRequired=code == "recovery_required")


def work(anchor: Path, home: Path, job: str, rollback: bool, recover_only: bool = False, *,
         preview: bool = False, mode: str = "stable", plan_id: str = "", plan_hash: str = "", advanced_confirmed: bool = False, resume_only: bool = False, whole: bool = False) -> int:
    # Private source merges must not execute global Git filters, hooks, signing
    # commands, or credential helpers supplied by an unrelated installation.
    for key in tuple(os.environ):
        if key.upper().startswith("GIT_"):
            os.environ.pop(key)
    os.environ.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    # Unlike an execute-only ExitStack, this scope also protects every error,
    # previous-journal recovery and timeout-recovery path until it is finished.
    with LifecycleLocks(anchor, home, anchor_held=True) as locks:
        return _locked_work(anchor, home, job, rollback, recover_only, locks,
            preview=preview, mode=mode, plan_id=plan_id, plan_hash=plan_hash, advanced_confirmed=advanced_confirmed, resume_only=resume_only, whole=whole)


def _locked_work(anchor: Path, home: Path, job: str, rollback: bool, recover_only: bool, locks: LifecycleLocks, *,
                 preview: bool = False, mode: str = "stable", plan_id: str = "", plan_hash: str = "", advanced_confirmed: bool = False, resume_only: bool = False, whole: bool = False) -> int:
    runtime = WindowsRuntime(anchor, home, time.monotonic() + (300 if recover_only else TOTAL_SECONDS - 360))
    transaction = Transaction(anchor, home, job, runtime, rollback, whole=whole, locks=locks)
    if preview:
        transaction.report.update(action="preview", mode=mode)
    if resume_only:
        # The first attempted update may fail before any active pointer exists.
        # Recovery therefore cannot require a previous generation or a reusable
        # preview, and must never continue into preparation/build afterwards.
        transaction.report.update(action="recover")
        transaction.directory.mkdir(parents=True, exist_ok=True)
        try:
            pending = read(anchor / JOURNAL)
            if not JOB.fullmatch(pending.get("jobId", "")):
                raise LocalFailure("rollback_failed")
            prior = Transaction(anchor, home, pending["jobId"], runtime, locks=locks)
            prior.directory.mkdir(parents=True, exist_ok=True)
            prior.recover("interrupted")
            settled = read(anchor / JOURNAL)
            if settled.get("phase") not in {"completed", "recovered"}:
                raise LocalFailure("rollback_failed")
            current = active_root(anchor, home)
            installed(current, home)
            transaction.finish("recovered", recoveryVerified=True, recoveryRequired=False,
                autoRolledBack=bool(prior.report.get("autoRolledBack")),
                rollbackAvailable=(anchor / POINTER).exists())
            return 0
        except (LocalFailure, UpdateError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            transaction.finish("failed", errorCode="rollback_failed", recoveryRequired=True)
            return 1
    if recover_only:
        if (anchor / REPORT).exists():
            transaction.report = read(anchor / REPORT)
        try:
            transaction.recover("timeout")
        except Exception:
            transaction.finish("failed", errorCode="rollback_failed", recoveryRequired=True)
        return 1
    try:
        if preview:
            transaction.preview(mode)
            return 0
        # A prior killed transaction must be recovered before new source work.
        pending = read(anchor / JOURNAL) if (anchor / JOURNAL).exists() else {}
        if pending.get("phase") not in {None, "completed", "recovered"}:
            try:
                prior = Transaction(anchor, home, pending["jobId"], runtime, locks=locks)
                prior.directory.mkdir(parents=True, exist_ok=True)
                prior.recover("interrupted")
            except Exception:
                # Do not let a fresh no-update result hide an unfinished older
                # transaction whose process/binding recovery is still blocked.
                transaction.finish("failed", errorCode="rollback_failed", recoveryRequired=True)
                return 1
            transaction.old = active_root(anchor, home)
            transaction.old_state = installed(transaction.old, home)
            transaction.report.update(fromCommit=source_commit(transaction.old_state),
                fromGeneration="" if transaction.old == anchor else transaction.old.parent.name)
            runtime.log_directory = transaction.directory / "logs"
        if plan_id or plan_hash:
            transaction.execute(plan_id=plan_id, plan_hash=plan_hash, advanced_confirmed=advanced_confirmed)
        else:
            transaction.execute()
        return 0
    except Blocked:
        code = "upstream_blocked"
    except LocalFailure as error:
        code = error.code
    except (UpdateError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        code = {"checking": "check_failed", "preparing": "prepare_failed"}.get(transaction.report["stage"], "internal_error")
    try:
        transaction.recover(code)
    except Exception:
        transaction.finish("failed", errorCode="rollback_failed", recoveryRequired=True)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--qpet-home", type=Path, required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--whole-suite", action="store_true", help="Preview all components and the Q-PET program; applying still requires a bound plan.")
    parser.add_argument("--mode", choices=("stable", "advanced"), default="stable")
    parser.add_argument("--plan-id", default="")
    parser.add_argument("--plan-hash", default="")
    parser.add_argument("--confirm-advanced", action="store_true")
    parser.add_argument("--recover-pending", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--recover", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if (args.whole_suite and not args.preview
            or args.recover_pending and (args.rollback or args.preview or args.plan_id or args.plan_hash or args.confirm_advanced)
            or args.rollback and (args.preview or args.plan_id or args.plan_hash or args.confirm_advanced)
            or args.preview and (args.plan_id or args.plan_hash or args.confirm_advanced)):
        return 1
    if os.name != "nt":
        return 1
    anchor, home = plain(args.root), plain(args.qpet_home)
    if args.worker:
        return work(anchor, home, args.job_id, args.rollback, args.recover, preview=args.preview, mode=args.mode,
            plan_id=args.plan_id, plan_hash=args.plan_hash, advanced_confirmed=args.confirm_advanced, resume_only=args.recover_pending, whole=args.whole_suite)
    try:
        # The supervisor outlives the panel and bounds even native build tools.
        # Its lock survives worker termination while recovery restarts the old
        # installation, preventing another updater from racing the journal.
        with exclusive(anchor / "state/local-upstream-update.lock"), exclusive(anchor / "state/control.lock"):
            active_root(anchor, home)
            os.environ["QPET_LOCAL_UPDATE_IDENTITY"] = json.dumps(supervisor_identity())
            command = [sys.executable, str(Path(__file__).absolute()), "--root", str(anchor), "--qpet-home", str(home), "--job-id", args.job_id, "--worker"]
            if args.rollback:
                command += ["--rollback"]
            if args.recover_pending:
                command += ["--recover-pending"]
            if args.preview:
                command += ["--preview", "--mode", args.mode]
                if args.whole_suite:
                    command += ["--whole-suite"]
            if args.plan_id or args.plan_hash:
                command += ["--plan-id", args.plan_id, "--plan-hash", args.plan_hash]
            if args.confirm_advanced:
                command += ["--confirm-advanced"]
            worker = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                return worker.wait(timeout=TOTAL_SECONDS - 360)
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill", "/PID", str(worker.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
                worker.wait(timeout=20)
                recovery = subprocess.Popen([*command, "--recover"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    recovery.wait(timeout=300)
                except subprocess.TimeoutExpired:
                    subprocess.run(["taskkill", "/PID", str(recovery.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
                    report = read(anchor / REPORT)
                    report.update(status="failed", stage="done", errorCode="rollback_failed", recoveryRequired=True,
                                  activated=False, healthVerified=False, finishedAt=manage.now(), updatedAt=manage.now())
                    atomic(anchor / REPORT, report)
                return 1
    except (LocalFailure, OSError, ValueError, KeyError):
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
