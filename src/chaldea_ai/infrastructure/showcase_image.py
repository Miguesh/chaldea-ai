"""Bounded conversion for artwork with an operator-reviewed layout."""

import io
from dataclasses import dataclass
from typing import Annotated, Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

_PIXEL_LIMIT = 24_000_000
_FORMATS = frozenset({"PNG", "JPEG", "WEBP", "AVIF"})
_Coordinate = Annotated[int, Field(strict=True, ge=0)]
Box = tuple[_Coordinate, _Coordinate, _Coordinate, _Coordinate]


class Expression(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")
    box: Box


class FigureLayout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    figure: Box
    expressions: list[Expression] = Field(default_factory=list, max_length=32)


@dataclass(frozen=True, slots=True)
class ProcessedImage:
    main: bytes
    thumbnail: bytes
    expressions: dict[str, bytes]
    source_size: tuple[int, int]
    output_size: tuple[int, int]
    source_format: str
    transparent: bool
    bounds: tuple[int, int, int, int]
    history: tuple[str, ...]
    confidence: Literal["reviewed-layout", "single-subject", "original-raster"]


def _webp(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", lossless=image.mode == "RGBA", quality=88, method=4)
    return buffer.getvalue()


def _crop(image: Image.Image, box: Box) -> Image.Image:
    left, top, right, bottom = box
    if not (left < right <= image.width and top < bottom <= image.height):
        raise ValueError("An artwork region is empty or outside its source dimensions.")
    return image.crop(box)


def _scaled(image: Image.Image, limit: int) -> Image.Image:
    reduced = image.copy()
    reduced.thumbnail((limit, limit), Image.Resampling.LANCZOS)
    return reduced


def _single_subject(mask: Image.Image) -> None:
    """Reject ambiguous sheets or disconnected elements before automatic staging."""
    coarse = mask.copy()
    coarse.thumbnail((96, 96), Image.Resampling.BOX)
    width, height = coarse.size
    foreground = {
        (index % width, index // width)
        for index, alpha in enumerate(coarse.tobytes())
        if alpha > 24
    }
    components: list[int] = []
    while foreground:
        stack = [foreground.pop()]
        size = 0
        while stack:
            x, y = stack.pop()
            size += 1
            for nx in range(x - 1, x + 2):
                for ny in range(y - 1, y + 2):
                    if 0 <= nx < width and 0 <= ny < height and (nx, ny) in foreground:
                        foreground.remove((nx, ny))
                        stack.append((nx, ny))
        components.append(size)
    pixels = sum(components)
    if not pixels or max(components) < max(16, pixels * 0.92):
        raise ValueError("The figure has disconnected or ambiguous elements; review its layout.")


def process(
    data: bytes, *, figure: bool, layout: FigureLayout | None = None, auto_layout: bool = False
) -> ProcessedImage:
    with Image.open(io.BytesIO(data), formats=tuple(_FORMATS)) as source:
        source_size = source.size
        source_format = source.format
        if source_format not in _FORMATS or source.width * source.height > _PIXEL_LIMIT:
            raise ValueError("The artwork format or pixel count is outside the supported limit.")
        if getattr(source, "n_frames", 1) != 1:
            raise ValueError("Select a single static artwork frame.")
        image = ImageOps.exif_transpose(source).convert("RGBA")
    if layout and not figure:
        raise ValueError("An explicit sheet layout is only used for a standing figure.")
    if auto_layout and (not figure or layout is not None):
        raise ValueError("Automatic subject validation requires a standalone figure.")
    history = ["decode raster", "normalize orientation"]
    expressions = {}
    offset_x = offset_y = 0
    if layout:
        base = _crop(image, layout.figure)
        offset_x, offset_y = layout.figure[:2]
        history.append("extract operator-reviewed figure rectangle")
        occupied = [layout.figure]
        for expression in layout.expressions:
            left, top, right, bottom = expression.box
            if expression.id in expressions or any(
                left < prior_right
                and right > prior_left
                and top < prior_bottom
                and bottom > prior_top
                for prior_left, prior_top, prior_right, prior_bottom in occupied
            ):
                raise ValueError("Expression rectangles overlap or their identifiers repeat.")
            tile = _crop(image, expression.box)
            if tile.getchannel("A").getbbox() is None:
                raise ValueError("An expression rectangle has no visible pixels.")
            expressions[expression.id] = _webp(_scaled(tile, 640))
            occupied.append(expression.box)
        image = base
        if expressions:
            history.append("derive individual expression tiles")
    mask = image.getchannel("A")
    bounds = mask.getbbox()
    if bounds is None:
        raise ValueError("Artwork contains no visible pixels.")
    transparent = mask.histogram()[255] < mask.width * mask.height
    if figure:
        if not transparent:
            raise ValueError("A standing figure must have a transparent background.")
        if auto_layout:
            _single_subject(mask)
            history.append("validate dominant connected alpha subject")
        image = image.crop(bounds)
        if image.getchannel("A").histogram()[255] == image.width * image.height:
            raise ValueError("The extracted figure is opaque within its bounds.")
        history.append("trim alpha bounds")
    else:
        if not transparent:
            image = image.convert("RGB")
        bounds = (0, 0, image.width, image.height)
    main = _scaled(image, 1800)
    return ProcessedImage(
        _webp(main),
        _webp(_scaled(image, 360)),
        expressions,
        source_size,
        main.size,
        source_format,
        transparent,
        (offset_x + bounds[0], offset_y + bounds[1], offset_x + bounds[2], offset_y + bounds[3]),
        (*history, "encode and size WebP derivatives without stretching"),
        "reviewed-layout" if layout else "single-subject" if auto_layout else "original-raster",
    )
