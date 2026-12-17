"""Index Atlas Servant artwork references without retrieving game images."""

import argparse
import io
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import Request, urlopen

import ijson

from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.artwork_catalog import (
    ArtworkCatalog,
    ArtworkReference,
    GalleryRelease,
    GalleryServant,
    normalize_gallery_record,
    registry_path,
)
from chaldea_ai.infrastructure.atlas_archive import ArchiveBatch, AtlasArchive

_ATLAS = "https://api.atlasacademy.io"
_MAX_EXPORT = 100_000_000


def _download(url: str, maximum: int) -> bytes:
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "CHALDE.AI"})
    with urlopen(request, timeout=60) as response:
        if response.geturl() != url:
            raise ValueError("Atlas changed the requested export location.")
        data = response.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("Atlas metadata exceeds the import limit.")
    return data


def _bulk(
    archive: AtlasArchive, region: Region, url: str, *, offline: bool, refresh: bool
) -> ArchiveBatch | None:
    prefix = "artwork/catalog/" + url.rsplit("/", 1)[-1] + "/"
    keys = archive.keys(region, prefix)
    if keys and not refresh:
        return archive.get(region, keys[0])
    if offline:
        return None

    before = _download(_ATLAS + "/info", 100_000)
    state = json.loads(before)[region]
    key = f"{prefix}{state['timestamp']}-{state['hash']}"
    if key in keys:
        return archive.get(region, key)
    payload = _download(url, _MAX_EXPORT)
    after = _download(_ATLAS + "/info", 100_000)
    if json.loads(after)[region] != state:
        raise ValueError("Atlas changed revision during the artwork export. Retry.")
    archive.save(
        region,
        key,
        state["hash"],
        state["timestamp"],
        datetime.now(UTC),
        {
            "servant-export": (url, None, payload),
            "revision-before": (_ATLAS + "/info", None, before),
            "revision-after": (_ATLAS + "/info", None, after),
        },
    )
    return archive.get(region, key)


def _detail_batches(archive: AtlasArchive, region: Region) -> Iterator[ArchiveBatch]:
    for key in archive.keys(region, "servant/"):
        batch = archive.get(region, key)
        if "servant-detail" in batch.responses:
            yield batch


def discover(
    archive: AtlasArchive,
    catalog: ArtworkCatalog,
    region: Region,
    *,
    offline: bool = False,
    refresh: bool = False,
    english: bool = False,
) -> dict[str, object]:
    export = "nice_servant_lang_en.json" if english and region == Region.JP else "nice_servant.json"
    url = f"{_ATLAS}/export/{region}/{export}"
    batch = _bulk(archive, region, url, offline=offline, refresh=refresh)
    cached = tuple(_detail_batches(archive, region))
    parsed: list[tuple[GalleryServant, tuple[ArtworkReference, ...]]] = []
    if batch:
        payload = batch.payload("servant-export", url)
        release = GalleryRelease(region, batch.manifest.revision, url, len(payload), True)
        details = {
            json.loads(chunk.responses["servant-detail"])["id"]: chunk
            for chunk in cached
            if chunk.manifest.revision == release.revision
        }
        rows = ijson.items(io.BytesIO(payload), "item")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Unexpected Atlas Servant record shape.")
            if row["id"] in details:
                # Keep the selected export language while preferring already archived art facts.
                row["extraAssets"] = json.loads(details[row["id"]].responses["servant-detail"]).get(
                    "extraAssets"
                )
            record = normalize_gallery_record(region, row)
            if record:
                parsed.append(record)
    else:
        if not cached:
            raise ValueError(f"No archived artwork metadata found for {region}.")
        newest = max(cached, key=lambda item: item.manifest.provider_timestamp).manifest
        rows_by_id = {}
        source_bytes = 0
        for chunk in cached:
            if chunk.manifest.revision == newest.revision:
                data = chunk.responses["servant-detail"]
                source_bytes += len(data)
                row = json.loads(data)
                rows_by_id[row["id"]] = row
        for row in rows_by_id.values():
            record = normalize_gallery_record(region, row)
            if record:
                parsed.append(record)
        release = GalleryRelease(
            region, newest.revision, "local Atlas detail archive", source_bytes, False
        )
    if not parsed:
        raise ValueError(f"No playable collection records found for {region}.")
    catalog.install(release, parsed)
    return {
        "region": region,
        "revision": release.revision,
        "complete_export": release.complete,
        "source": release.source,
        "source_bytes": release.source_bytes,
        "servants": len(parsed),
        "asset_references": sum(len(assets) for _, assets in parsed),
        "families": catalog.coverage(region),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, help="Account database whose sidecars are used.")
    parser.add_argument("--region", choices=("NA", "JP", "both"), default="both")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--english", action="store_true", help="Use Atlas's JP English export.")
    args = parser.parse_args()
    if args.offline and args.refresh:
        parser.error("--offline and --refresh are mutually exclusive")
    runtime = create_runtime(args.db)
    catalog = ArtworkCatalog(registry_path(runtime.database.path))
    regions = tuple(Region) if args.region == "both" else (Region(args.region),)
    for region in regions:
        report = discover(
            runtime.atlas_archive,
            catalog,
            region,
            offline=args.offline,
            refresh=args.refresh,
            english=args.english,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"Artwork index size: {catalog.path.stat().st_size} bytes")
    print(f"Atlas archive size: {runtime.atlas_archive.path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
