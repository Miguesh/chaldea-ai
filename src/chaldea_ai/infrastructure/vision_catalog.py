"""Revision-pinned portrait descriptors for the local Atlas exports."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from chaldea_ai.application.account_vision import VisionEntry
from chaldea_ai.application.contracts import ApplicationError, NotFound
from chaldea_ai.domain.catalog import (
    CatalogEntry,
    CatalogKind,
    CatalogReference,
    CatalogSnapshot,
    Region,
)
from chaldea_ai.domain.vision import Candidate
from chaldea_ai.infrastructure.artwork_catalog import normalize_gallery_record
from chaldea_ai.infrastructure.atlas_exports import AtlasExports, export_rows, export_url
from chaldea_ai.infrastructure.atlas_local_art import AtlasLocalArt
from chaldea_ai.infrastructure.essence_catalog import essence_growth

type Vector = NDArray[np.float32]
type EntryKey = tuple[CatalogKind, str]
_DESCRIPTOR_VERSION = 2


def descriptor(image: Image.Image) -> Vector:
    """Use the central portrait, outside the class icon, stats, stars and footer."""
    width, height = image.size
    central = image.crop(
        (round(width * 0.18), round(height * 0.24), round(width * 0.90), round(height * 0.70))
    )
    data = (
        np.asarray(
            central.convert("RGB").resize((16, 12), Image.Resampling.BILINEAR), dtype=np.float32
        )
        / 255
    )
    residual = data - data.mean(axis=(0, 1), keepdims=True)
    vector = np.concatenate((data.flatten() * 0.55, residual.flatten())).astype(
        np.float32, copy=False
    )
    norm = float(np.linalg.norm(vector))
    return vector if not norm else vector / norm


@dataclass(frozen=True, slots=True)
class PortraitIndex:
    ids: tuple[str, ...]
    matrix: Vector

    def rank(self, crops: list[Image.Image], names: dict[str, str]) -> list[tuple[Candidate, ...]]:
        if not crops or not self.ids:
            return [()] * len(crops)
        queries = np.stack([descriptor(crop) for crop in crops])
        similarity = queries @ self.matrix.T
        result = []
        for scores in similarity:
            # An identity with several ascensions must not occupy all candidate positions.
            order = np.argsort(scores)[::-1]
            seen: dict[str, Candidate] = {}
            for index in order:
                ident = self.ids[index]
                if ident not in seen:
                    seen[ident] = Candidate(ident, names[ident], round(float(scores[index]), 4))
                if len(seen) == 4:
                    break
            result.append(tuple(seen.values()))
        return result


@dataclass(frozen=True, slots=True)
class VisionCatalog:
    snapshot: CatalogSnapshot
    entries: dict[EntryKey, VisionEntry]
    portraits: dict[CatalogKind, PortraitIndex]


def _skill_variants(row: dict[str, Any], *, append: bool) -> tuple[tuple[str, ...], ...]:
    skills = row.get("appendPassive" if append else "skills", ())
    by_slot: list[set[str]] = [set() for _ in range(5 if append else 3)]
    for item in skills:
        num = item.get("num")
        skill = item.get("skill", {}) if append else item
        if type(num) is not int or type(skill.get("id")) is not int:
            continue
        # Nice exports encode the visible append slots 1 through 5 as numbers 100 to 104.
        index = num - (100 if append and num >= 100 else 1)
        if 0 <= index < len(by_slot):
            by_slot[index].add(str(skill["id"]))
    return tuple(tuple(sorted(ids)) for ids in by_slot)


def _skill_ids(row: dict[str, Any], *, append: bool) -> tuple[str | None, ...]:
    return tuple(ids[0] if len(ids) == 1 else None for ids in _skill_variants(row, append=append))


def _portrait_sources(row: dict[str, Any], kind: CatalogKind) -> Iterator[str]:
    assets = row.get("extraAssets", {})
    faces = assets.get("faces", {})
    for group in ("ascension", "costume") if kind == CatalogKind.SERVANT else ("equip",):
        yield from (url for url in faces.get(group, {}).values() if isinstance(url, str))
    if kind == CatalogKind.SERVANT:
        for group in assets.get("facesChange", {}).values():
            if isinstance(group, dict):
                yield from (url for url in group.values() if isinstance(url, str))


def vision_entry(
    region: Region, snapshot_id: str, kind: CatalogKind, dataset: str, row: dict[str, Any]
) -> VisionEntry | None:
    if kind == CatalogKind.SERVANT and normalize_gallery_record(region, row) is None:
        return None
    ident, number, name = str(row["id"]), row["collectionNo"], row["name"]
    if not isinstance(name, str) or not name.strip() or type(number) is not int or number < 1:
        return None
    rarity, class_name = row.get("rarity"), row.get("className")
    entry = CatalogEntry(
        CatalogReference(region, snapshot_id, kind, ident),
        name,
        f"{export_url(dataset)}#id={ident}",
        collection_number=number,
        rarity=rarity if type(rarity) is int else None,
        class_name=class_name if isinstance(class_name, str) else None,
    )
    return VisionEntry(
        entry,
        _skill_ids(row, append=False),
        _skill_ids(row, append=True),
        _skill_variants(row, append=False),
        essence_growth(row) if kind == CatalogKind.CRAFT_ESSENCE else None,
    )


class LocalVisionCatalog:
    def __init__(self, exports: AtlasExports, work: Path) -> None:
        self.exports = exports
        self.work = work
        self.art = AtlasLocalArt(exports.root)
        self._key: tuple[Path, int] | None = None
        self._cached: VisionCatalog | None = None

    def build(self, region: Region, *, revision: str | None = None) -> VisionCatalog:
        if region != Region.NA:
            raise ApplicationError(
                "Visual recognition needs an installed regional portrait library. NA is available."
            )
        installed = self.exports.installed(revision)
        if installed is None:
            raise ApplicationError("Install the matching NA Atlas library before scanning.")
        folder, inventory = installed
        media = self.art.inventory(inventory.revision)
        if media is None:
            raise ApplicationError("Download the local NA portrait library before scanning.")
        key = (media, media.stat().st_mtime_ns)
        if key == self._key and self._cached is not None:
            return self._cached
        self.work.mkdir(parents=True, exist_ok=True)
        snapshot = CatalogSnapshot(
            region,
            f"atlas-nice-v1-{inventory.revision}",
            "atlas-academy",
            inventory.verified_at_utc,
            1,
            False,
            inventory.revision,
        )
        entries: dict[EntryKey, VisionEntry] = {}
        indexes: dict[CatalogKind, PortraitIndex] = {}
        for kind, dataset in (
            (CatalogKind.SERVANT, "nice_servant"),
            (CatalogKind.CRAFT_ESSENCE, "nice_equip"),
        ):
            cache = (
                self.work
                / f"portraits-{inventory.revision}-{key[1]}-{kind}-v{_DESCRIPTOR_VERSION}.npz"
            )
            ids: list[str] = []
            vectors: list[Vector] = []
            for row in export_rows(folder / "exports" / f"{dataset}.json"):
                entry = vision_entry(region, snapshot.snapshot_id, kind, dataset, row)
                if entry is None:
                    continue
                ident = entry.entry.reference.catalog_id
                entries[kind, ident] = entry
                if not cache.is_file():
                    for url in dict.fromkeys(_portrait_sources(row, kind)):
                        try:
                            path = self.art.resolve_source(media, inventory.revision, url)
                            with Image.open(path) as raw:
                                vectors.append(descriptor(raw))
                            ids.append(ident)
                        except (NotFound, OSError):
                            continue
            if not cache.is_file():
                if not vectors:
                    raise ApplicationError(f"The Atlas library contains no local {kind} portraits.")
                temporary = cache.with_suffix(".tmp")
                with temporary.open("wb") as stream:
                    np.savez_compressed(stream, ids=np.array(ids), matrix=np.stack(vectors))
                temporary.replace(cache)
            with np.load(cache, allow_pickle=False) as bundle:
                indexes[kind] = PortraitIndex(
                    tuple(str(ident) for ident in bundle["ids"]), bundle["matrix"]
                )
        self._key = key
        self._cached = VisionCatalog(snapshot, entries, indexes)
        return self._cached
