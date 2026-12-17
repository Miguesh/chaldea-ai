"""Resolve downloaded NA portraits and Saint Graphs for the loopback console."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Literal

from chaldea_ai.application.contracts import NotFound
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.artwork_catalog import GalleryRecord, is_atlas_raster_reference
from chaldea_ai.infrastructure.atlas_exports import export_rows

type LocalArtKind = Literal["portrait", "card", "command", "skill", "material"]
type EssenceArtPurpose = Literal["thumbnail", "full"]
_REVISION = re.compile(r"[a-f0-9]{6,64}")
_PNG = b"\x89PNG\r\n\x1a\n"


def _sources(record: GalleryRecord, kind: LocalArtKind, variant: str) -> tuple[str, ...]:
    if kind == "skill" and variant in {"slot-1", "slot-2", "slot-3"}:
        return tuple(
            reference.url
            for reference in record.assets
            if reference.family == "skillIcon" and reference.part == variant[-1]
        )
    if kind == "material" and (facts := record.servant.facts):
        return tuple(
            dict.fromkeys(
                item.icon
                for stage in facts.development
                for item in stage.materials
                if variant == f"item-{item.id}"
                and item.icon
                and is_atlas_raster_reference(item.icon, record.servant.region)
            )
        )
    families = {
        "portrait": ("faces", "charaGraph"),
        "card": ("charaGraph",),
        "command": ("commands",),
    }.get(kind, ())
    return tuple(
        reference.url
        for family in families
        for reference in record.assets
        if reference.family == family and reference.variant == variant
    )


@dataclass(frozen=True, slots=True)
class _Raster:
    path: str
    size: int


class AtlasLocalArt:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.data = root.parents[1]
        self._lock = Lock()
        self._cached: tuple[Path, int, int] | None = None
        self._files: dict[str, _Raster] = {}
        self._equipment_key: tuple[Path, int, int] | None = None
        self._equipment: dict[tuple[int, EssenceArtPurpose], tuple[str, ...]] = {}

    def inventory(self, revision: str) -> Path | None:
        if not _REVISION.fullmatch(revision):
            return None
        paths = (path / "media-inventory.json" for path in self.root.glob(revision + "*"))
        candidates = (
            path
            for path in paths
            if path.is_file()
            and (path.parent.name == revision or path.parent.name.startswith(revision + "-"))
            and path.resolve().is_relative_to(self.root)
        )
        return max(candidates, key=lambda path: path.stat().st_mtime_ns, default=None)

    def _index(self, inventory: Path, revision: str) -> dict[str, _Raster]:
        with self._lock:
            stat = inventory.stat()
            key = (inventory, stat.st_mtime_ns, stat.st_size)
            if key != self._cached:
                try:
                    report = json.loads(inventory.read_bytes())
                except ValueError as exc:
                    raise NotFound(
                        "The downloaded Atlas artwork inventory is unavailable."
                    ) from exc
                if (
                    not isinstance(report, dict)
                    or report.get("region") != "NA"
                    or report.get("revision") != revision
                    or not isinstance(report.get("assets"), list)
                ):
                    raise NotFound("The local artwork inventory belongs to another Atlas release.")
                self._files = {
                    item["url"]: _Raster(item["path"], item["bytes"])
                    for item in report.get("assets", [])
                    if isinstance(item, dict)
                    and isinstance(item.get("path"), str)
                    and isinstance(item.get("url"), str)
                    and type(item.get("bytes")) is int
                    and item["bytes"] > 0
                    and item["path"].lower().endswith(".png")
                }
                self._cached = key
            return self._files

    def _raster(self, inventory: Path, revision: str, urls: tuple[str, ...]) -> Path:
        files = self._index(inventory, revision)
        allowed = (self.root, (self.data / "atlas-artwork" / "NA").resolve())
        for url in urls:
            asset = files.get(url)
            if asset is None:
                continue
            path = (self.data / asset.path).resolve()
            if not any(path.is_relative_to(root) for root in allowed) or not path.is_file():
                continue
            if path.stat().st_size != asset.size:
                continue
            with path.open("rb") as raster:
                if raster.read(len(_PNG)) == _PNG:
                    return path
        raise NotFound("No downloaded illustration is available for this record.")

    def resolve(self, record: GalleryRecord, kind: LocalArtKind, variant: str) -> Path:
        revision = record.release.revision
        inventory = self.inventory(revision) if record.servant.region == Region.NA else None
        if inventory is None:
            raise NotFound("Local artwork is unavailable for this Atlas release.")
        return self._raster(inventory, revision, _sources(record, kind, variant))

    def resolve_source(self, inventory: Path, revision: str, url: str) -> Path:
        if not is_atlas_raster_reference(url, Region.NA):
            raise NotFound("The image reference is outside the installed NA Atlas library.")
        return self._raster(inventory, revision, (url,))

    def essence(self, revision: str, ident: int, purpose: EssenceArtPurpose = "thumbnail") -> Path:
        inventory = self.inventory(revision)
        if inventory is None:
            raise NotFound("Local artwork is unavailable for this Atlas release.")
        export = inventory.parent / "exports" / "nice_equip.json"
        if not export.is_file() or not export.resolve().is_relative_to(inventory.parent):
            raise NotFound("The matching Craft Essence export is unavailable.")
        stat = export.stat()
        key = export, stat.st_mtime_ns, stat.st_size
        with self._lock:
            if key != self._equipment_key:
                equipment: dict[tuple[int, EssenceArtPurpose], tuple[str, ...]] = {}
                for row in export_rows(export):
                    assets, catalog_id = row.get("extraAssets"), row.get("id")
                    if not isinstance(assets, dict) or type(catalog_id) is not int:
                        continue
                    urls: dict[str, str] = {}
                    for family in ("equipFace", "faces", "charaGraph"):
                        group = assets.get(family)
                        equip = group.get("equip") if isinstance(group, dict) else None
                        url = equip.get(str(catalog_id)) if isinstance(equip, dict) else None
                        if isinstance(url, str) and is_atlas_raster_reference(url, Region.NA):
                            urls[family] = url
                    equipment[catalog_id, "thumbnail"] = tuple(
                        urls[key] for key in ("equipFace", "faces", "charaGraph") if key in urls
                    )
                    equipment[catalog_id, "full"] = (
                        (urls["charaGraph"],) if "charaGraph" in urls else ()
                    )
                self._equipment = equipment
                self._equipment_key = key
            candidates = self._equipment.get((ident, purpose), ())
        return self._raster(inventory, revision, candidates)
