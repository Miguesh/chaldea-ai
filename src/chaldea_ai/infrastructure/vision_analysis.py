"""Sampling, portrait ranking, OCR, and bounded private evidence selection."""

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event

import numpy as np
from PIL import Image

from chaldea_ai.domain.catalog import CatalogKind
from chaldea_ai.domain.vision import Candidate, Screen, Sighting, Token
from chaldea_ai.infrastructure.vision_catalog import PortraitIndex, VisionCatalog
from chaldea_ai.infrastructure.vision_layout import (
    OCR,
    Box,
    Cell,
    canonical,
    classify,
    field_crops,
    grid_cells,
    header_fingerprint,
    limit_break_count,
    limit_break_markers,
    parse_tokens,
    tesseract_path,
)
from chaldea_ai.infrastructure.vision_numbers import read_outlined
from chaldea_ai.infrastructure.vision_video import FRAME_MS, Cancelled, Media, decode

ANALYSIS_VERSION = "v5"
MAX_UNCERTAIN = 40
_SERVANT_SCREENS = {Screen.LEVEL, Screen.HP, Screen.ATK, Screen.SKILLS, Screen.APPEND}


@dataclass(frozen=True, slots=True)
class ScreenSample:
    screen: Screen
    frame_ms: int
    crop: str
    raw: str = ""


@dataclass(frozen=True, slots=True)
class Analysis:
    media: Media
    sampled: int
    screens: dict[Screen, int]
    sightings: tuple[Sighting, ...]
    reviews: tuple[ScreenSample, ...]
    cells: int
    matched: int


def _quality(candidates: tuple[Candidate, ...]) -> bool:
    return (
        len(candidates) >= 2
        and candidates[0].score >= 0.925
        and candidates[0].score - candidates[1].score >= 0.035
    )


def _key(digest: str, frame_ms: int, row: int, column: int) -> str:
    return sha256(f"{ANALYSIS_VERSION}/{digest}/{frame_ms}/{row}/{column}".encode()).hexdigest()[
        :32
    ]


def _vertical(box: Box, displacement: int) -> Box:
    left, top, right, bottom = box
    return left, top + displacement, right, bottom + displacement


def _align_rows(
    frame: Image.Image,
    cells: list[Cell],
    index: PortraitIndex,
    names: dict[str, str],
) -> list[Cell]:
    # A few portraits resolve the remaining offset after finding the row pitch in the image.
    probes = cells[1::5][:5]
    shifts = (-8, -4, 0, 4, 8, 12)
    ranks = index.rank(
        [frame.crop(_vertical(cell.portrait, dy)) for dy in shifts for cell in probes], names
    )
    if not ranks or not ranks[0]:
        return cells

    def score(pair: tuple[int, int]) -> float:
        start = pair[0] * len(probes)
        return float(median(ranking[0].score for ranking in ranks[start : start + len(probes)]))

    offset = max(enumerate(shifts), key=score)[1]
    return [
        replace(cell, card=_vertical(cell.card, offset), portrait=_vertical(cell.portrait, offset))
        for cell in cells
        if cell.card[1] + offset >= 192 and cell.card[3] + offset <= 605
    ]


class _EvidenceSelection:
    def __init__(self, folder: Path, media: Media) -> None:
        self.folder = folder
        self.media = media
        self.rows: list[Sighting] = []
        self.seen: dict[str, set[tuple[Token, ...]]] = defaultdict(set)
        self.numeric_seen: Counter[tuple[str, tuple[Token, ...]]] = Counter()
        self.multiplicity: Counter[str] = Counter()
        self.uncertain = 0

    def capture(
        self,
        frame: Image.Image,
        screen: Screen,
        ms: int,
        cells: list[Cell],
        rankings: list[tuple[Candidate, ...]],
        tokens: dict[int, list[Token]],
    ) -> None:
        counts = Counter(candidate[0].catalog_id for candidate in rankings if _quality(candidate))
        for index, (cell, candidates) in enumerate(zip(cells, rankings, strict=True)):
            if not candidates:
                continue
            ident = candidates[0].catalog_id
            clean = _quality(candidates)
            copied = tuple(tokens.get(index, ()))
            if clean and counts[ident] <= self.multiplicity[ident]:
                signature = tuple(
                    Token(t.field, "", t.value)
                    for t in copied
                    if t.value is not None or t.raw == "-"
                )
                if screen in _SERVANT_SCREENS and signature:
                    signature_key = (ident, signature)
                    if self.numeric_seen[signature_key] >= 4 or len(self.seen[ident]) >= 24:
                        continue
                    self.numeric_seen[signature_key] += 1
                elif signature in self.seen[ident] or len(self.seen[ident]) >= 20:
                    continue
                self.seen[ident].add(signature)
            if not clean:
                if self.uncertain >= MAX_UNCERTAIN or candidates[0].score < 0.82:
                    continue
                tag = f"?{ident}"
                if self.seen[tag]:
                    continue
                self.seen[tag].add(())
                self.uncertain += 1
            x, y, right, bottom = cell.card
            key = _key(self.media.digest, ms, cell.row, cell.column)
            frame.crop(cell.card).save(self.folder / (key + ".png"), optimize=True)
            sources = (x / 960, (y - 64) / 540, (right - x) / 960, (bottom - y) / 540)
            self.rows.append(
                Sighting(
                    self.media.digest,
                    ms,
                    cell.row,
                    cell.column,
                    screen,
                    key,
                    sources,
                    candidates,
                    clean,
                    copied,
                )
            )
        for ident, count in counts.items():
            self.multiplicity[ident] = max(self.multiplicity[ident], count)


def analyze(
    path: Path,
    media: Media,
    catalog: VisionCatalog,
    work: Path,
    cancelled: Event,
    progress: Callable[[str, int, int], None],
    *,
    reference_only: bool = False,
) -> Analysis:
    ocr = OCR(tesseract_path())
    work.mkdir(parents=True, exist_ok=True)
    names = {
        kind: {
            ident: entry.entry.name
            for (scope, ident), entry in catalog.entries.items()
            if scope == kind
        }
        for kind in catalog.portraits
    }
    evidence = _EvidenceSelection(work, media)
    numeric_checks: Counter[tuple[Screen, str]] = Counter()
    last_check: dict[tuple[Screen, str], int] = {}
    screens: Counter[Screen] = Counter()
    reviews: list[ScreenSample] = []
    cells_total = matched = 0
    with TemporaryDirectory(dir=work, prefix="decode-") as temp:
        sample_target = max(1, round(media.duration_ms / FRAME_MS))
        paths = decode(
            path, Path(temp), cancelled, lambda n: progress("decoding", n, sample_target)
        )
        previous_header = previous_view = None
        screen = Screen.UNKNOWN
        for index, file in enumerate(paths):
            if cancelled.is_set():
                raise Cancelled
            progress("recognizing", index + 1, len(paths))
            ms = int(file.stem) * FRAME_MS
            with Image.open(file) as decoded:
                detailed = canonical(decoded, 2)
            frame = detailed.resize((960, 668), Image.Resampling.BILINEAR)
            header = header_fingerprint(frame)
            drift = (
                float(np.abs(header - previous_header).mean())
                if previous_header is not None
                else 255
            )
            if drift > 2.6 or index % 15 == 0:
                screen = classify(frame, ocr)
                previous_header = header
            screens[screen] += 1

            if (
                screen in (Screen.SCORE, Screen.OUTFIT)
                and sum(item.screen == screen for item in reviews) < 16
            ):
                if screen == Screen.SCORE:
                    area = frame.crop((135, 110, 819, 578))
                    raw = ocr.label(frame.crop((810, 72, 953, 118)), light_panel=True)
                else:
                    area = frame.crop((424, 147, 911, 533))
                    raw = ocr.label(frame.crop((575, 176, 910, 202)))
                if raw and all(other.raw != raw for other in reviews):
                    key = _key(media.digest, ms, -1, -1)
                    area.save(work / (key + ".png"), optimize=True)
                    reviews.append(ScreenSample(screen, ms, key, raw))

            if reference_only:
                continue
            view = np.asarray(frame.crop((55, 192, 900, 598)).resize((105, 50)), dtype=np.int16)
            if (
                previous_view is not None
                and float(np.abs(view - previous_view).mean()) < 2.4
                and drift < 2.6
            ):
                continue
            previous_view = view
            cells = grid_cells(frame, screen)
            if not cells:
                continue
            kind = CatalogKind.CRAFT_ESSENCE if screen == Screen.ESSENCE else CatalogKind.SERVANT
            cells = _align_rows(frame, cells, catalog.portraits[kind], names[kind])
            if not cells:
                continue
            rankings = catalog.portraits[kind].rank(
                [frame.crop(cell.portrait) for cell in cells], names[kind]
            )
            reliable = [i for i, ranks in enumerate(rankings) if _quality(ranks)]
            if len(reliable) < min(4, len(cells)):
                continue
            cells_total += len(cells)
            matched += len(reliable)
            fields: dict[int, list[Token]] = defaultdict(list)
            if screen in _SERVANT_SCREENS:
                for i in reliable:
                    numeric_key = (screen, rankings[i][0].catalog_id)
                    if (
                        numeric_checks[numeric_key] >= 5
                        or ms - last_check.get(numeric_key, -800) < 800
                    ):
                        continue
                    numeric_checks[numeric_key] += 1
                    last_check[numeric_key] = ms
                    for label, crop in field_crops(detailed, screen, cells[i]):
                        fields[i].extend(read_outlined(label, crop))
            elif screen == Screen.ESSENCE:
                crops = [
                    (i, crop) for i in reliable for _, crop in field_crops(frame, screen, cells[i])
                ]
                for (i, _), raw_text in zip(
                    crops, ocr.batch([img for _, img in crops]), strict=True
                ):
                    fields[i].extend(parse_tokens("levels", raw_text))
                for i in reliable:
                    markers = limit_break_markers(frame, cells[i])
                    fields[i].append(markers)
                    if count := limit_break_count(markers):
                        fields[i].append(count)
            evidence.capture(frame, screen, ms, cells, rankings, fields)
    return Analysis(
        media, len(paths), dict(screens), tuple(evidence.rows), tuple(reviews), cells_total, matched
    )
