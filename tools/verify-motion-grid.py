"""Check all direct pairs of registered poses, including the minimum area between sampled endpoints."""
import hashlib
import json
from pathlib import Path
import numpy as np

base_dir=Path(__file__).resolve().parents[1]/"art/hd"
meta=json.loads((base_dir/"motion.json").read_text("utf-8"))
data=(base_dir/"motion-grid.bin").read_bytes()
assert hashlib.sha256(data).hexdigest()==meta["sha256"]
ny,nx=meta["rows"],meta["columns"]
uv=np.frombuffer(data,dtype="<i2").astype(np.float64).reshape(-1,ny,nx,2)/meta["unit"]
assert len(uv)==len(meta["poses"])==105 and not np.any(uv[0])
movement=np.linalg.norm(uv*np.array([3840,4160]),axis=3).max(axis=(1,2))
xx,yy=np.meshgrid(np.linspace(0,1,nx),np.linspace(0,1,ny));uv+=np.stack((xx,yy),axis=-1)
def cross(a,b):return a[...,0]*b[...,1]-a[...,1]*b[...,0]
def edges(a):
    q,p,s,t=a[:,:-1,:-1],a[:,:-1,1:],a[:,1:,:-1],a[:,1:,1:]
    return np.concatenate((p-q,t-q),axis=2),np.concatenate((t-q,s-q),axis=2)
e,f=edges(uv);minimum=1.0;pairs=0
for i in range(len(e)-1):
    de,df=e[i+1:]-e[i],f[i+1:]-f[i]
    aa=cross(de,df);bb=cross(de,f[i])+cross(e[i],df);cc=cross(e[i],f[i])
    # Triangle area is a quadratic during a linear morph. Its exact interior extremum
    # verifies every time sample, including eased timing and reverse playback.
    with np.errstate(divide="ignore",invalid="ignore"):
        t=np.clip(np.divide(-bb,2*aa,out=np.zeros_like(bb),where=aa>0),0,1)
    lowest=np.minimum(np.minimum(cc,aa+bb+cc),aa*t*t+bb*t+cc)
    minimum=min(minimum,float(lowest.min()));pairs+=len(de)
assert minimum>0,minimum
assert (movement[1:]>1).all(),movement.min()
print(json.dumps(dict(poses=len(uv),nonstatic=int((movement>1).sum()),vertices=nx*ny,triangles=(nx-1)*(ny-1)*2,
    unorderedPairs=pairs,directedPairs=pairs*2,minimumRelativeArea=minimum*(nx-1)*(ny-1),maximumMotionPixels4k=round(float(movement.max()),2))))
