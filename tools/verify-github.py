"""Verify the GitHub main tree and the downloadable source ZIP against the committed resource ledger."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("--repo",default="48ytw4q7zg-sudo/Q-PET")
parser.add_argument("--scratch",type=Path,required=True)
args=parser.parse_args();root=Path(__file__).resolve().parents[1];d=args.scratch.resolve();d.mkdir(parents=True,exist_ok=True)
def git(*params):return subprocess.check_output(["git","-C",str(root),*params])
def gh(route):return json.loads(subprocess.check_output(["gh","api","repos/"+args.repo+route]))
head=git("rev-parse","HEAD").decode().strip()
assert gh("/git/ref/heads/main")["object"]["sha"]==head
remote=gh("/git/trees/"+head+"?recursive=1");assert not remote["truncated"]
expected={}
for record in git("ls-tree","-r","-z","HEAD").decode().split("\0"):
    if record:
        header,name=record.split("\t",1);expected[name]=header.split()[2]
assert expected=={e["path"]:e["sha"] for e in remote["tree"] if e["type"]=="blob"},"Remote tree mismatch"
ledger=git("show","HEAD:SHA256SUMS.txt")
sums={line.split("  ",1)[1]:line.split("  ",1)[0] for line in ledger.decode().splitlines()}
sums["SHA256SUMS.txt"]=hashlib.sha256(ledger).hexdigest()
assert set(sums)==set(expected)
with tempfile.TemporaryDirectory(dir=d) as temp:
    archive=Path(temp)/"source.zip"
    with archive.open("wb") as out:subprocess.run(["gh","api","repos/"+args.repo+"/zipball/"+head],stdout=out,check=True,timeout=420)
    with ZipFile(archive) as z:
        entries={name.split("/",1)[1]:name for name in z.namelist() if not name.endswith("/")}
        assert set(entries)==set(sums)
        for name,digest in sums.items():
            with z.open(entries[name]) as f:assert hashlib.file_digest(f,"sha256").hexdigest()==digest,name
    print(json.dumps(dict(head=head,verifiedBlobs=len(expected),verifiedSourceZipFiles=len(sums),sourceZipBytes=archive.stat().st_size)))
