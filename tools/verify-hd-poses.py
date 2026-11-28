"""Audit every shipped tier, its transparency, native coverage, and the neural face reconstruction."""
import json
from pathlib import Path
from PIL import Image, ImageChops, ImageStat

root=Path(__file__).resolve().parents[1]
directory=root/"art/hd"
manifest=json.loads((directory/"poses.json").read_text("utf-8"))
counts=(6,8,8,4,5,8,6,6,6,8,8)
expected={f"s-{r}-{c}" for r,n in enumerate(counts) for c in range(n)}
expected.update(f"g-{r}-{c}" for r in range(8) for c in range(4))
assert set(manifest["poses"])==expected and len(expected)==105
total=0
for w in manifest["widths"]:
    files=list((directory/str(w)).glob("*.webp"))
    assert {p.stem for p in files}==expected
    for p in files:
        with Image.open(p) as im:
            assert im.size==(w,w*13//12) and im.mode=="RGBA",p
            sample=im.resize((96,104)).getchannel("A")
            assert sample.getextrema()==(0,255) and sample.getbbox(),p
        total+=p.stat().st_size
with Image.open(root/"pets/q-pet/spritesheet.webp") as orig,Image.open(directory/"3840/s-0-0.webp") as hi:
    crop=(54,24,137,84)
    before=orig.crop(crop).resize((415,300),Image.Resampling.LANCZOS).convert("RGB")
    after=hi.crop(tuple(v*20 for v in crop)).resize(before.size,Image.Resampling.LANCZOS).convert("RGB")
    diff=ImageStat.Stat(ImageChops.difference(before,after)).mean
    assert sum(diff)>3,diff
print(json.dumps(dict(poses=len(expected),native=sum(counts),gestures=32,files=420,bytes=total,widths=manifest["widths"],faceMeanAbsoluteDifference=diff)))
