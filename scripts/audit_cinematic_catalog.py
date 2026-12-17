"""Measure every installed regional dossier and its local artwork coverage."""

import argparse
import json
import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from chaldea_ai.application.contracts import NotFound
from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.artwork_catalog import GalleryRecord, is_atlas_raster_reference
from chaldea_ai.infrastructure.atlas_local_art import AtlasLocalArt, LocalArtKind


def _approved(frontend: Path) -> set[tuple[str, str, str, str]]:
    manifest = frontend / "approved-media" / "manifest.json"
    if not manifest.is_file():
        return set()
    return {
        (item["region"], item["catalogId"], item["variant"], item["kind"])
        for item in json.loads(manifest.read_bytes())["assets"]
        if re.fullmatch(r"/approved-media/[a-f0-9]{64}\.(webp|avif|png|jpg)", item["url"])
        and (frontend / item["url"].lstrip("/")).is_file()
        and (item["kind"] != "figure" or item.get("transparent"))
    }


def _local_file(
    local: AtlasLocalArt, record: GalleryRecord, kind: LocalArtKind, variant: str
) -> bool:
    try:
        local.resolve(record, kind, variant)
    except NotFound:
        return False
    return True


def audit(db: Path | None, frontend: Path) -> dict[str, object]:
    runtime = create_runtime(db)
    local = AtlasLocalArt(runtime.atlas_exports.root)
    catalog = runtime.atlas_exports.gallery
    approved = _approved(frontend)
    regions: dict[str, object] = {}
    for region in Region:
        total = catalog.page(region, "", 0, 1).total
        seen: set[int] = set()
        rows = []
        counts: Counter[str] = Counter()
        modes: Counter[str] = Counter()
        for entry in catalog.page(region, "", 0, total).items:
            record = catalog.record(region, entry.catalog_id, spoilers=True)
            assert record.servant.name.strip() and entry.catalog_id > 0
            assert entry.catalog_id not in seen and record.servant.region == region
            seen.add(entry.catalog_id)
            assert all(is_atlas_raster_reference(asset.url, region) for asset in record.assets)
            families = {asset.family for asset in record.assets}
            counts.update(families)
            appearances = {asset.variant for asset in record.assets if asset.family != "skillIcon"}
            ascensions = sorted(
                (variant for variant in appearances if variant.startswith("ascension-")),
                key=lambda variant: int(variant.split("-")[1]),
            )
            if len(ascensions) > 1:
                counts["multiple_ascensions"] += 1
            if any(variant.startswith("costume-") for variant in appearances):
                counts["costumes"] += 1
            if any(asset.url.endswith("_merged.png") for asset in record.assets):
                counts["merged_sheet_review"] += 1
            if any(asset.family.startswith("charaFigureMulti") for asset in record.assets):
                counts["multi_figure"] += 1
            permitted = ascensions if region == Region.NA else ["ascension-1"]
            final = permitted[-1] if permitted else "ascension-1"
            cards = sum(_local_file(local, record, "card", stage) for stage in ascensions)
            figures = any(
                (region, str(entry.catalog_id), stage, "figure") in approved
                for stage in appearances
            )
            counts["local_ascension_cards"] += cards
            counts["any_local_card"] += cards > 0
            counts["approved_transparent_servants"] += figures
            counts["gameplay_facts"] += bool(record.servant.facts)
            mode = "archive"
            for kind, mode_name in (
                ("figure", "figure"),
                ("card", "illustration"),
                ("portrait", "portrait"),
            ):
                staged = (region, str(entry.catalog_id), final, kind) in approved
                preview = (kind == "card" and _local_file(local, record, "card", final)) or (
                    kind == "portrait"
                    and "faces" in families
                    and _local_file(local, record, "portrait", final)
                )
                if staged or preview:
                    mode = mode_name
                    break
            modes[mode] += 1
            rows.append(
                {
                    "id": entry.catalog_id,
                    "name": entry.name,
                    "class": entry.class_name,
                    "rarity": entry.rarity,
                    "gender": record.servant.facts.gender if record.servant.facts else None,
                    "default": final,
                    "ascensions": ascensions,
                    "mode": mode,
                }
            )
        assert len(seen) == total
        release = catalog.page(region, "", 0, 1).release
        regions[region] = {
            "eligible": total,
            "resolved": len(seen),
            "revision": release.revision if release else None,
            "servants_by_family": dict(sorted(counts.items())),
            "modes": dict(modes),
            "servants": rows,
        }
    na_release = catalog.page(Region.NA, "", 0, 1).release
    inventory = local.inventory(na_release.revision) if na_release else None
    media = json.loads(inventory.read_bytes()) if inventory else {}
    return {
        "regions": regions,
        "archive": asdict(runtime.atlas_archive.verify()),
        "registry_bytes": catalog.path.stat().st_size,
        "cached_media": {
            "files": len(media.get("assets", [])),
            "failures": len(media.get("failed", [])),
            "bytes_by_format": media.get("bytes_by_format", {}),
        },
        "approved_entries": len(approved),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--frontend", type=Path, default=Path("frontend/dist"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.db, args.frontend)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
