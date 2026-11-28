"""Run the real Electron 4K animation benchmark against an isolated Q-PET profile."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import Request,urlopen

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("assembly",type=Path);parser.add_argument("--core",required=True,type=Path)
parser.add_argument("--scratch",type=Path,required=True);args=parser.parse_args()
root=Path(__file__).resolve().parents[1];dll=args.assembly.resolve(strict=True);d=args.scratch.resolve();d.mkdir(parents=True,exist_ok=True)
electron=Path(os.environ["LOCALAPPDATA"])/"Q-PET/desktop/node_modules/electron/dist/electron.exe"
with tempfile.TemporaryDirectory(dir=d,prefix="bench-",ignore_cleanup_errors=True) as tmp:
    q=Path(tmp);state=q/"state";state.mkdir()
    env=dict(os.environ,Q_PET_DATA_DIR=str(state),Q_PET_SESSIONS_DIR=str(q/"sessions"))
    def cli(*argv):return subprocess.check_output(["dotnet",str(dll),*argv],env=env,text=True,timeout=35).strip()
    try:
        cli("--use-core",str(args.core.resolve(strict=True)));url=cli("--url")
        data=json.dumps(dict(renderer="live2d",reducedMotion=False,watchCodex=False,idleGestures=False)).encode()
        with urlopen(Request(url+"api/settings",data=data,headers={"Content-Type":"application/json","Origin":url.rstrip("/"),"X-Q-Pet":"panel"}),timeout=10) as res:assert res.status==200
        env.update(QPET_QA_URL=url,QPET_QA_REPORT=str(d/"motion-4k.json"))
        (q/"package.json").write_text('{"name":"qpet-motion-check","version":"1.0.0","main":"main.cjs"}',"utf-8")
        shutil.copyfile(root/"panel/tests/motion-4k.cjs",q/"main.cjs")
        run=subprocess.run([str(electron),str(q)],cwd=q,env=env,capture_output=True,timeout=170)
        report=json.loads((d/"motion-4k.json").read_text("utf-8"));page=report["checks"].get("page",{})
        print(json.dumps(dict(ok=report["ok"],failures=report["failures"],cold=page.get("cold"),warm=page.get("warm"),frames=page.get("frames")),ensure_ascii=False))
        if run.returncode or not report["ok"]:raise SystemExit(1)
    finally:cli("--stop-panel")
