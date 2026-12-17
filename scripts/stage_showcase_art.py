"""Stage explicitly licensed, local artwork for the showcase's same-origin cache."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.artwork_catalog import (
    ArtworkCatalog,
    is_atlas_raster_reference,
    registry_path,
)
from chaldea_ai.infrastructure.showcase_image import FigureLayout, process

_ASSET_LIMIT = 12_000_000
_TOKEN = r"^[A-Za-z0-9_-]{1,64}$"
_FILENAME = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.(webp|avif|png|jpe?g)$"
_BLOB = re.compile(r"[a-f0-9]{64}\.(webp|avif|png|jpg)")
_OUTPUT = Path(__file__).resolve().parents[1] / "frontend" / "public" / "approved-media"


class Artwork(BaseModel):
    model_config = ConfigDict(extra="forbid")
    region: Literal["NA", "JP"]
    catalogId: str = Field(pattern=_TOKEN)
    kind: Literal[
        "figure",
        "card",
        "portrait",
        "command",
        "status",
        "craft-essence",
        "class",
        "skill",
        "material",
    ]
    variant: str = Field(pattern=_TOKEN)
    file: str | None = Field(default=None, pattern=_FILENAME)
    credit: str = Field(min_length=1, max_length=200)
    rights_reference: str = Field(min_length=1, max_length=500)
    source_url: str | None = Field(default=None, max_length=1000)
    family: str | None = Field(default=None, pattern=_TOKEN)
    part: str = Field(default="", pattern=r"^[a-zA-Z0-9/_-]{0,64}$")
    released_confirmed: StrictBool = False
    layout: FigureLayout | None = None
    auto_layout: StrictBool = False


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1, 2]
    rights_confirmed: StrictBool
    assets: list[Artwork] = Field(max_length=20_000)


def _read(path: Path, maximum: int) -> bytes:
    with path.open("rb") as handle:
        data = handle.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError(f"File exceeds {maximum} bytes: {path.name}")
    return data


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _download_approved(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "CHALDE.AI approved artwork import"})
    with build_opener(_NoRedirect()).open(request, timeout=30) as response:
        data = response.read(_ASSET_LIMIT + 1)
    if len(data) > _ASSET_LIMIT:
        raise ValueError("Artwork exceeds the remote byte limit.")
    return data


def _publish(path: Path, bytes_: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        pending.write(bytes_)
        temporary = Path(pending.name)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _source(
    manifest_path: Path,
    item: Artwork,
    registry: ArtworkCatalog | None,
    allow_remote: bool,
) -> tuple[bytes, str | None, int | None, str | None]:
    if item.file and not item.source_url:
        source = manifest_path.parent / item.file
        if source.resolve(strict=True) != source or not source.is_file():
            raise ValueError("Artwork must be a regular file alongside the private manifest.")
        return _read(source, _ASSET_LIMIT), None, None, None
    if item.file or not item.source_url or registry is None or not allow_remote:
        raise ValueError("Provide one local file or enable an exact authorized Atlas reference.")
    if not item.released_confirmed or not item.catalogId.isdecimal():
        raise ValueError("Remote artwork requires an explicit release confirmation.")
    region = Region(item.region)
    if not is_atlas_raster_reference(item.source_url, region):
        raise ValueError("Remote artwork must use an Atlas HTTPS raster URL in its own region.")
    record = registry.record(region, int(item.catalogId), spoilers=True)
    families = {
        "figure": {
            "charaFigure",
            "charaFigureForm",
            "charaFigureMulti",
            "charaFigureMultiCombine",
            "charaFigureMultiLimitUp",
        },
        "card": {"charaGraph"},
        "portrait": {"faces", "narrowFigure"},
        "command": {"commands"},
        "status": {"status"},
    }
    source_ref = next(
        (
            ref
            for ref in record.assets
            if ref.url == item.source_url
            and ref.variant == item.variant
            and ref.family in families.get(item.kind, ())
            and ref.part == item.part
            and (not item.family or ref.family == item.family)
        ),
        None,
    )
    if source_ref is None:
        raise ValueError("Remote artwork does not match this region, item, family and appearance.")
    if item.source_url.endswith("_merged.png") and item.layout is None:
        raise ValueError("A merged standing figure requires reviewed crop metadata.")
    return (
        _download_approved(item.source_url),
        record.release.revision,
        record.servant.collection_number,
        source_ref.family,
    )


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stage(
    manifest_path: Path,
    output: Path,
    *,
    registry: ArtworkCatalog | None = None,
    allow_remote: bool = False,
) -> None:
    manifest_path = manifest_path.resolve(strict=True)
    manifest = Manifest.model_validate_json(_read(manifest_path, 12_000_000))
    if not manifest.rights_confirmed:
        raise ValueError("The manifest requires explicit authorization for its artwork.")
    if output.resolve() != output.absolute():
        raise ValueError("The approved-media destination must be the real local directory.")

    originals = manifest_path.parent / ".artwork-originals"
    if originals.resolve() != originals:
        raise ValueError("Use a regular private originals directory.")
    rows: list[dict[str, object]] = []
    private_rows: list[dict[str, object]] = []
    published: set[str] = set()
    keys: set[tuple[str, str, str, str, str]] = set()
    for item in manifest.assets:
        key = (item.region, item.catalogId, item.kind, item.variant, item.part)
        if key in keys:
            raise ValueError("Provide a single artwork file per region, item, kind and variant.")
        keys.add(key)
        if not item.credit.strip() or not item.rights_reference.strip():
            raise ValueError("Every staged asset needs attribution and a rights reference.")
        if manifest.version == 2 and not item.released_confirmed:
            raise ValueError("Confirm that an artwork variant is released before staging.")
        source = item.file or item.source_url or ""
        if source.endswith("_merged.png") and item.layout is None:
            raise ValueError("A merged standing figure requires reviewed crop metadata.")
        data, revision, collection, family = _source(
            manifest_path,
            item,
            registry,
            allow_remote and manifest.version == 2,
        )
        result = process(
            data, figure=item.kind == "figure", layout=item.layout, auto_layout=item.auto_layout
        )
        source_hash = _digest(data)
        original = source_hash + "." + result.source_format.lower()
        originals.mkdir(exist_ok=True)
        _publish(originals / original, data)
        output.mkdir(parents=True, exist_ok=True)
        rendition = {}
        for role, content in (("url", result.main), ("thumbnailUrl", result.thumbnail)):
            blob = _digest(content) + ".webp"
            published.add(blob)
            _publish(output / blob, content)
            rendition[role] = "/approved-media/" + blob
        expression_files = {}
        for identifier, content in result.expressions.items():
            name = _digest(content) + ".webp"
            _publish(originals / name, content)
            expression_files[identifier] = name
        row: dict[str, object] = {
            "region": item.region,
            "catalogId": item.catalogId,
            "kind": item.kind,
            "variant": item.variant,
            "part": item.part,
            "credit": item.credit,
            **rendition,
            "dimensions": result.output_size,
            "transparent": result.transparent,
        }
        rows.append(row)
        private_rows.append(
            {
                **row,
                "source_url": item.source_url,
                "source_sha256": source_hash,
                "provider_revision": revision,
                "collection_number": collection,
                "family": family,
                "rights_status": "operator-reviewed",
                "rights_reference": item.rights_reference,
                "availability": "staged",
                "source_dimensions": result.source_size,
                "source_content_type": "image/" + result.source_format.lower(),
                "original": original,
                "bounds": result.bounds,
                "processing": result.history,
                "confidence": result.confidence,
                "expressions": expression_files,
                "original_bytes": len(data),
                "image_bytes": len(result.main),
                "thumbnail_bytes": len(result.thumbnail),
            }
        )

    output.mkdir(parents=True, exist_ok=True)
    _publish(output / "manifest.json", json.dumps({"version": 1, "assets": rows}).encode("utf-8"))
    if private_rows or originals.exists():
        _publish(originals / "registry.json", json.dumps({"assets": private_rows}).encode("utf-8"))
    for old in output.iterdir():
        if _BLOB.fullmatch(old.name) and old.name not in published and old.is_file():
            old.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--db", type=Path, help="Account database whose artwork index is used.")
    parser.add_argument("--allow-remote", action="store_true")
    args = parser.parse_args()
    try:
        runtime = create_runtime(args.db)
        registry = ArtworkCatalog(registry_path(runtime.database.path))
        stage(args.manifest, _OUTPUT, registry=registry, allow_remote=args.allow_remote)
    except (ApplicationError, OSError, ValueError) as exc:
        parser.exit(2, f"Artwork staging failed: {exc}\n")


if __name__ == "__main__":
    main()
