"""Export a reproducible, constant-frame-rate demonstration from Q-PET's 4K textures and tracked mesh."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import cv2
import numpy as np
from PIL import Image

gestures=("doze","stretch","coffee","inspect","snack","blush","cube","surprise")
root=Path(__file__).resolve().parents[1]/"art/hd"
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("output",type=Path);parser.add_argument("--gesture",choices=gestures,default="coffee")
parser.add_argument("--width",type=int,choices=[384,960,1920,3840],default=3840)
parser.add_argument("--fps",type=int,default=60);parser.add_argument("--encoder",choices=["hevc_nvenc","libx265"],default="hevc_nvenc")
parser.add_argument("--preview",type=Path)
args=parser.parse_args()
if not 30<=args.fps<=120:parser.error("--fps must be 30..120")
cv2.setNumThreads(4);width=args.width;height=width*13//12
m=json.loads((root/"motion.json").read_text("utf-8"));nx,ny=m["columns"],m["rows"]
fields=np.frombuffer((root/"motion-grid.bin").read_bytes(),dtype="<i2").astype(np.float32).reshape(-1,ny,nx,2)/m["unit"]
xx,yy=np.meshgrid(np.linspace(0,1,nx),np.linspace(0,1,ny));rest=np.stack((xx,yy),axis=-1).astype(np.float32)
uv={key:(rest+v).reshape(-1,2) for key,v in zip(m["poses"],fields)}
index=gestures.index(args.gesture);names=["s-0-0",*[f"g-{index}-{i}" for i in range(4)]]
textures={}
for name in names:
    with Image.open(root/str(width)/(name+".webp")) as file:
        img=file.convert("RGBA");matte=Image.new("RGBA",img.size,(25,32,46,255));matte.alpha_composite(img)
        textures[name]=np.asarray(matte.convert("RGB"))
tri=np.array([t for y in range(ny-1) for x in range(nx-1) for i in [y*nx+x] for t in ((i,i+1,i+nx+1),(i,i+nx+1,i+nx))])
# Only the coordinate field is sampled on this lattice. Every output pixel samples the chosen full-resolution texture.
gw,gh=384,416
gx,gy=np.meshgrid((np.arange(gw,dtype=np.float32)+.5)/gw,(np.arange(gh,dtype=np.float32)+.5)/gh)
grid=np.stack((gx,gy),axis=-1)
def render(a,b,k):
    if a==b or k==0:return textures[a]
    target=uv[a]*(1-k)+uv[b]*k;verts=target[tri];labels=np.zeros((gh,gw),np.int32)
    polygons=np.rint((verts*np.array([gw,gh])-.5)*256).astype(np.int32)
    for n,p in enumerate(polygons):cv2.fillConvexPoly(labels,p,int(n),lineType=cv2.LINE_8,shift=8)
    edges=verts[:,1:]-verts[:,:1];inverse=np.linalg.inv(edges)
    local=np.einsum("...i,...ij->...j",grid-verts[labels,0],inverse[labels])
    def sample(name):
        v=uv[name][tri];coords=v[labels,0]+np.einsum("...i,...ij->...j",local,(v[:,1:]-v[:,:1])[labels])
        coords=coords*np.array([width,height],np.float32)-.5
        coords=cv2.resize(coords,(width,height),interpolation=cv2.INTER_LINEAR)
        return cv2.remap(textures[name],coords,None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    return cv2.addWeighted(sample(a),1-k,sample(b),k,0)
args.output.parent.mkdir(parents=True,exist_ok=True)
tmp=args.output.with_name(args.output.stem+".partial.mp4")
base=["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y","-f","rawvideo","-pixel_format","rgb24","-video_size",f"{width}x{height}","-framerate",str(args.fps),"-i","pipe:0","-an"]
enc=["-c:v","hevc_nvenc","-preset","p4","-rc","constqp","-qp","22"] if args.encoder=="hevc_nvenc" else ["-c:v","libx265","-preset","ultrafast","-crf","22","-x265-params","pools=4:log-level=error"]
video=subprocess.Popen(base+enc+["-pix_fmt","yuv420p","-tag:v","hvc1","-movflags","+faststart",str(tmp)],stdin=subprocess.PIPE)
frames=[];count=0;transition=max(36,round(args.fps*.64));motion=round(args.fps*1.65)
try:
    for f in range(transition+motion+transition):
        if f<transition:a,b,k=names[0],names[1],f/(transition-1)
        elif f<transition+motion:
            v=1.5-1.5*math.cos((f-transition)/(motion-1)*2*math.pi);i=min(3,math.floor(v));a,b,k=names[i+1],names[min(3,i+1)+1],v-i
        else:a,b,k=names[1],names[0],(f-transition-motion)/(transition-1)
        if f<transition or f>=transition+motion:k=k*k*(3-2*k)
        pixels=render(a,b,k);video.stdin.write(memoryview(pixels).cast("B"));count+=1
        if args.preview and f%2==0:frames.append(Image.fromarray(cv2.resize(pixels,(384,416),interpolation=cv2.INTER_AREA)))
finally:
    video.stdin.close();code=video.wait()
    if code==0 and count==2*transition+motion:os.replace(tmp,args.output)
    elif tmp.exists():tmp.unlink()
if code or count!=2*transition+motion:raise SystemExit("Movie encoder failed")
if args.preview:frames[0].save(args.preview,save_all=True,append_images=frames[1:],duration=round(2000/args.fps),loop=0,quality=88,method=4)
print(json.dumps(dict(width=width,height=height,fps=args.fps,frames=count,gesture=args.gesture)))
