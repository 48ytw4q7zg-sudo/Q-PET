"""Exercise real install, isolated runtime tests, activation and rollback in CI.

The candidate uses the exact already-reviewed checkout so this gate never
depends on whatever upstream release appears during a pull-request build.
The production preparation path remains official API + verified three-way Git;
its independent tests cover discovery/merging. No update CLI test bypass exists.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_update as local
from upstream_lib import git


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--qpet-home", required=True, type=Path)
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[3]
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or Path(os.environ.get("GITHUB_WORKSPACE", "")).resolve() != repository
            or not os.environ.get("RUNNER_TEMP")):
        raise RuntimeError("This fixture requires a disposable Windows GitHub Actions checkout.")
    anchor, home = local.plain(args.root), local.plain(args.qpet_home)
    if not anchor.is_relative_to(repository / ".runtime") or not home.is_relative_to(repository / ".runtime"):
        raise RuntimeError("Fixture roots must be inside this disposable checkout.")
    settings = local.read(anchor / "config/suite.json")
    if settings["qq"]["enabled"] or settings["model"]["enabled"] or (anchor / local.POINTER).exists():
        raise RuntimeError("The local update gate requires a fresh, unconfigured source installation.")
    runtime = local.WindowsRuntime(anchor, home, time.monotonic() + 3600)
    created = {}
    for directory in (anchor / "instances/llbot", anchor / "instances/astrbot/data", anchor / "instances/maibot", home / "social"):
        sentinel = directory / "qpet-update-personal-fixture.bin"
        if sentinel.exists():
            raise RuntimeError("An earlier personal fixture already occupies the disposable directory.")
        sentinel.parent.mkdir(parents=True, exist_ok=True)
        sentinel.write_bytes(b"Q-PET preserved private fixture\0" + os.urandom(64))
        created[sentinel] = sentinel.read_bytes()
    initial_settings = local.read(anchor / "config/suite.json")
    transaction = local.Transaction(anchor, home, uuid.uuid4().hex, runtime)
    expected_commit = git(repository, "rev-parse", "HEAD").stdout.decode().strip()

    def reviewed_candidate(value):
        value.source = repository
        value.report["toCommit"] = expected_commit
        return {"stage": {"status": "ready"}}

    try:
        # Real installed processes establish a meaningful stop/restart boundary;
        # both use the verified default configuration with QQ/model disabled.
        runtime.start(anchor, {"components": ["astrbot", "maibot"], "desktop": False})
        transaction.execute(reviewed_candidate)
        report = local.read(anchor / local.REPORT)
        if report["status"] != "completed" or not report["activated"] or not report["healthVerified"] or not report["backupVerified"]:
            raise RuntimeError("The actual local update did not finish activation and health validation.")
        if local.active_root(anchor, home) != transaction.new:
            raise RuntimeError("The actual active pointer did not select the tested candidate.")
        local.require_preserved(initial_settings, local.read(transaction.new / "config/suite.json"))
        for path, content in created.items():
            if path.read_bytes() != content:
                raise RuntimeError("Original private data changed during the transaction.")
            if path.is_relative_to(anchor) and (transaction.new / path.relative_to(anchor)).read_bytes() != content:
                raise RuntimeError("The activated candidate lost private data.")
        newer = transaction.new / "instances/maibot/qpet-post-update-fixture.bin"
        newer.write_bytes(b"new conversation after activation")
        shared = home / "social/qpet-post-update-fixture.bin"
        shared.write_bytes(b"new Q-PET history after activation")
        rollback = local.Transaction(anchor, home, uuid.uuid4().hex, runtime, rollback=True)
        rollback.execute()
        report = local.read(anchor / local.REPORT)
        if report["status"] != "rolled_back" or local.active_root(anchor, home) != anchor or not report["retainedNewerData"]:
            raise RuntimeError("The actual rollback did not restore the previous runtime.")
        if newer.read_bytes() != b"new conversation after activation" or shared.read_bytes() != b"new Q-PET history after activation":
            raise RuntimeError("Rollback discarded data created after activation.")
        print(json.dumps({"actualWindowsInstall": True, "isolatedRuntimeSmokes": 5,
            "activatedAndHealthVerified": True, "rollbackHealthVerified": True,
            "privateFilesPreserved": len(created), "newerDataRetained": True, "commit": expected_commit}))
    finally:
        active = local.active_root(anchor, home)
        runtime.stop_panel(active)
        runtime.stop(active)


if __name__ == "__main__":
    main()
