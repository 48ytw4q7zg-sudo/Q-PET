"""Exercise the installed private Git and media binaries without system copies.

Creates only temporary fixture repositories/audio below suite/cache. It does
not read provider credentials, start QQ, contact a network service, or modify a
global Git configuration. Run after the real Windows suite installation (and
again after relocation) to verify the exact deployed executables.
"""
from __future__ import annotations

import argparse
import array
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave


def run(argv: list[str], *, env: dict[str, str], cwd: Path, timeout: int = 45) -> str:
    # Windows CreateProcess may search the parent process PATH rather than the
    # supplied child environment. Resolve fixture commands explicitly first.
    if not Path(argv[0]).is_absolute():
        executable = shutil.which(argv[0], path=env["PATH"])
        if not executable:
            raise RuntimeError(f"The isolated PATH does not contain {argv[0]}.")
        argv = [executable, *argv[1:]]
    result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode:
        # The commands use fixture data only. Keep failure output bounded.
        raise RuntimeError(f"{Path(argv[0]).name} failed ({result.returncode}): "
                           f"{(result.stderr or result.stdout)[-2500:]}")
    return result.stdout.strip()


def inspect(suite_root: Path) -> dict:
    if os.name != "nt":
        raise RuntimeError("The pinned native runtime smoke requires Windows x64.")
    root = suite_root.resolve()
    installation = json.loads((root / "state/install.json").read_text("utf-8-sig"))
    if Path(installation["root"]).resolve() != root or (root / "state/relocation-pending.json").exists():
        raise RuntimeError("Repair the moved suite with the installer before testing its executables.")
    tools: dict[str, Path] = {}
    for name in ("git", "ffmpeg", "ffprobe"):
        entry = Path(installation["paths"][name]).resolve()
        if not entry.is_relative_to(root / "runtime") or not entry.is_file():
            raise RuntimeError(f"The installed {name} must exist in the current private runtime.")
        tools[name] = entry
    astrbot_python = root / "runtime/uv-tools/astrbot/Scripts/python.exe"
    if not astrbot_python.is_file():
        raise RuntimeError("The installed AstrBot Python environment is missing.")
    with tempfile.TemporaryDirectory(prefix="native-runtime-smoke-", dir=root / "cache") as temporary:
        work = Path(temporary)
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
        system = Path(os.environ["SystemRoot"])
        # Deliberately exclude the runner/user's global Git and FFmpeg. Windows
        # system utilities remain available for native DLL/process startup.
        search = [tools["git"].parent, tools["ffmpeg"].parent, system / "System32", system]
        env["PATH"] = os.pathsep.join(str(path) for path in dict.fromkeys(search))
        empty_git_config = work / "gitconfig"
        empty_git_config.write_text("", "utf-8")
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(empty_git_config),
                   GIT_TERMINAL_PROMPT="0", GIT_ATTR_NOSYSTEM="1", PYTHONUTF8="1",
                   PYTHONIOENCODING="utf-8", ASTRBOT_ROOT=str(work / "astrbot"))
        for name, entry in tools.items():
            found = shutil.which(name, path=env["PATH"])
            if not found or Path(found).resolve() != entry:
                raise RuntimeError(f"{name} does not resolve to the private suite executable.")

        source, clone = work / "source repository", work / "cloned repository"
        run(["git", "init", "--quiet", "--initial-branch=main", str(source)], env=env, cwd=work)
        fixture = "Q-PET managed Git fixture\n"
        (source / "plugin-fixture.txt").write_text(fixture, "utf-8")
        run(["git", "-C", str(source), "add", "--", "plugin-fixture.txt"], env=env, cwd=work)
        run(["git", "-C", str(source), "-c", "user.name=Q-PET test", "-c",
             "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
             "commit", "--quiet", "-m", "Local plugin fixture"], env=env, cwd=work)
        run(["git", "clone", "--quiet", "--no-hardlinks", "--", str(source), str(clone)], env=env, cwd=work)
        if (clone / "plugin-fixture.txt").read_text("utf-8") != fixture:
            raise RuntimeError("The private Git clone did not preserve fixture content.")
        source_head = run(["git", "-C", str(source), "rev-parse", "HEAD"], env=env, cwd=work)
        clone_head = run(["git", "-C", str(clone), "rev-parse", "HEAD"], env=env, cwd=work)
        if source_head != clone_head:
            raise RuntimeError("The private Git clone has the wrong commit.")

        original, encoded, decoded = work / "original.wav", work / "encoded.flac", work / "decoded.wav"
        rate, frames = 16000, 6400
        samples = array.array("h", (int(1200 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(frames)))
        with wave.open(str(original), "wb") as output:
            output.setparams((1, 2, rate, frames, "NONE", "not compressed"))
            output.writeframes(samples.tobytes())
        prefix = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        run(prefix + ["-i", str(original), "-c:a", "flac", str(encoded)], env=env, cwd=work)
        run(prefix + ["-i", str(encoded), "-c:a", "pcm_s16le", str(decoded)], env=env, cwd=work)
        with wave.open(str(original), "rb") as before, wave.open(str(decoded), "rb") as after:
            if before.getparams() != after.getparams() or before.readframes(frames) != after.readframes(frames):
                raise RuntimeError("The lossless FFmpeg fixture roundtrip changed the audio.")
        measured = json.loads(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                   "-of", "json", str(encoded)], env=env, cwd=work))
        if abs(float(measured["format"]["duration"]) - frames / rate) > 0.03:
            raise RuntimeError("The private ffprobe reported the wrong duration.")

        # Use the actual installed upstream utility, not a duplicate adapter.
        # Its bare ffmpeg/ffprobe calls must inherit the same private PATH.
        native = """
import asyncio, json
from pathlib import Path
from astrbot.core.utils.media_utils import convert_audio_format, get_media_duration
async def check():
    result = await convert_audio_format('original.wav', 'ogg', 'astrbot.ogg')
    duration = await get_media_duration(result)
    assert Path(result).stat().st_size > 0
    assert duration is not None and 300 <= duration <= 500
    print(json.dumps({'nativeAstrBotMedia': True, 'durationMs': duration}))
asyncio.run(check())
"""
        output = run([str(astrbot_python), "-I", "-B", "-X", "utf8", "-c", native], env=env, cwd=work)
        native_result = json.loads(output.splitlines()[-1])
        return {
            "ok": True,
            "globalToolsExcluded": True,
            "gitClone": source_head == clone_head,
            "losslessAudioRoundtrip": True,
            "ffprobeDurationSeconds": float(measured["format"]["duration"]),
            **native_result,
            "versions": {
                "git": run(["git", "--version"], env=env, cwd=work),
                "ffmpeg": run(["ffmpeg", "-version"], env=env, cwd=work).splitlines()[0],
                "ffprobe": run(["ffprobe", "-version"], env=env, cwd=work).splitlines()[0],
            },
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite-root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(inspect(args.suite_root), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
