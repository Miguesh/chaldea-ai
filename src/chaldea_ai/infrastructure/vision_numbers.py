"""Read the outlined digits in the English Servant grid.

Geometry constrains recognition to the game's right-aligned text and separators.
The shape masks are synthetic and require no game font or private training set.
"""

from collections.abc import Iterator
from functools import cache
from itertools import product

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import NDArray
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from chaldea_ai.domain.vision import Token
from chaldea_ai.infrastructure.vision_layout import parse_tokens

type Matrix = NDArray[np.float32]
type Pattern = tuple[tuple[str, int], ...]

_DIGITS = "0123456789"
_POSITIVE = _DIGITS[1:]
_SIZES = (18, 20, 22)
_DASH_SLOTS = {
    "skills": ("skill", 3),
    "appends": ("append", 5),
}


@cache
def _font(face: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(face, size)
    except OSError:
        return ImageFont.load_default(size=size)


def _glyph(character: str, face: str, size: int) -> Image.Image:
    if character in "-/,":
        image = Image.new("L", (13, 17))
        draw = ImageDraw.Draw(image)
        if character == "-":
            draw.rounded_rectangle((2, 7, 10, 9), radius=1, fill=255)
        elif character == "/":
            draw.line((3, 14, 9, 2), width=3, fill=255)
        else:
            draw.ellipse((5, 5, 9, 9), fill=255)
            draw.line((8, 8, 5, 12), width=2, fill=255)
        return image
    font = _font(face, size)
    left, top, right, bottom = font.getbbox(character)
    image = Image.new("L", (int(right - left) + 4, int(bottom - top) + 4))
    ImageDraw.Draw(image).text((2 - left, 2 - top), character, font=font, fill=255)
    return image


@cache
def _kernels(character: str, small: bool) -> tuple[Matrix, ...]:
    size_offset = 0 if small else 3
    faces = ("arialbd.ttf", "verdanab.ttf")
    settings = (
        ((faces[0], 20),)
        if character in "-/,"
        else tuple((face, size + size_offset) for face, size in product(faces, _SIZES))
    )
    result = []
    for face, size in settings:
        mask = _glyph(character, face, size)
        ink = np.asarray(mask, dtype=np.float32)
        outline = np.asarray(mask.filter(ImageFilter.MaxFilter(5)), dtype=np.float32) - ink
        result.append(ink / ink.sum() - outline / outline.sum())
    return tuple(result)


def _shapes(image: Image.Image, char: str, small: bool) -> Matrix:
    luminance = np.asarray(image.convert("L"), dtype=np.float32)
    strengths = []
    for mask in _kernels(char, small):
        height, width = mask.shape
        pad = ((height // 2, height - 1 - height // 2), (width // 2, width - 1 - width // 2))
        windows = sliding_window_view(np.pad(luminance, pad, mode="edge"), mask.shape)
        strengths.append(np.einsum("yxij,ij->yx", windows, mask, optimize=False))
    return np.asarray(np.maximum.reduce(strengths), dtype=np.float32)


def _patterns(field: str) -> Iterator[Pattern]:
    if field in _DASH_SLOTS:
        _, count = _DASH_SLOTS[field]
        for advance in (16, 17, 18) if count == 5 else (13, 14, 15):
            separator = 15 if count == 5 else 13
            for slots in product((False, True), repeat=count):
                entries = tuple(
                    ("@" if double else _POSITIVE + "-", advance + 13 * double) for double in slots
                )
                yield tuple(
                    segment
                    for index, entry in enumerate(entries)
                    for segment in ((("/", separator), entry) if index else (entry,))
                )
    elif field == "np":
        for advance in (15, 16, 17, 18):
            yield (("5", advance), ("/", 15), ("12345", advance))
    elif field == "levels":
        for advance in (15, 16, 17):
            for level_digits, cap_digits in product((1, 2, 3), repeat=2):
                if level_digits <= cap_digits:
                    yield (
                        ((_DIGITS, advance),) * (cap_digits - 1)
                        + ((_POSITIVE, advance), ("/", 13))
                        + ((_DIGITS, advance),) * (level_digits - 1)
                        + ((_POSITIVE, advance),)
                    )
    else:
        labels = (("P", 17), ("H", 18)) if field == "hp" else (("K", 17), ("T", 17))
        for advance in (15, 16, 17):
            digits = ((_DIGITS, advance),)
            for thousands_digits in (1, 2):
                leading = "12" if thousands_digits == 2 else _POSITIVE
                yield (
                    digits * 3
                    + ((",", 8),)
                    + digits * (thousands_digits - 1)
                    + ((leading, advance),)
                    + labels
                )
            yield digits * 2 + ((_POSITIVE, advance),) + labels


def read_outlined(field: str, crop: Image.Image) -> tuple[Token, ...]:
    """Return candidate tokens with optical strength, retaining uncertain raw text."""
    small = field in _DASH_SLOTS
    patterns = tuple(_patterns(field))
    chars = {char for pattern in patterns for alphabet, _ in pattern for char in alphabet}
    if "@" in chars:
        chars.remove("@")
        chars.update("10")
    maps = {char: _shapes(crop, char, small) for char in chars}
    width, height = crop.size
    xs = np.arange(width - 15, width - 4)[None, :]
    ys = np.arange(9, min(height - 6, 31))[:, None]
    if not xs.size or not ys.size:
        return ()
    positions: dict[tuple[str, int], Matrix] = {}

    def scores(char: str, offset: int) -> Matrix:
        key = (char, offset)
        cached = positions.get(key)
        if cached is not None:
            return cached
        if char == "@":
            found = (scores("0", offset - 7) + scores("1", offset + 7)) * np.float32(0.5)
        else:
            anchors = xs - offset
            bounded = np.clip(anchors, 2, width - 3)
            rows = ys + (5 if char == "," else 0)
            maximum = np.maximum.reduce([maps[char][rows, bounded + i] for i in range(-2, 3)])
            found = np.asarray(np.where(anchors >= 2, maximum, -100), dtype=np.float32)
        positions[key] = found
        return found

    best: tuple[float, str, tuple[int, ...]] = (-float("inf"), "", ())
    for pattern in patterns:
        offset = prior = 0
        columns = []
        for alphabet, advance in pattern:
            if prior:
                offset += (prior + advance) // 2
            elif alphabet == "@":
                offset += 6
            prior = advance
            columns.append(tuple(scores(char, offset) for char in alphabet))
        ranked = [np.maximum.reduce(column) for column in columns]
        surface = sum((column - 40 for column in ranked), np.zeros_like(ranked[0]))
        index = np.unravel_index(np.argmax(surface), surface.shape)
        score = float(surface[index])
        if score <= best[0]:
            continue
        glyphs = []
        strength = []
        for (alphabet, _), column in zip(pattern, columns, strict=True):
            ordered = sorted(
                (
                    (float(samples[index]), char)
                    for samples, char in zip(column, alphabet, strict=True)
                ),
                reverse=True,
            )
            maximum, char = ordered[0]
            next_score = ordered[1][0] if len(ordered) > 1 else maximum - 18
            glyphs.append("10" if char == "@" else char)
            strength.append(int(min(maximum / 1.2, 39 + (maximum - next_score) * 2)))
        best = (score, "".join(reversed(glyphs)), tuple(reversed(strength)))

    _, text, strengths = best
    if not strengths:
        return ()
    if field in {"hp", "atk"}:
        if "," not in text and sum(strengths[:2]) < 74:
            return (Token(field, text[2:]),)
        text, strengths = text[2:], strengths[2:]
    if small:
        values = parse_tokens(field, text)
        separators = strengths[1::2]
        if min(separators, default=0) < 32:
            return (Token(field, text),)
        return tuple(
            Token(token.field, token.raw, token.value, quality)
            for token, quality in zip(values, strengths[::2], strict=True)
            if quality >= 43
        )
    quality = min(strengths)
    if field in {"hp", "atk"} and "," not in text:
        quality = min(quality, 47)
    if quality < 34:
        return (Token(field, text),)
    return tuple(
        Token(token.field, token.raw, token.value, quality) for token in parse_tokens(field, text)
    )
