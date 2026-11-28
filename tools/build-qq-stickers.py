"""Export the eight local Q-PET reply stickers accepted by the OneBot sender."""
from pathlib import Path
from PIL import Image

root=Path(__file__).resolve().parents[1]
out=root/"art"/"stickers";out.mkdir(exist_ok=True)
for i,name in enumerate(("doze","stretch","coffee","inspect","snack","blush","cube","surprise")):
    with Image.open(root/"art"/"hd"/"384"/f"g-{i}-2.webp") as im:
        im.thumbnail((256,276), Image.Resampling.LANCZOS)
        im.save(out/(name+".png"),optimize=True)
