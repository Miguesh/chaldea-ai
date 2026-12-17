"""Local Atlas visual and OCR evidence for the Master Equipment screen."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
from PIL import Image

from chaldea_ai.application.contracts import ApplicationError, NotFound
from chaldea_ai.domain.vision import Candidate
from chaldea_ai.infrastructure.atlas_exports import AtlasExports, export_rows
from chaldea_ai.infrastructure.atlas_local_art import AtlasLocalArt
from chaldea_ai.infrastructure.vision_catalog import PortraitIndex, Vector, descriptor
from chaldea_ai.infrastructure.vision_layout import OCR, tesseract_path


@dataclass(frozen=True, slots=True)
class OutfitDefinition:
    id: int
    name: str
    max_level: int


@dataclass(frozen=True, slots=True)
class OutfitHint:
    crop: str
    raw: str
    candidates: tuple[Candidate, ...]
    level: int | None
    raw_level: str


def _normalized(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold().removeprefix("mystic code:"))


class OutfitIndex:
    def __init__(self, exports: AtlasExports) -> None:
        self.exports = exports
        self.art = AtlasLocalArt(exports.root)
        self._cached: tuple[str, tuple[OutfitDefinition, ...], PortraitIndex] | None = None

    def load(self, revision: str) -> tuple[tuple[OutfitDefinition, ...], PortraitIndex]:
        pinned = self.exports.installed(revision)
        media = self.art.inventory(revision) if pinned else None
        if pinned is None or media is None:
            raise ApplicationError("The pinned Mystic Code library is unavailable.")
        key = f"{media}:{media.stat().st_mtime_ns}"
        if self._cached and self._cached[0] == key:
            return self._cached[1], self._cached[2]
        definitions = []
        ids: list[str] = []
        descriptors: list[Vector] = []
        export = pinned[0] / "exports" / "nice_mystic_code.json"
        for row in export_rows(export):
            ident, name, max_level = row.get("id"), row.get("name"), row.get("maxLv")
            if type(ident) is not int or not isinstance(name, str) or type(max_level) is not int:
                continue
            definitions.append(OutfitDefinition(ident, name, max_level))
            assets = row.get("extraAssets")
            urls = assets.get("item") if isinstance(assets, dict) else None
            if not isinstance(urls, dict):
                continue
            for url in urls.values():
                if not isinstance(url, str):
                    continue
                try:
                    with Image.open(self.art.resolve_source(media, revision, url)) as raw:
                        cloth = raw.convert("RGBA")
                        panel = Image.new("RGBA", cloth.size, (41, 88, 117))
                        panel.alpha_composite(cloth)
                        descriptors.append(descriptor(panel))
                        ids.append(str(ident))
                except (NotFound, OSError):
                    continue
        portraits = PortraitIndex(
            tuple(ids), np.stack(descriptors) if descriptors else np.zeros((0, 0), np.float32)
        )
        self._cached = key, tuple(definitions), portraits
        return self._cached[1], portraits

    def hints(self, revision: str, samples: list[tuple[str, str, Path]]) -> tuple[OutfitHint, ...]:
        definitions, index = self.load(revision)
        names = {str(item.id): item.name for item in definitions}
        icons = []
        levels = []
        for _, _, path in samples:
            with Image.open(path) as image:
                icons.append(image.crop((22, 40, 132, 150)))
                levels.append(image.crop((211, 50, 249, 86)))
        rankings = index.rank(icons, names)
        try:
            ocr = OCR(tesseract_path())
            raw_levels = [ocr.number(level) for level in levels]
        except ApplicationError:
            raw_levels = [""] * len(samples)
        hints = []
        for (crop, title, _), candidates, raw_level in zip(
            samples, rankings, raw_levels, strict=True
        ):
            ordered = tuple(
                sorted(
                    candidates,
                    key=lambda item: (
                        0.65 * item.score
                        + 0.35
                        * SequenceMatcher(None, _normalized(title), _normalized(item.name)).ratio()
                    ),
                    reverse=True,
                )
            )
            largest = max((definition.max_level for definition in definitions), default=0)
            level = int(raw_level) if raw_level.isascii() and raw_level.isdecimal() else None
            if level is not None and not 1 <= level <= largest:
                level = None
            hints.append(OutfitHint(crop, title, ordered, level, raw_level))
        return tuple(hints)
