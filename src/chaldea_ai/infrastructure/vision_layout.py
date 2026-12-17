"""Screen adapters measured against the recorded English landscape interface."""

import io
import os
import re
import shutil
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.domain.vision import Screen, Token

type Box = tuple[int, int, int, int]


def tesseract_path() -> str:
    configured = os.environ.get("CHALDEA_TESSERACT")
    installed = (
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Tesseract-OCR" / "tesseract.exe"
    )
    executable = (
        configured or shutil.which("tesseract") or (str(installed) if installed.is_file() else None)
    )
    if not executable:
        raise ApplicationError(
            "Install Tesseract with English OCR support or configure CHALDEA_TESSERACT."
        )
    return executable


def canonical(image: Image.Image, scale: int = 1) -> Image.Image:
    width, height = image.size
    if width < height or not 1.35 <= width / height <= 1.9:
        raise ApplicationError("No supported English landscape viewport was detected.")
    active_h = min(height, round(width * 9 / 16))
    y = (height - active_h) // 2
    view = image.crop((0, y, width, y + active_h)).resize(
        (960 * scale, 540 * scale), Image.Resampling.BILINEAR
    )
    canvas = Image.new("RGB", (960 * scale, 668 * scale))
    canvas.paste(view, (0, 64 * scale))
    return canvas


def _mask(image: Image.Image, *, numeric: bool = False, outline: bool = False) -> Image.Image:
    pixels = np.asarray(image.convert("RGB"))
    red, green, blue = (pixels[:, :, i] for i in range(3))
    if outline:
        gray = ImageOps.grayscale(image)
        dark = (np.asarray(gray) > 192) & (np.asarray(gray.filter(ImageFilter.MinFilter(7))) < 110)
    elif numeric:
        dark = (red > 163) & (green > 132) & ((blue > 100) | (red > 182))
    else:
        dark = pixels.min(axis=2) > 128
    binary = Image.fromarray(np.where(dark, 0, 255).astype(np.uint8))
    return ImageOps.expand(
        binary.resize((image.width * 3, image.height * 3), Image.Resampling.BILINEAR), 10, fill=255
    )


class OCR:
    def __init__(self, program: str) -> None:
        self.program = program

    def _call(
        self, image: Image.Image, mode: str, *, numeric: bool = False, tsv: bool = False
    ) -> str:
        payload = io.BytesIO()
        image.save(payload, format="PNG")
        args = [self.program, "stdin", "stdout", "-l", "eng", "--psm", mode]
        if numeric:
            args += ["-c", "tessedit_char_whitelist=0123456789/-,"]
        if tsv:
            args.append("tsv")
        try:
            run = subprocess.run(
                args,
                input=payload.getvalue(),
                capture_output=True,
                timeout=12,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ApplicationError("Tesseract could not process a local screen crop.") from exc
        return run.stdout.decode("utf-8", errors="replace")

    def label(self, image: Image.Image, *, light_panel: bool = False) -> str:
        if light_panel:
            image = ImageOps.autocontrast(ImageOps.grayscale(image)).resize(
                (image.width * 3, image.height * 3)
            )
        else:
            image = _mask(image)
        return self._call(image, "7").strip()

    def number(self, image: Image.Image) -> str:
        return self._call(_mask(image, numeric=True), "10", numeric=True).strip()

    def batch(self, images: list[Image.Image], *, outline: bool = False) -> list[str]:
        if not images:
            return []
        images = [_mask(image, numeric=True, outline=outline) for image in images]
        cell_w = max(image.width for image in images) + 12
        cell_h = max(image.height for image in images) + 10
        columns = 4
        sheet = Image.new(
            "L", (cell_w * columns, cell_h * ((len(images) + columns - 1) // columns)), 255
        )
        for index, image in enumerate(images):
            sheet.paste(image, (index % columns * cell_w, index // columns * cell_h))
        words: dict[int, list[tuple[int, str]]] = defaultdict(list)
        for line in self._call(sheet, "11", numeric=True, tsv=True).splitlines()[1:]:
            parts = line.split("\t", maxsplit=11)
            if len(parts) == 12 and parts[0] == "5" and parts[-1].strip():
                x, y, width, height = map(int, parts[6:10])
                col = (x + width // 2) // cell_w
                row = (y + height // 2) // cell_h
                if x // cell_w == col and (x + width - 1) // cell_w == col:
                    words[row * columns + col].append((x, parts[-1].strip()))
        return ["".join(word for _, word in sorted(words[index])) for index in range(len(images))]


def header_fingerprint(frame: Image.Image) -> np.ndarray[tuple[int, ...], np.dtype[np.int16]]:
    return np.asarray(frame.crop((4, 67, 956, 180)).resize((100, 14)), dtype=np.int16)


def _orange(pixels: np.ndarray[tuple[int, ...], np.dtype[np.int16]], box: Box) -> bool:
    x, y, right, bottom = box
    area = pixels[y:bottom, x:right]
    return float(np.mean((area[:, :, 0] > 130) & (area[:, :, 0] - area[:, :, 2] > 78))) > 0.40


def classify(frame: Image.Image, ocr: OCR) -> Screen:
    pixels = np.asarray(frame, dtype=np.int16)
    color = pixels[73:119, 12:122].mean(axis=(0, 1))
    if color.min() < 100:
        score = ocr.label(frame.crop((323, 92, 648, 129))).casefold()
        if "score" in score and "effect" in score:
            return Screen.SCORE
        return Screen.UNKNOWN
    sort = re.sub(r"[^a-z]", "", ocr.label(frame.crop((800, 147, 889, 173))).casefold())
    if _orange(pixels, (11, 139, 135, 183)):
        return {"level": Screen.LEVEL, "hp": Screen.HP, "atk": Screen.ATK}.get(sort, Screen.UNKNOWN)
    if _orange(pixels, (154, 139, 276, 182)) and sort == "level":
        return Screen.ESSENCE
    if sort.startswith("np"):
        return Screen.APPEND
    if sort == "level" and float(pixels[276:505, 796:941].mean()) < 87:
        return Screen.SKILLS
    panel = float(pixels[157:520, 429:905].mean())
    bright = [
        float(np.mean(pixels[390:445, x : x + 65].max(axis=2) > 148)) for x in (484, 628, 780)
    ]
    gutters = [float(pixels[390:445, x : x + 35].mean()) for x in (572, 705)]
    if 40 < panel < 100 and min(bright) > 0.16 and max(gutters) < 58:
        return Screen.OUTFIT
    score = ocr.label(frame.crop((323, 92, 648, 129))).casefold()
    return Screen.SCORE if "score" in score and "effect" in score else Screen.UNKNOWN


@dataclass(frozen=True, slots=True)
class Grid:
    left: int
    step: float
    columns: int
    width: int
    period: float
    gap_to_top: int
    top: int = 193
    bottom: int = 598


_GRIDS = {
    Screen.LEVEL: Grid(62, 105.0, 8, 93, 112.2, 7),
    Screen.HP: Grid(62, 105.0, 8, 93, 112.2, 7),
    Screen.ATK: Grid(62, 105.0, 8, 93, 112.2, 7),
    Screen.SKILLS: Grid(54, 100.0, 7, 89, 107.1, 7),
    Screen.APPEND: Grid(69, 120.35, 7, 106, 129.0, 13, bottom=604),
    Screen.ESSENCE: Grid(61, 120.35, 7, 106, 128.8, 6),
}


@dataclass(frozen=True, slots=True)
class Cell:
    row: int
    column: int
    card: Box
    portrait: Box


def grid_cells(frame: Image.Image, screen: Screen) -> list[Cell]:
    grid = _GRIDS.get(screen)
    if grid is None:
        return []
    image = np.asarray(frame, dtype=np.float32)
    lefts = [round(grid.left + col * grid.step) for col in range(grid.columns)]
    strips = np.stack([image[:, x + 6 : x + grid.width - 8] for x in lefts])
    texture = np.median(np.abs(np.diff(strips, axis=2)).mean(axis=(2, 3)), axis=0)
    period = round(grid.period)
    offsets = np.arange(period)[:, None]
    possible = grid.top + offsets + np.rint(np.arange(4) * grid.period).astype(int)
    valid = possible < grid.bottom - 4
    indices = np.minimum(possible, frame.height - 1)
    phase_scores = (texture[indices] * valid).sum(axis=1) / valid.sum(axis=1)
    phase = int(np.argmin(phase_scores))
    if float(np.median(phase_scores) - phase_scores[phase]) < 1.2:
        return []
    origin = grid.top + phase + grid.gap_to_top - grid.period
    rows = [round(origin + n * grid.period) for n in range(5)]
    cells = []
    for row, y in enumerate(rows):
        if not (grid.top - 2 <= y and y + grid.width + 10 <= grid.bottom + 2):
            continue
        for col, x in enumerate(lefts):
            w = grid.width
            cells.append(
                Cell(row, col, (x, y, x + w, y + w + 10), (x + 4, y + 3, x + w - 4, y + w - 3))
            )
    return cells


def field_crops(frame: Image.Image, screen: Screen, cell: Cell) -> list[tuple[str, Image.Image]]:
    x, y, right, _ = cell.card
    w = right - x
    scale = frame.width // 960

    def crop(left: float, top: float, right: float, bottom: float) -> Image.Image:
        return frame.crop(
            (
                round((x + left * w) * scale),
                round((y + top * w) * scale),
                round((x + right * w) * scale),
                round((y + bottom * w) * scale),
            )
        )

    fields = []
    if screen in (Screen.LEVEL, Screen.SKILLS, Screen.ESSENCE):
        band = (0.075, 0.24) if screen == Screen.ESSENCE else (0.015, 0.21)
        fields.append(
            ("levels", crop(0.37, band[0], 0.945 if screen != Screen.ESSENCE else 0.98, band[1]))
        )
    if screen in (Screen.HP, Screen.ATK):
        fields.append(
            (
                "hp" if screen == Screen.HP else "atk",
                crop(0.21 if screen == Screen.HP else 0.24, 0.015, 0.945, 0.21),
            )
        )
    if screen == Screen.APPEND:
        fields.extend(
            (("np", crop(0.62, 0.015, 0.945, 0.218)), ("appends", crop(0.10, 0.65, 0.965, 0.814)))
        )
    if screen == Screen.SKILLS:
        fields.append(("skills", crop(0.35, 0.65, 0.965, 0.811)))
    return fields


def parse_tokens(field: str, raw: str) -> tuple[Token, ...]:
    text = raw.strip().replace(" ", "")
    if field in {"levels", "np"}:
        names = ("level", "level_cap") if field == "levels" else ("np_level", "np_cap")
        found = re.fullmatch(r"(\d{1,3})/(\d{1,3})", text)
        if found is None:
            return (Token(names[0], raw),)
        value, maximum = map(int, found.groups())
        if field == "np":
            return (Token("np_level", raw, value if 1 <= value <= maximum == 5 else None),)
        valid = 1 <= value <= maximum <= 120
        return (
            Token("level", raw, value if valid else None),
            Token("level_cap", raw, maximum if valid else None),
        )
    if field in {"hp", "atk"}:
        value = (
            int(text.replace(",", "")) if re.fullmatch(r"(?:\d{1,5}|\d{1,2},\d{3})", text) else 0
        )
        return (Token(field, raw, value if 0 < value <= 99999 else None),)
    slots = 3 if field == "skills" else 5
    parts = text.split("/")
    prefix = "skill" if field == "skills" else "append"
    if len(parts) != slots:
        return (Token(field, raw),)
    return tuple(
        Token(f"{prefix}_{index}", part, int(part) if re.fullmatch(r"[1-9]|10", part) else None)
        for index, part in enumerate(parts, 1)
    )


def limit_break_markers(frame: Image.Image, cell: Cell) -> Token:
    """Read the diamond row above rarity stars, with an explicit unreadable state."""
    x, y, right, bottom = cell.card
    width = right - x
    height = bottom - y
    center_y = round(y + 0.675 * height)
    radius = max(2, round(width * 0.027))
    if center_y - radius < 192 or center_y + radius >= 598:
        return Token("limit_break_markers", "unobserved")
    colors = []
    for center in (0.49, 0.62, 0.75, 0.88):
        center_x = round(x + center * width)
        rgb = np.asarray(
            frame.crop(
                (center_x - radius, center_y - radius, center_x + radius + 1, center_y + radius + 1)
            ),
            dtype=np.int16,
        )
        red, green, blue = np.moveaxis(rgb, -1, 0)
        midline = slice(radius - 1, radius + 2)
        active = (red > 135) & (green > 150) & (green - blue > 42)
        inactive = (rgb.max(axis=-1) - rgb.min(axis=-1) < 37) & (green > 48) & (green < 168)
        if active[midline, midline].mean() >= 2 / 3 and active.mean() >= 0.40:
            colors.append("gold")
        elif inactive[midline, midline].mean() >= 2 / 3 and active.mean() <= 0.08:
            colors.append("inactive")
        else:
            colors.append("uncertain")
    return Token("limit_break_markers", "/".join(colors))


def limit_break_count(markers: Token) -> Token | None:
    colors = markers.raw.split("/")
    count = colors.count("gold")
    if colors == ["gold"] * count + ["inactive"] * (4 - count):
        return Token("limit_break", markers.raw, count, quality=45)
    return None
