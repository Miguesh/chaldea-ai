"""Compose annotated desktop and mobile sheets from the Playwright audit captures."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def create_sheets(folder: Path) -> None:
    result = json.loads((folder / "browser-audit.json").read_bytes())
    try:
        font = ImageFont.truetype("segoeui.ttf", size=15)
    except OSError:
        font = ImageFont.load_default(size=15)
    for layout, columns, thumb in (("desktop", 4, (305, 203)), ("mobile", 6, (142, 307))):
        captures = sorted(
            (row for row in result["captures"] if row["layout"] == layout),
            key=lambda row: (row["region"], row["class"], row["id"]),
        )
        if not captures:
            continue
        cell_width, cell_height = thumb[0] + 18, thumb[1] + 51
        for offset in range(0, len(captures), columns * 4):
            batch = captures[offset : offset + columns * 4]
            rows = (len(batch) + columns - 1) // columns
            sheet = Image.new("RGB", (cell_width * columns, cell_height * rows), "#101725")
            draw = ImageDraw.Draw(sheet)
            for index, row in enumerate(batch):
                left = index % columns * cell_width + 9
                top = index // columns * cell_height + 9
                with Image.open(folder / row["path"]) as source:
                    resized = ImageOps.contain(
                        source.convert("RGB"), thumb, Image.Resampling.LANCZOS
                    )
                sheet.paste(resized, (left, top))
                caption = row["name"]
                while caption and draw.textlength(caption, font=font) > thumb[0]:
                    caption = caption[:-1]
                draw.text((left, top + thumb[1] + 6), caption, fill="#ecf4ff", font=font)
                text = f"{row['region']} · {row['class']}"
                draw.text((left, top + thumb[1] + 24), text, fill="#9fd0f5", font=font)
            sheet.save(folder / f"contact-{layout}-{offset // (columns * 4) + 1}.webp", quality=89)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    create_sheets(parser.parse_args().captures)
