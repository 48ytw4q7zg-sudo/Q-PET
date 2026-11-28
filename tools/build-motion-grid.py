"""Track the original registered poses to a common triangle mesh for live motion interpolation."""
import hashlib
import json
import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
NX,NY=33,37
W,H=384,416
def image(root,name):
    rgba=np.asarray(Image.open(root/"384"/(name+".webp")).convert("RGBA")).astype(np.float32)/255
    alpha=rgba[:,:,3]
    grey=cv2.cvtColor(rgba[:,:,:3],cv2.COLOR_RGB2GRAY)
    # A neutral matte gives both the internal line art and the silhouette trackable contrast.
    return np.uint8(np.clip((grey*.70+.28)*alpha+.12*(1-alpha),0,1)*255)

def sample(field,points):
    return cv2.remap(field,points[:,:,0].astype(np.float32),points[:,:,1].astype(np.float32),
                     cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)

def signed_area(a,b,c):
    left=b-a;right=c-a
    return left[:,:,0]*right[:,:,1]-left[:,:,1]*right[:,:,0]

def build(root):
    manifest=json.loads((root/"poses.json").read_text("utf-8"))
    xs,ys=np.meshgrid(np.linspace(0,W-1,NX,dtype=np.float32),np.linspace(0,H-1,NY,dtype=np.float32))
    base=np.dstack((xs,ys))
    # Taper to the outside of the canvas, preserving the original registration and image corners.
    fade=np.minimum(np.minimum(xs,W-1-xs)/(W*.10),np.minimum(ys,H-1-ys)/(H*.08)).clip(0,1)[:,:,None]
    dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    dis.setFinestScale(0);dis.setGradientDescentIterations(28);dis.setVariationalRefinementIterations(5)
    cv2.setNumThreads(3)
    neutral=image(root,"s-0-0")
    unit=np.array([W-1,H-1],dtype=np.float32)
    previous=neutral;previous_grid=base;last_group=''
    encoded=[];max_moves=[]
    for name in manifest["poses"]:
        group,col=name.rsplit("-",1);frame=image(root,name)
        if col=="0" or group!=last_group:
            previous=neutral;previous_grid=base
        if name=="s-0-0":target=base
        else:
            forward=dis.calc(previous,frame,None)
            backward=dis.calc(frame,previous,None)
            flow=sample(cv2.GaussianBlur(forward,(0,0),3),previous_grid)
            error=np.linalg.norm(flow+sample(backward,previous_grid+flow),axis=2)
            confidence=np.clip(1-error/20,.20,1)[:,:,None]
            field=(previous_grid+flow*confidence-base)
            field=cv2.GaussianBlur(field,(3,3),.6)*fade
            field=np.clip(field,-unit*.22,unit*.22)
            # Pull back only locally folded cells. All intermediate vertices share the same topology.
            baseline=(W-1)*(H-1)/((NX-1)*(NY-1))
            for _ in range(24):
                t=base+field
                a,b,c,e=t[:-1,:-1],t[:-1,1:],t[1:,:-1],t[1:,1:]
                bad=(np.minimum(signed_area(a,b,e),signed_area(a,e,c))<baseline*.18)
                if not bad.any():break
                affected=np.zeros((NY,NX),np.uint8)
                for oy,ox in ((0,0),(0,1),(1,0),(1,1)):affected[oy:NY-1+oy,ox:NX-1+ox]|=bad
                smooth=cv2.GaussianBlur(field,(5,5),1.35)*.86
                field=np.where(affected[:,:,None].astype(bool),smooth,field)*fade
            # A positive symmetric Jacobian for every cell stays positive for *any* mixture
            # of the 105 fields, including direct switches between unrelated gesture groups.
            def min_eigen(field):
                q,p,s,z=field[:-1,:-1],field[:-1,1:],field[1:,:-1],field[1:,1:]
                def eigen(dx,dy):
                    dx=dx*((NX-1)/(W-1));dy=dy*((NY-1)/(H-1))
                    return (dx[:,:,0]+dy[:,:,1]-np.hypot(dx[:,:,0]-dy[:,:,1],dx[:,:,1]+dy[:,:,0]))/2
                return np.minimum(eigen(p-q,z-p),eigen(z-s,s-q))
            for _ in range(18):
                bad=min_eigen(field)<-.75
                if not bad.any():break
                mask=np.zeros((NY,NX),np.uint8)
                for oy,ox in ((0,0),(0,1),(1,0),(1,1)):mask[oy:NY-1+oy,ox:NX-1+ox]|=bad
                field=np.where(mask[:,:,None].astype(bool),cv2.GaussianBlur(field,(5,5),1.5)*.9,field)*fade
            worst=float(min_eigen(field).min())
            if worst<-.80:field*=.80/-worst
            target=base+field
        max_moves.append(float(np.linalg.norm(target-base,axis=2).max()))
        encoded.append(np.rint((target-base)/unit*32767).astype('<i2').tobytes())
        previous,previous_grid,last_group=frame,target,group
    blob=b''.join(encoded)
    meta=dict(version=1,columns=NX,rows=NY,unit=32767,poses=manifest["poses"],sha256=hashlib.sha256(blob).hexdigest())
    (root/"motion-grid.bin").write_bytes(blob)
    (root/"motion.json").write_text(json.dumps(meta,indent=2)+"\n",encoding="utf-8",newline="\n")
    print(json.dumps(dict(poses=len(encoded),vertices=NX*NY,bytes=len(blob),sha256=meta["sha256"],moving=sum(v>0 for v in max_moves),maximumPxAt384=max(max_moves))))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,default=ROOT/"art/hd")
    build(p.parse_args().root)
