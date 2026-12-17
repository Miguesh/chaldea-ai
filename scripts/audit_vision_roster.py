"""Fresh, read-only Servant identity and simultaneous-copy audit of local recordings."""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from uuid import UUID

import numpy as np
from PIL import Image

from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.catalog import CatalogKind
from chaldea_ai.domain.vision import Screen
from chaldea_ai.infrastructure.vision_analysis import _align_rows, _quality
from chaldea_ai.infrastructure.vision_catalog import PortraitIndex
from chaldea_ai.infrastructure.vision_layout import (
    OCR,
    canonical,
    classify,
    grid_cells,
    header_fingerprint,
    tesseract_path,
)
from chaldea_ai.infrastructure.vision_video import Recording, RecordingFolder, decode, inspect

_SCREENS = {Screen.LEVEL, Screen.HP, Screen.ATK, Screen.SKILLS, Screen.APPEND}
_SAMPLE_MS = 200


@dataclass(frozen=True, slots=True)
class Hit:
    screen: Screen
    frame_ms: int
    score: float
    margin: float
    count: int
    file: str
    clear: bool


def audit_recording(
    recording: Recording,
    path: Path,
    output: Path,
    index: PortraitIndex,
    names: dict[str, str],
    owned: Counter[str],
) -> dict[str, object]:
    cancel = Event()
    media = inspect(path, cancel)
    screens: Counter[Screen] = Counter()
    hits: dict[str, dict[bool, Hit]] = defaultdict(dict)
    maximum: Counter[str] = Counter()
    visual_candidates = approved_frames = 0
    ocr = OCR(tesseract_path())
    with TemporaryDirectory(dir=output, prefix="frames-") as temp:
        frames = decode(path, Path(temp), cancel, lambda _: None, frame_ms=_SAMPLE_MS)
        screen = Screen.UNKNOWN
        previous_header = previous_view = None
        for frame_index, file in enumerate(frames):
            ms = int(file.stem) * _SAMPLE_MS
            with Image.open(file) as image:
                frame = canonical(image)
            header = header_fingerprint(frame)
            drift = (
                float(np.abs(header - previous_header).mean())
                if previous_header is not None
                else 255.0
            )
            if drift > 2.6 or frame_index % 10 == 0:
                screen = classify(frame, ocr)
                previous_header = header
            screens[screen] += 1
            if screen not in _SCREENS or recording.hint == "calibration":
                previous_view = None
                continue
            view = np.asarray(frame.crop((55, 192, 900, 598)).resize((105, 50)), dtype=np.int16)
            if (
                previous_view is not None
                and frame_index % 4
                and float(np.abs(view - previous_view).mean()) < 0.8
                and drift < 2.6
            ):
                continue
            previous_view = view
            cells = _align_rows(frame, grid_cells(frame, screen), index, names)
            if not cells:
                continue
            cards = index.rank([frame.crop(cell.portrait) for cell in cells], names)
            if sum(_quality(ranks) for ranks in cards) < min(4, len(cards)):
                continue
            approved_frames += 1
            visual_candidates += len(cards)
            accepted: dict[str, list[int]] = defaultdict(list)
            for i, ranks in enumerate(cards):
                if _quality(ranks):
                    accepted[ranks[0].catalog_id].append(i)
            for name, positions in accepted.items():
                maximum[name] = max(maximum[name], len(positions))
            for i, ranks in enumerate(cards):
                if len(ranks) < 2:
                    continue
                best, second = ranks[:2]
                name = best.catalog_id
                margin = best.score - second.score
                clear = _quality(ranks)
                positions = accepted.get(name, [i]) if clear else [i]
                count = len(positions)
                if (owned[name] >= count) or best.score < 0.86 or margin < 0.025:
                    continue
                prior = hits[name].get(clear)
                if prior is not None and (prior.count, prior.score + prior.margin) >= (
                    count,
                    best.score + margin,
                ):
                    continue
                key = f"{recording.id[:12]}-{name}-{int(clear)}.png"
                samples = Image.new("RGB", (120 * count, 132))
                for column, position in enumerate(positions):
                    card = frame.crop(cells[position].card).resize((120, 132))
                    samples.paste(card, (column * 120, 0))
                samples.save(output / key)
                hits[name][clear] = Hit(screen, ms, best.score, round(margin, 4), count, key, clear)
    return {
        "name": recording.name,
        "hint": recording.hint,
        "digest": media.digest,
        "frames": len(frames),
        "screens": screens,
        "portrait_frames": approved_frames,
        "portrait_cells": visual_candidates,
        "max_copies": maximum,
        "candidates": {
            ident: [asdict(hit) for hit in group.values()] for ident, group in hits.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True, type=UUID)
    parser.add_argument("--output", required=True, type=Path, help="A private audit directory.")
    args = parser.parse_args()
    runtime = create_runtime()
    profile = runtime.accounts.get(args.account).profile
    owned = Counter(item.reference.catalog_id for item in runtime.accounts.get(profile.id).servants)
    catalog = runtime.vision.catalog.build(profile.region)
    names = {
        ident: entry.entry.name
        for (kind, ident), entry in catalog.entries.items()
        if kind == CatalogKind.SERVANT
    }
    folder: RecordingFolder = runtime.vision.recordings
    args.output.mkdir(parents=True, exist_ok=True)

    def audit(item: tuple[Recording, Path]) -> dict[str, object]:
        recording, path = item
        folder.verify(path)
        before = path.stat()
        result = audit_recording(
            recording, path, args.output, catalog.portraits[CatalogKind.SERVANT], names, owned
        )
        folder.verify(path)
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise RuntimeError("A recording changed during the audit.")
        print(
            f"{recording.hint}: {result['frames']} frames, "
            f"{result['portrait_frames']} portrait views",
            flush=True,
        )
        return result

    with ThreadPoolExecutor(max_workers=2) as workers:
        reports = list(workers.map(audit, folder.scan().values()))
    payload = {
        "sample_interval_ms": _SAMPLE_MS,
        "catalog_revision": catalog.snapshot.upstream_version,
        "owned_at_start": dict(owned),
        "catalog_names": names,
        "recordings": reports,
    }
    (args.output / "audit.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
