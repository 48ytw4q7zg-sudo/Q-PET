"""Real reviewed Python inputs for otherwise-small source build fixtures."""
import json
from pathlib import Path
import shutil
import sys

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "tools/suite"))
import python_dependencies


def copy_python_dependencies(destination: Path) -> None:
    for name in sorted(python_dependencies.INPUTS | python_dependencies.LOCKS | {
        python_dependencies.RECORD, "tools/suite/python_dependencies.py", "tools/suite/QPetPythonBuild.ps1",
        "tools/suite/QPetPythonIdentity.ps1", "tools/suite/QPetSuite.psm1", "tools/Install-QPetSuite.ps1",
    }):
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, target)
    lock_path = destination / "deploy/components.lock.json"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    original = json.loads((REPO / "deploy/components.lock.json").read_text("utf-8-sig"))
    lock = json.loads(lock_path.read_text()) if lock_path.exists() else original
    lock.setdefault("bootstrap", {}).update({key: original["bootstrap"][key] for key in ("uv", "maiPluginSdk")})
    for key in ("astrbot", "maibot", "maiOneBot"):
        lock.setdefault("components", {}).setdefault(key, {}).update(original["components"][key])
    lock_path.write_text(json.dumps(lock), "utf-8")
