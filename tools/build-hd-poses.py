"""Rebuild transparent, resolution-specific Q-PET poses with Real-ESRGAN AnimeVideo V3."""
import argparse
import hashlib
import json
import os
import runpy
from pathlib import Path
from statistics import median

import numpy as np
import torch
from PIL import Image
from scipy.ndimage import distance_transform_edt
from torch import nn
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[1]
WEIGHT_SHA = "b8a8376811077954d82ca3fcf476f1ac3da3e8a68a4f4d71363008000a18b75d"
SOURCE = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-animevideov3.pth"
WIDTHS = (384, 960, 1920, 3840)
ROWS = (6, 8, 8, 4, 5, 8, 6, 6, 6, 8, 8)
STRIPS = ("rest", "desk", "snack", "play")
POSES_PER_STRIP = 8
EXPECTED_POSES = sum(ROWS) + len(STRIPS) * POSES_PER_STRIP
LANCZOS = Image.Resampling.LANCZOS

class AnimeVideo(nn.Module):
    """SRVGGNetCompact x4 inference. See sources/Real-ESRGAN-LICENSE.txt."""
    def __init__(self):
        super().__init__()
        layers = [nn.Conv2d(3, 64, 3, padding=1), nn.PReLU(64)]
        for _ in range(16):
            layers.extend([nn.Conv2d(64, 64, 3, padding=1), nn.PReLU(64)])
        layers.append(nn.Conv2d(64, 48, 3, padding=1))
        self.body = nn.Sequential(*layers)

    def forward(self, pixels):
        return F.pixel_shuffle(self.body(pixels), 4) + F.interpolate(pixels, scale_factor=4, mode="nearest")

def expected_pose_ids():
    """Published order: every native sheet cell, then eight poses per gesture strip."""
    native = [f"s-{row}-{col}" for row, count in enumerate(ROWS) for col in range(count)]
    gestures = [f"g-{row * 2 + i // 4}-{i % 4}" for row in range(len(STRIPS)) for i in range(POSES_PER_STRIP)]
    return native + gestures

def artwork():
    sheet = Image.open(ROOT / "pets/q-pet/spritesheet.webp").convert("RGBA")
    for row, count in enumerate(ROWS):
        for col in range(count):
            tile = sheet.crop((col*192, row*208, (col+1)*192, (row+1)*208))
            box = tile.getchannel("A").getbbox()
            if box is None:
                raise ValueError(f"Empty native cell s-{row}-{col}")
            yield f"s-{row}-{col}", tile.crop(box), box
    extract = runpy.run_path(str(ROOT / "tools/rebuild-gestures.py"))["extract"]
    directory = ROOT / "art/sources/poses"
    repairs = dict(zip(("snack", "play"), extract(Image.open(directory / "repair.png"), poses=2)))
    for row, group in enumerate(STRIPS):
        poses = extract(Image.open(directory / (group+".png")), skip_last=group in repairs)
        factors = [1.0] * len(poses)
        if group in repairs:
            raw, foot = repairs[group]
            factors.append(median(im.height for im, _ in poses)/raw.height)
            poses.append((raw, foot))
        if len(poses) != POSES_PER_STRIP:
            raise ValueError(f"{group} strip produced {len(poses)} poses, expected {POSES_PER_STRIP}")
        heights = [round(im.height*f) for (im, _), f in zip(poses, factors)]
        widths = [round(im.width*f) for (im, _), f in zip(poses, factors)]
        scale = min(193/median(heights), 198/max(heights), 172/max(widths))
        for i, ((raw, foot), factor) in enumerate(zip(poses, factors)):
            w, h = round(widths[i]*scale), round(heights[i]*scale)
            x = round(95-foot*factor*scale)
            yield f"g-{row*2+i//4}-{i%4}", raw, (x, 201-h, x+w, 201)

def enhance(model, image, device):
    array = np.asarray(image.convert("RGBA"))
    rgb = array[:, :, :3].copy()
    alpha = array[:, :, 3]
    outside = alpha < 48
    if outside.any() and not outside.all():
        nearest = distance_transform_edt(outside, return_distances=False, return_indices=True)
        rgb[outside] = rgb[tuple(nearest[:, outside])]
    def infer(rgb):
        tensor = torch.from_numpy(rgb.copy()).permute(2, 0, 1)[None].float().div_(255).to(device)
        h, w = rgb.shape[:2]
        result = np.empty((h*4,w*4,3), dtype=np.uint8)
        # 18 convolutions have an 18-pixel receptive radius. Keep borders outside each tile.
        for y in range(0,h,192):
            for x in range(0,w,192):
                ex, ey = min(w,x+192), min(h,y+192)
                sx, sy = max(0,x-18), max(0,y-18)
                tile = tensor[:,:,sy:min(h,ey+18),sx:min(w,ex+18)].contiguous(memory_format=torch.channels_last)
                out = model(tile)[:,:,4*(y-sy):4*(ey-sy),4*(x-sx):4*(ex-sx)]
                result[y*4:ey*4,x*4:ex*4] = out[0].clamp(0,1).mul(255).round().byte().permute(1,2,0).cpu().numpy()
        return Image.fromarray(result)
    first = infer(rgb)
    # The two learned passes precede the final registered resample. Limit intermediate
    # size for repeatable CPU builds and to avoid inventing fine lines on the source.
    first.thumbnail((600,600),LANCZOS)
    refined = infer(np.asarray(first))
    return refined, Image.fromarray(alpha)

def generate(args):
    if hashlib.sha256(args.weights.read_bytes()).hexdigest()!=WEIGHT_SHA:
        raise ValueError("Unexpected Real-ESRGAN weight digest")
    torch.set_num_threads(args.threads)
    device = torch.device(args.device or ("cuda" if torch.cuda.is_available() else "cpu"))
    model = AnimeVideo().eval().to(device, memory_format=torch.channels_last)
    weights = torch.load(args.weights, map_location="cpu", weights_only=True)
    model.load_state_dict(weights.get("params_ema", weights.get("params", weights)), strict=True)
    dest = args.output
    for width in WIDTHS:
        (dest / str(width)).mkdir(parents=True, exist_ok=True)
    pose_ids = []
    with torch.inference_mode():
        for name, raw, (x,y,right,bottom) in artwork():
            if name in pose_ids:
                raise ValueError(f"Duplicate pose id {name}")
            pose_ids.append(name)
            if args.only and name!=args.only:
                continue
            files = [dest/str(w)/(name+".webp") for w in WIDTHS]
            if args.resume and all(p.is_file() for p in files):
                continue
            rgb, alpha = enhance(model, raw, device)
            for width, path in zip(WIDTHS, files):
                size = ((right-x)*width//192,(bottom-y)*width//192)
                visible = rgb.resize(size,LANCZOS)
                visible.putalpha(alpha.resize(size,LANCZOS))
                output = Image.new("RGBA",(width,width*13//12))
                output.paste(visible,(x*width//192,y*width//192))
                tmp = path.with_suffix(".part")
                output.save(tmp,"WEBP",quality=91,method=3,alpha_quality=100,exact=False)
                os.replace(tmp,path)
            print(name, flush=True)
    if len(pose_ids)!=EXPECTED_POSES or len(set(pose_ids))!=EXPECTED_POSES:
        raise ValueError(f"Pose count {len(pose_ids)} ({len(set(pose_ids))} distinct), expected {EXPECTED_POSES}")
    if pose_ids!=expected_pose_ids():
        raise ValueError("Published pose names do not match the expected manifest order")
    if not args.only:
        manifest = dict(version=1,cell=[192,208],widths=WIDTHS,poses=pose_ids,model="realesr-animevideov3",weightsSha256=WEIGHT_SHA)
        (dest/"poses.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8",newline="\n")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weights", type=Path, help=SOURCE)
    parser.add_argument("--output", type=Path, default=ROOT/"art/hd")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--device")
    parser.add_argument("--only")
    parser.add_argument("--resume",action="store_true")
    generate(parser.parse_args())
