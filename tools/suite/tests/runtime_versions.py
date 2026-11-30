"""Read exact expected runtime versions from the checked-out, validated sources.

Smoke tests still require locally built wheels and matching dashboards. Keeping
the expectations beside the source lock lets the same real runtime gates verify
an upstream update without changing the assertions to accept arbitrary packages.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

REPOSITORY = Path(__file__).resolve().parents[3]


def pinned_versions(repository: Path = REPOSITORY) -> dict[str, str]:
    lock = json.loads((repository / "deploy/components.lock.json").read_text("utf-8-sig"))
    versions = {name: spec["version"] for name, spec in lock["components"].items()}
    versions["maiPluginSdk"] = lock["bootstrap"]["maiPluginSdk"]["version"]
    versions["maiDashboard"] = json.loads(
        (repository / "vendor/maibot/dashboard/package.json").read_text("utf-8")
    )["version"]
    if any(not isinstance(value, str) or not re.fullmatch(r"\d+\.\d+\.\d+", value)
           for value in versions.values()):
        raise ValueError("Runtime validation requires exact stable versions in the source lock.")
    return versions
