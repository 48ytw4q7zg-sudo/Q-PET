"""Set the repository's weekly maintenance schedule and policy together.

This edits source files only. Commit and push both changed files for GitHub's
scheduler to use the new setting; it does not create a local background task.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import tempfile

DAYS = {"sunday": 0, "monday": 1, "tuesday": 2, "wednesday": 3,
        "thursday": 4, "friday": 5, "saturday": 6}
OFFSETS = {"UTC": 0, "Asia/Singapore": 8, "Asia/Shanghai": 8}


def utc_cron(day: str, hour: int, minute: int, timezone: str) -> str:
    if day not in DAYS or timezone not in OFFSETS or not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError("Use a weekday, hour 0–23, minute 0–59 and a supported time zone.")
    utc_hour = hour - OFFSETS[timezone]
    weekday = (DAYS[day] - (1 if utc_hour < 0 else 0)) % 7
    return f"{minute} {utc_hour % 24} * * {weekday}"


def configure(root: Path, day: str, hour: int, minute: int, timezone: str,
              enabled: bool | None = None, auto_merge: bool | None = None) -> str:
    policy_path, workflow_path = root / "deploy/upstream-policy.json", root / ".github/workflows/upstream.yml"
    originals = {path: path.read_bytes() for path in (policy_path, workflow_path)}
    policy = json.loads(originals[policy_path].decode("utf-8-sig"))
    source = originals[workflow_path].decode("utf-8")
    pattern = re.compile(r"(?m)^(\s+- cron: )'([^']+)'\s*$")
    matches = list(pattern.finditer(source))
    if policy.get("schemaVersion") != 1 or len(matches) != 1 or matches[0][2] != policy["schedule"]["cron"]:
        raise ValueError("The policy and workflow must describe the same single weekly schedule before editing.")
    cron = utc_cron(day, hour, minute, timezone)
    policy["schedule"] = {"cron": cron, "timezone": "UTC", "displayTimezone": timezone,
                          "day": day, "hour": hour, "minute": minute}
    if enabled is not None:
        policy["enabled"] = enabled
    if auto_merge is not None:
        policy["autoMerge"] = auto_merge
    replacements = {policy_path: (json.dumps(policy, ensure_ascii=False, indent=2) + "\n").encode(),
                    workflow_path: pattern.sub(lambda match: match[1] + "'" + cron + "'", source).encode()}
    temporary = {}
    changed = []
    try:
        for path, payload in replacements.items():
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                stream.write(payload)
                temporary[path] = Path(stream.name)
        for path, staged in temporary.items():
            os.replace(staged, path)
            changed.append(path)
    except OSError:
        for path in changed:
            path.write_bytes(originals[path])
        raise
    finally:
        for path in temporary.values():
            path.unlink(missing_ok=True)
    return cron


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--day", choices=DAYS, default="monday")
    parser.add_argument("--hour", type=int, default=11)
    parser.add_argument("--minute", type=int, default=17)
    parser.add_argument("--timezone", choices=OFFSETS, default="Asia/Singapore")
    parser.add_argument("--enabled", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--auto-merge", action=argparse.BooleanOptionalAction, default=None)
    args = parser.parse_args()
    cron = configure(args.repo.resolve(), args.day, args.hour, args.minute, args.timezone, args.enabled, args.auto_merge)
    print(json.dumps({"updated": True, "cronUTC": cron, "changesLocalFilesOnly": True,
                      "next": "Commit and push deploy/upstream-policy.json and .github/workflows/upstream.yml."}, ensure_ascii=False))


if __name__ == "__main__":
    main()
