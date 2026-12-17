"""Lay out the private before and after browser captures side by side."""

import argparse
import json
from itertools import batched
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def make_sheets(root: Path) -> None:
    before = json.loads((root / "before/captures.json").read_bytes())
    after = json.loads((root / "after/captures.json").read_bytes())
    output = root / "contact-sheets"
    output.mkdir(exist_ok=True)
    try:
        font = ImageFont.truetype("segoeui.ttf", 16)
        title = ImageFont.truetype("segoeuib.ttf", 22)
    except OSError:
        font, title = ImageFont.load_default(size=16), ImageFont.load_default(size=22)

    for original, release in zip(before, after, strict=True):
        layout = release["layout"]
        if layout != original["layout"]:
            raise ValueError("Before and after layouts differ")
        mobile = release["width"] < 800
        box = (177, 393) if mobile else (295, 200)
        columns = 3 if mobile else 2
        width, height = box[0] * 2 + 30, box[1] + 60
        pairs = zip(original["captures"], release["captures"], strict=True)
        for number, group in enumerate(batched(pairs, 6), 1):
            rows = (len(group) + columns - 1) // columns
            sheet = Image.new("RGB", (width * columns, 49 + rows * height), "#151923")
            draw = ImageDraw.Draw(sheet)
            caption = f"{release['width']} x {release['height']} / {layout} / {number}"
            draw.text((10, 9), caption, fill="#f6ebd6", font=title)
            for index, pair in enumerate(group):
                left, top = index % columns * width + 10, index // columns * height + 54
                if pair[0]["id"] != pair[1]["id"]:
                    raise ValueError("Before and after subjects differ")
                draw.text((left, top), pair[1]["name"], fill="#f8efe1", font=font)
                for column, (phase, entry) in enumerate(
                    zip(("before", "after"), pair, strict=True)
                ):
                    x = left + column * (box[0] + 8)
                    with Image.open(root / phase / entry["filename"]) as screenshot:
                        scaled = ImageOps.contain(screenshot, box, Image.Resampling.LANCZOS)
                    sheet.paste(scaled, (x, top + 22))
                    draw.text((x, top + box[1] + 25), phase, fill="#d1c4ab", font=font)
            sheet.save(output / f"{layout}-{number}.jpg", quality=88, optimize=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    make_sheets(parser.parse_args().captures)
