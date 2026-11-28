"""Download the published free Real-ESRGAN model and verify its bytes before offline PyTorch inference."""
import argparse
import hashlib
import os
from pathlib import Path
import tempfile
from urllib.request import urlopen

source="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-animevideov3.pth"
expected="b8a8376811077954d82ca3fcf476f1ac3da3e8a68a4f4d71363008000a18b75d"
p=argparse.ArgumentParser(description=__doc__);p.add_argument("destination",type=Path);args=p.parse_args()
dest=args.destination.resolve();dest.parent.mkdir(exist_ok=True,parents=True)
with urlopen(source,timeout=45) as response:data=response.read(2504013)
if len(data)!=2504012 or hashlib.sha256(data).hexdigest()!=expected:raise SystemExit("Model integrity check failed")
with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as temp:temp.write(data);name=temp.name
try:os.replace(name,dest)
finally:
    if os.path.exists(name):os.unlink(name)
print(expected)
