"""Stage and switch managed Q-PET program directories without replacing its data home."""
from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import re
import shutil

OWNER = re.compile(r"(?:legacy|[a-f0-9]{32})\Z")
MARKER = "whole-suite-program.json"


class ProgramError(ValueError):
    pass


def _plain(path: Path) -> None:
    for item in (path, *path.parents):
        if item.is_symlink() or (item.exists() and getattr(item.stat(), "st_file_attributes", 0) & 1024):
            raise ProgramError("Linked Q-PET program paths are not supported.")


def _json(path: Path) -> dict:
    _plain(path)
    if not path.is_file() or path.stat().st_size > 65536:
        raise ProgramError("The Q-PET program manifest is missing or oversized.")
    value = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(value, dict):
        raise ProgramError("The Q-PET program manifest is invalid.")
    return value


def _atomic(path: Path, value: dict) -> None:
    temp = path.with_suffix(".qpet-tmp")
    with temp.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False)
    os.replace(temp, path)


def _copy_program(source: Path, target: Path) -> None:
    _plain(source)
    for path in source.rglob("*"):
        _plain(path)
        if not path.is_file() and not path.is_dir():
            raise ProgramError("Q-PET program contains a special file.")
    shutil.copytree(source, target)


def recover_desktop_directory(home: Path) -> None:
    desk, displaced = home / "desktop", home / ".desktop-program-old"
    _plain(desk)
    _plain(displaced)
    if not desk.exists() and displaced.is_dir():
        os.replace(displaced, desk)


def current_owner(home: Path) -> str:
    marker = home / "desktop" / MARKER
    if not marker.exists():
        return "legacy"
    owner = _json(marker).get("owner")
    if not isinstance(owner, str) or not OWNER.fullmatch(owner):
        raise ProgramError("The active Q-PET program owner is invalid.")
    return owner


def prepare(home: Path, staging: Path, job: str) -> None:
    if job == "legacy" or not OWNER.fullmatch(job):
        raise ProgramError("Invalid Q-PET program generation ID.")
    runtime = _json(staging / "desktop/runtime.json")
    assembly, dotnet = (Path(runtime.get(key, "")) for key in ("assembly", "dotnet"))
    _plain(assembly)
    _plain(dotnet)
    if (assembly.name != "QPet.Panel.dll" or assembly.parent.parent != staging / "builds" or not assembly.is_file()
            or dotnet.name.lower() != "dotnet.exe" or not dotnet.is_file() or not dotnet.is_relative_to(staging.parent)
            or not (staging / "desktop/node_modules/electron/dist/electron.exe").is_file()):
        raise ProgramError("The staged build has unexpected executable paths.")
    store = home / "program-generations"
    _plain(store)
    store.mkdir(exist_ok=True)
    target = store / job
    target.mkdir()
    builds = home / "builds"
    _plain(builds)
    builds.mkdir(exist_ok=True)
    build = builds / ("whole-" + job)
    _copy_program(assembly.parent, build)
    desktop = target / "desktop"
    _copy_program(staging / "desktop", desktop)
    _atomic(desktop / "runtime.json", {**runtime, "assembly": str(build / assembly.name), "qpetHome": str(home)})
    _atomic(desktop / MARKER, {"owner": job})


def _fingerprint(directory: Path) -> dict:
    results = {}
    for path in directory.rglob("*"):
        _plain(path)
        name = path.relative_to(directory).as_posix()
        if path.is_file():
            with path.open("rb") as stream:
                results[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        elif path.is_dir():
            results[name] = None
        else:
            raise ProgramError("Q-PET program contains a special file.")
    return results


def switch(home: Path, desired: str) -> None:
    """Switch the desktop program at the fixed location all old shortcuts use.

    Caller holds lifecycle locks and already journaled old/target owners. The
    recognized .old directory is intentionally durable across process death.
    """
    if not OWNER.fullmatch(desired):
        raise ProgramError("Invalid Q-PET program generation ID.")
    desk, displaced = home / "desktop", home / ".desktop-program-old"
    pending = home / ".desktop-program-next"
    for path in (desk, displaced, pending):
        _plain(path)
    recover_desktop_directory(home)
    if not desk.is_dir():
        raise ProgramError("The installed Q-PET desktop is missing.")
    old = current_owner(home)
    if old == desired:
        return
    store = home / "program-generations"
    old_snapshot = store / old / "desktop"
    if not old_snapshot.exists():
        old_snapshot.parent.mkdir(parents=True, exist_ok=True)
        saving = old_snapshot.with_name("archive-incomplete")
        if saving.exists():
            shutil.rmtree(saving)
        _copy_program(desk, saving)
        os.replace(saving, old_snapshot)
    elif _fingerprint(desk) != _fingerprint(old_snapshot):
        raise ProgramError("The current desktop program was changed outside the updater; no replacement was attempted.")
    # Always preserve the exact stock desktop before moving it. All mutable
    # Q-PET data and Electron's desktop-profile live outside this directory.
    dest = store / desired / "desktop"
    if not dest.is_dir():
        raise ProgramError("The requested Q-PET desktop generation is absent.")
    if pending.exists():
        shutil.rmtree(pending)
    if displaced.exists():
        shutil.rmtree(displaced)
    _copy_program(dest, pending)
    os.replace(desk, displaced)
    try:
        os.replace(pending, desk)
    except BaseException:
        os.replace(displaced, desk)
        raise
