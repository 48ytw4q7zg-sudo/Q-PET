"""Gather Q-PET engineering evidence from a release's local QA directory."""
import argparse
import json
import re
import subprocess
from pathlib import Path

parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("qa",type=Path)
args=parser.parse_args();qa=args.qa.resolve();here=Path(__file__).resolve().parent;repo=here.parent
def read(p):return json.loads(p.read_text("utf-8-sig"))
def put(p,value):
    p.parent.mkdir(exist_ok=True,parents=True);p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n","utf-8",newline="\n")
m=read(qa/"4k-final/motion-4k.json");page=m["checks"]["page"]
geometry=read(qa/"quarter-fallback/task-window-observed.json")
assert m["ok"] and geometry["panelRows"]==58 and geometry["software"]["steps"]==37
put(here/"measurements/render-4k.json",{"electron":m["electron"],"chrome":m["chrome"],"platform":m["platform"],"gpu":page["gpu"],
    "geometry":page["geometry"],"cold":page["cold"],"warm":page["warm"],"frames":page["frames"],"motion":page["motion"],"rapid":page["rapid"],
    "plays":page["plays"],"alphaSamples":page["pixels"]})
put(here/"measurements/desktop-window.json",geometry)
put(here/"measurements/edge-comparisons.json",read(qa/"edge-comparisons.json"))
checks={}
for name in ("core","panel","tasks","social","agents","import","providers","qq"):
    p=qa/("qq-ack.log" if name=="qq" else "go-"+name+".log")
    lines=p.read_text("utf-8-sig").splitlines()
    labels=[l[5:] for l in lines if l.startswith("PASS ") and not l.endswith(" assertions")]
    if not labels:raise ValueError("Missing test result: "+name)
    checks[name]=labels
put(here/"measurements/regressions.json",checks)
art=read(qa/"art-audit.json")
mesh=json.loads(subprocess.check_output(["python",str(repo/"tools/verify-motion-grid.py")],text=True))
movie=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-select_streams","v:0","-show_entries",
    "stream=width,height,avg_frame_rate,nb_read_frames,codec_name","-of","json",str(repo/"previews/motion-4k60.mp4")],text=True))["streams"][0]
live=read(qa/"live-verified.json")
put(here/"verification.json",dict(date="2026-11-29",assets=art,mesh=mesh,movie=movie,
    animation=dict(gpu=page["gpu"]["renderer"],width=page["geometry"]["canvasWidth"],height=page["geometry"]["canvasHeight"],
        renderer=page["geometry"]["renderer"],coldFps=page["cold"]["windowFps"],continuousFps=page["warm"]["windowFps"],
        medianFps=page["warm"]["fpsMedian"],samplesPerSwitch=37,rapidSequence=[p["name"] for p in page["rapid"]]),
    windows=dict(quarterLimit=geometry["largest"],workArea=geometry["workArea"],cardWidth=geometry["native"]["width"],fullPanelRows=geometry["panelRows"],topmost=True),
    realModel=dict(source="CC Switch",agent=live["agent"],model=live["selectedModel"],verifiedImportedFields=live["piModelsEqual"] and live["piBaseEqual"] and live["piProtocolEqual"],
        smokeQuestion="三加四等于几",answer="7",containsPrivateConversation=False),
    qq=dict(environment="本机模拟 OneBot 网关与测试模型",realAccountConnected=False,checks=len(checks["qq"])),
    regressionCounts={k:len(v) for k,v in checks.items()}))

# Historical briefs and verdicts stay traceable without storing accounts, connection errors or conversations.
def portable(s):
    for p,repl in [(str(qa),"{QA}"),(str(repo),"{REPO}"),(str(qa.parent.parent),"{WORKSPACE}"),(str(Path.home()),"{USER}")]:
        for spelling in (p,p.replace("\\","/"),p.replace("\\","\\\\")):s=re.sub(re.escape(spelling),lambda _:repl,s,flags=re.I)
    return re.sub(r"(?:sk-(?:local-|ant-)[\w-]{8,}|github_pat_[A-Za-z0-9_]{10,}|gh[pousr]_[A-Za-z0-9]{15,})","[credential omitted]",s)
reviews=[]
for p in sorted(qa.glob("*.json")):
    try:r=read(p)
    except (OSError,ValueError):continue
    if not isinstance(r,dict) or "events" not in r or "exitCode" not in r:continue
    events=r["events"];messages=[e for e in events if e.get("type")=="message_end"]
    errors=[e for e in messages if e.get("reason")=="error" or e.get("error")]
    final=messages[-1] if messages else {};name=p.stem
    brief=next((f for f in [qa/(name.replace("-evidence","")+".txt"),qa/(name.replace("-worker","-prompt").replace("-recovery","-prompt")+".txt")] if f.exists()),None)
    reviews.append(dict(lane=name,elapsedSeconds=r["elapsedSeconds"],exitCode=r["exitCode"],model=final.get("model"),embeddedErrors=len(errors),
        readPaths=sorted({portable(e["path"]) for e in events if e.get("tool")=="read" and isinstance(e.get("path"),str)}),
        inputTokens=sum(e.get("input") or 0 for e in messages),outputTokens=sum(e.get("output") or 0 for e in messages),
        brief=portable(brief.read_text("utf-8-sig")) if brief else None,result=portable(final.get("text","")) or None))
put(here/"review/lane-history.json",reviews)
put(here/"qq-upstreams.json",read(qa/"qq-sources.json"))
print("Release evidence collected",len(reviews),"lanes")
