"""Stage and switch managed Q-PET program directories without replacing its data home."""
from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import uuid
import tomllib

OWNER = re.compile(r"(?:legacy|[a-f0-9]{32})\Z")
MARKER = "whole-suite-program.json"
LEASE_LOCK = "program-start.lock"
GUARD = "program-update.json"
CAPABILITY = "qpet-program-capability.json"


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
    _plain(path)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".qpet-tmp")
    with temp.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)
    if os.name != "nt": path.chmod(0o600)


def require_lease(home: Path, *, check_environment: bool = True) -> dict:
    """Only an installed lease-aware program may enter a whole transaction.

    The installer probes the actual binary before emitting these hashes. Merely
    downloading a lease-aware candidate cannot make an older running program
    honor the startup gate; that installation needs one normal installer run.
    """
    runtime = _json(home / "desktop/runtime.json")
    override = os.environ.get("Q_PET_DATA_DIR") if check_environment else None
    if any(not isinstance(runtime.get(key), str) or Path(runtime[key]) != home for key in ("dataHome", "qpetHome")) or (override and Path(override).absolute() != home):
        raise ProgramError("Whole updates require the recorded personal data tree to match this Q-PET home.")
    assembly = Path(runtime.get("assembly", ""))
    main = home / "desktop/main.cjs"
    for path, key in ((assembly, "assemblySha256"), (main, "desktopMainSha256")):
        _plain(path)
        expected = runtime.get(key)
        if (runtime.get("programLeaseProtocol") != 1 or runtime.get("activeProgramProtocol") != 1 or not isinstance(expected, str)
                or not re.fullmatch(r"[a-f0-9]{64}", expected) or not path.is_file()):
            raise ProgramError("This installation needs the lease-aware Q-PET installer before whole updates.")
        with path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != expected:
                raise ProgramError("The installed program differs from its lease-aware installation record.")
    if assembly.name != "QPet.Panel.dll" or not assembly.is_relative_to(home / "builds"):
        raise ProgramError("The program lease does not belong to this Q-PET home.")
    known = {"main.cjs", "preload.cjs", "window-geometry.cjs", "icon.png", "icon.ico", "package.json", "package-lock.json", "runtime.json", MARKER, "node_modules"}
    if any(path.name not in known for path in (home / "desktop").iterdir()):
        raise ProgramError("The desktop contains unrecognized personal or locally added files; review them before replacing the program.")
    if check_environment:
        # A client can retain an old command after its registration changes.
        # Every still-launchable retained build must therefore honor the gate,
        # not just the currently selected DLL or the current Codex config.
        for retained in (home / "builds").rglob("QPet.Panel.dll"):
            require_capability(home, retained)
        require_codex_bindings(home)
    return runtime


def require_capability(home: Path, assembly: Path, command: Path | None = None) -> None:
    _plain(assembly)
    proof = _json(assembly.parent / CAPABILITY)
    host = Path(proof.get("dotnet", ""))
    _plain(host)
    if not host.is_absolute() or host.name.lower() != "dotnet.exe" or not host.is_file():
        raise ProgramError("The retained program host cannot be verified.")
    with assembly.open("rb") as handle: checksum = hashlib.file_digest(handle, "sha256").hexdigest()
    with host.open("rb") as handle: host_checksum = hashlib.file_digest(handle, "sha256").hexdigest()
    if (proof.get("programLeaseProtocol") != 1 or proof.get("activeProgramProtocol") != 1
            or proof.get("assemblySha256") != checksum or Path(proof.get("qpetHome", "")) != home
            or not host.is_absolute() or host.name.lower() != "dotnet.exe" or proof.get("dotnetSha256") != host_checksum
            or command is not None and host != command):
        raise ProgramError("A retained old Q-PET build needs a verified current launcher or explicit archival before whole updates.")


def require_codex_bindings(home: Path) -> None:
    """Read only Q-PET's existing Codex entry; never alter or report credentials.

    A preserved registration may name an older DLL. It is acceptable only if
    that exact installed binary was probed for leases and active-build routing.
    Legacy registrations require the ordinary Codex installer to rebind once.
    """
    codex = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config = codex / "config.toml"
    _plain(config)
    if not config.exists(): return
    if not config.is_file() or config.stat().st_size > 4 * 1024 * 1024:
        raise ProgramError("The existing Codex Q-PET binding cannot be verified.")
    try:
        document = tomllib.loads(config.read_text("utf-8-sig"))
        servers = document.get("mcp_servers", {})
        if not isinstance(servers, dict): raise ValueError()
        for name, entry in servers.items():
            if not isinstance(entry, dict): raise ValueError()
            args = entry.get("args", [])
            relevant = name == "q-pet" or (isinstance(args, list) and any(isinstance(arg, str) and arg.lower().endswith("qpet.panel.dll") for arg in args))
            if not relevant: continue
            command = entry.get("command", "")
            environment = entry.get("env", {})
            if (not isinstance(args, list) or len(args) != 2 or args[1] != "--mcp" or not isinstance(args[0], str)
                    or not isinstance(command, str) or not Path(command).is_absolute() or Path(command).name.lower() != "dotnet.exe"
                    or not isinstance(environment, dict) or any(environment.get(key) and Path(environment[key]) != home for key in ("Q_PET_HOME", "Q_PET_DATA_DIR"))):
                raise ValueError()
            assembly = Path(args[0])
            _plain(assembly)
            if assembly.name != "QPet.Panel.dll" or not assembly.is_relative_to(home / "builds") or not assembly.is_file(): raise ValueError()
            require_capability(home, assembly, Path(command))
    except (OSError, ValueError, TypeError):
        raise ProgramError("An existing Codex Q-PET entry needs the normal installer to bind a lease-aware active-program launcher.") from None


def block_start(home: Path, job: str) -> str:
    if not OWNER.fullmatch(job) or job == "legacy": raise ProgramError("Invalid update owner.")
    path = home / GUARD
    if path.exists():
        record = _json(path)
        token = record.get("token", "")
        if record.get("jobId") != job or not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{64}", token):
            raise ProgramError("Another program transaction needs recovery.")
    else:
        token = os.urandom(32).hex()
    _atomic(path, {"schemaVersion": 1, "jobId": job, "token": token, "assembly": ""})
    return token


def allow_restart(home: Path, job: str, token: str) -> None:
    record = _json(home / GUARD)
    if record.get("jobId") != job or record.get("token") != token:
        raise ProgramError("The program restart does not own the update gate.")
    runtime = require_lease(home)
    _atomic(home / GUARD, {**record, "assembly": runtime["assembly"]})


def finish_switch(home: Path, job: str) -> None:
    path = home / GUARD
    _plain(path)
    if path.exists():
        if _json(path).get("jobId") != job:
            raise ProgramError("The completed transaction does not own the update gate.")
        path.unlink()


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
    runtime = require_lease(staging, check_environment=False)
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
    _atomic(build / CAPABILITY, {"programLeaseProtocol": 1, "activeProgramProtocol": 1,
        "qpetHome": str(home), "assemblySha256": runtime["assemblySha256"], "dotnet": str(dotnet),
        "dotnetSha256": hashlib.sha256(dotnet.read_bytes()).hexdigest()})
    desktop = target / "desktop"
    _copy_program(staging / "desktop", desktop)
    _atomic(desktop / "runtime.json", {**runtime, "assembly": str(build / assembly.name), "qpetHome": str(home), "dataHome": str(home)})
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


def program_identity(home: Path) -> str:
    require_lease(home)
    return hashlib.sha256(json.dumps(_fingerprint(home / "desktop"), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def switch(home: Path, desired: str) -> None:
    """Switch the desktop program at the fixed location all old shortcuts use.

    Caller holds lifecycle locks and already journaled old/target owners. The
    recognized .old directory is intentionally durable across process death.
    """
    if not OWNER.fullmatch(desired):
        raise ProgramError("Invalid Q-PET program generation ID.")
    desk, displaced = home / "desktop", home / ".desktop-program-old"
    pending = home / ".desktop-program-next"
    store = home / "program-generations"
    for path in (desk, displaced, pending, store, store / desired, store / desired / "desktop"):
        _plain(path)
    recover_desktop_directory(home)
    if not desk.is_dir():
        raise ProgramError("The installed Q-PET desktop is missing.")
    old = current_owner(home)
    if old == desired:
        return
    old_snapshot = store / old / "desktop"
    _plain(old_snapshot)
    if not old_snapshot.exists():
        old_snapshot.parent.mkdir(parents=True, exist_ok=True)
        saving = old_snapshot.with_name("archive-incomplete")
        _plain(saving)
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
