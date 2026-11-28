"""Pack 4K WebP masters into GPU-native BC3 textures for smooth first-use animation."""
import argparse
import gzip
import io
import json
import os
from pathlib import Path
from PIL import Image,ImageChops

def build(root):
    output=root/"gpu";output.mkdir(exist_ok=True)
    poses=json.loads((root/"poses.json").read_text("utf-8"))["poses"]
    for name in poses:
        with Image.open(root/"3840"/(name+".webp")) as source:
            rgba=source.convert("RGBA");alpha=rgba.getchannel("A")
            premult=Image.merge("RGBA",(*[ImageChops.multiply(rgba.getchannel(c),alpha) for c in "RGB"],alpha))
            buf=io.BytesIO();premult.save(buf,format="DDS",pixel_format="DXT5")
        data=buf.getvalue()
        if data[84:88]!=b"DXT5" or len(data)!=128+3840*4160:raise ValueError("Unexpected BC3 output")
        dest=output/(name+".dds.gz");tmp=dest.with_suffix(".part")
        tmp.write_bytes(gzip.compress(data,compresslevel=3,mtime=0));os.replace(tmp,dest)
    print(f"{len(poses)} premultiplied 3840x4160 BC3 textures")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1]/"art/hd")
    build(p.parse_args().root)
