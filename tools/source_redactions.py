"""Replay narrowly scoped source redactions without storing removed values.

Only public provider defaults are handled. User configuration, installed data
and supplied API credentials are never opened or changed by this module.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat

RECORD = "patches/maibot/redactions.json"
TARGET = "dashboard/src/routes/config/providerTemplates.ts"
PROVIDER = "mai_replier"
FIELD = "defaultApiKey"
ERROR = "The MaiBot provider credential redaction cannot be verified or replayed; review the source template layout."
SELECTOR = re.compile(
    r"(?m)^(?P<indent>[ \t]*)id[ \t]*:[ \t]*(['\"])mai_replier\2[ \t]*,[ \t]*\r?\n"
    r"(?P=indent)defaultApiKey[ \t]*:[ \t]*(?P<quote>['\"])(?P<value>(?:\\[^\r\n]|(?!(?P=quote))[^\\\r\n])*)(?P=quote)[ \t]*,[ \t]*(?=\r?$)"
)


def _hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _plain(path: Path) -> Path:
    path = path.absolute()
    for item in (path, *path.parents):
        if item.exists() or item.is_symlink():
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError(ERROR)
    return path


def load_record(repo: Path) -> dict:
    try:
        path = _plain(repo / RECORD)
        if path.stat().st_size > 16 * 1024:
            raise ValueError(ERROR)
        record = json.loads(path.read_text("utf-8"))
        if (not isinstance(record, dict) or set(record) != {"schemaVersion", "component", "redactions"}
                or record["schemaVersion"] != 1 or record["component"] != "maibot"
                or not isinstance(record["redactions"], list) or len(record["redactions"]) != 1):
            raise ValueError(ERROR)
        rule = record["redactions"][0]
        expected = {"providerId": PROVIDER, "field": FIELD, "path": TARGET, "operation": "empty-string"}
        if (not isinstance(rule, dict) or set(rule) != set(expected) | {"baselineCommit", "beforeFileSha256", "afterFileSha256"}
                or any(rule.get(key) != value for key, value in expected.items())
                or not re.fullmatch(r"[a-f0-9]{40}", rule.get("baselineCommit", ""))
                or any(not re.fullmatch(r"[a-f0-9]{64}", rule.get(key, "")) for key in ("beforeFileSha256", "afterFileSha256"))):
            raise ValueError(ERROR)
        return rule
    except (OSError, UnicodeError, ValueError, TypeError, KeyError):
        raise ValueError(ERROR) from None


def redact_bytes(content: bytes) -> tuple[bytes, dict]:
    try:
        if len(content) > 2 * 1024 * 1024:
            raise ValueError(ERROR)
        text = content.decode("utf-8")
        matches = list(SELECTOR.finditer(text))
        if (len(matches) != 1 or len(re.findall(r"\bid\s*:\s*(['\"])mai_replier\1", text)) != 1
                or len(re.findall(r"\bdefaultApiKey\s*:", text)) != 1):
            raise ValueError(ERROR)
        match = matches[0]
        result = (text[:match.start("value")] + text[match.end("value"):]).encode("utf-8")
        return result, {"providerId": PROVIDER, "field": FIELD, "path": TARGET, "operation": "empty-string",
                        "beforeFileSha256": _hash(content), "afterFileSha256": _hash(result)}
    except (UnicodeError, ValueError):
        raise ValueError(ERROR) from None


def replay_tree(repo: Path, tree: dict) -> tuple[dict, dict]:
    load_record(repo)
    try:
        mode, content = tree[TARGET]
        if mode != "100644" or not isinstance(content, bytes):
            raise ValueError(ERROR)
    except (KeyError, TypeError, ValueError):
        raise ValueError(ERROR) from None
    replacement, proof = redact_bytes(content)
    return {**tree, TARGET: (mode, replacement)}, proof


def verify_tree(repo: Path, tree: dict) -> None:
    redacted, _ = replay_tree(repo, tree)
    if redacted != tree:
        raise ValueError(ERROR)


def verify_repository(repo: Path) -> dict:
    load_record(repo)
    try:
        path = _plain(repo / "vendor/maibot" / TARGET)
        before = path.read_bytes()
        after, proof = redact_bytes(before)
        if before != after:
            raise ValueError(ERROR)
        return proof
    except (OSError, ValueError):
        raise ValueError(ERROR) from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", required=True, type=Path)
    args = parser.parse_args()
    try:
        verify_repository(args.check)
        print("The tracked provider default and its value-free redaction record are verified.")
    except ValueError:
        parser.exit(1, ERROR + "\n")
