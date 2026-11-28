"""Rebuild the eight gesture rows from the four source strips and the corrected tail poses."""
import argparse
from pathlib import Path
from statistics import median
from PIL import Image, ImageChops

CELL_WIDTH, CELL_HEIGHT = 192, 208
STRIPS = ("rest", "desk", "snack", "play")

def alpha_sprite(source):
    red, green, blue = source.convert("RGB").split()
    non_green = ImageChops.lighter(red, blue)
    dominance = ImageChops.subtract(green, non_green)
    alpha = dominance.point(lambda value: round(255 * max(0, min(1, (118 - value) / 84))))
    # Retain blue/cyan hues. Suppress the green rim only in partially keyed pixels.
    rim = alpha.point(lambda value: 255 if 0 < value < 255 else 0)
    cap = non_green.point(lambda value: min(255, value + 11))
    green = Image.composite(ImageChops.darker(green, cap), green, rim)
    return Image.merge("RGBA", (red, green, blue, alpha))


def extract(source, poses=8, skip_last=False):
    image = alpha_sprite(source)
    mask = image.getchannel("A").point(lambda value: 255 if value > 32 else 0)
    x_projection, _ = mask.getprojection()
    fences = [0]
    for index in range(1, poses):
        nominal = round(image.width * index / poses)
        empty = [x for x in range(nominal - 46, nominal + 47) if x_projection[x] == 0]
        if not empty:
            raise ValueError(f"No safe gap between poses {index} and {index+1}")
        closest = min(empty, key=lambda x: abs(x - nominal))
        left = right = closest
        while left > 0 and x_projection[left - 1] == 0:
            left -= 1
        while right + 1 < image.width and x_projection[right + 1] == 0:
            right += 1
        fences.append((left + right) // 2)
    fences.append(image.width)
    pieces = []
    spans = list(zip(fences, fences[1:]))
    if skip_last:
        spans.pop()
    for left, right in spans:
        region = image.crop((left, 0, right, image.height))
        alpha = region.getchannel("A")
        solid = alpha.point(lambda value: 255 if value > 32 else 0)
        bounds = solid.getbbox()
        if bounds is None or bounds[2] - bounds[0] < source.width / 20:
            raise ValueError("A pose is empty or too narrow")
        if bounds[0] == 0 or bounds[2] == region.width or bounds[1] == 0 or bounds[3] == region.height:
            raise ValueError(f"Visible pixels touch a source fence: {bounds}")
        foot = solid.crop((0, bounds[3] - 24, region.width, bounds[3])).getbbox()
        if foot is None:
            raise ValueError("A pose has no visible base")
        pieces.append((region.crop(bounds), (foot[0] + foot[2]) / 2 - bounds[0]))
    return pieces


def register(pieces):
    scale = min(193 / median(image.height for image, _ in pieces), 198 / max(image.height for image, _ in pieces),
                172 / max(image.width for image, _ in pieces))
    cells = []
    for image, foot_x in pieces:
        fitted = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
        x = round(95 - foot_x * scale)
        y = 201 - fitted.height
        if x < 4 or x + fitted.width > CELL_WIDTH - 4 or y < 3:
            raise ValueError("Registered pose would clip")
        tile = Image.new("RGBA", (CELL_WIDTH, CELL_HEIGHT))
        tile.alpha_composite(fitted, (x, y))
        cells.append(tile)
    return cells


def build(inputs,destination):
    tiles = []
    repair_path = inputs / "repair.png"
    with Image.open(repair_path) as sheet:
        repairs = dict(zip(("snack", "play"), extract(sheet, poses=2)))
    for source_id in STRIPS:
        path = inputs / (source_id + ".png")
        with Image.open(path) as original:
            pieces = extract(original, skip_last=source_id in repairs)
        if source_id in repairs:
            replacement, anchor = repairs[source_id]
            resize = median(image.height for image, _ in pieces) / replacement.height
            replacement = replacement.resize((round(replacement.width * resize), round(replacement.height * resize)),
                                             Image.Resampling.LANCZOS)
            pieces.append((replacement, anchor * resize))
        tiles.extend(register(pieces))
    atlas = Image.new('RGBA', (768,1664))
    for index,tile in enumerate(tiles):
        atlas.alpha_composite(tile,(index%4*192,index//4*208))
    mask = atlas.getchannel('A').point(lambda a:255 if a else 0)
    atlas = Image.composite(atlas,Image.new('RGBA',atlas.size),mask)
    atlas.save(destination,'WEBP',lossless=True,method=6,exact=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination',type=Path)
    args=parser.parse_args()
    build(Path(__file__).resolve().parents[1]/'art/sources/poses',args.destination)
