"""Local Atlas reference inventory independent of approved browser artwork."""

import hashlib
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.parse import urlsplit

import httpx

from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.artwork_catalog import normalize_gallery_record
from chaldea_ai.infrastructure.atlas_exports import MediaStatus, export_rows

_MEDIA_LIMIT = 70_000_000
_INVENTORY = "media-inventory.json"
_SKILLS = ("/NA/SkillIcons/", "/NA/BuffIcons/")
_SKILL_GROUPS = ("skills", "classPassive", "extraPassive", "appendPassive", "noblePhantasms")
_ART = {
    "nice_equip": ("charaGraph", "faces", "equipFace"),
    "nice_command_code": ("charaGraph", "faces"),
    "nice_mystic_code": ("masterFace", "masterFigure", "item"),
}


def _urls(value: object) -> Iterator[str]:
    if isinstance(value, str) and value.startswith("https://"):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _urls(child)
    elif isinstance(value, list):
        for child in value:
            yield from _urls(child)


def _skill_art(row: dict[str, Any]) -> Iterator[str]:
    return (
        url
        for field in _SKILL_GROUPS
        for url in _urls(row.get(field))
        if urlsplit(url).path.startswith(_SKILLS)
    )


def _servant_art(row: dict[str, Any]) -> Iterator[str]:
    record = normalize_gallery_record(Region.NA, row)
    if record:
        yield from (reference.url for reference in record[1])
        yield from _skill_art(row)
    elif row.get("type") == "enemyCollectionDetail":
        extra = row.get("extraAssets", {})
        yield from _urls(extra.get("charaGraph", {}).get("ascension", {}).get("0"))


def _equipment_art(row: dict[str, Any], fields: tuple[str, ...]) -> Iterator[str]:
    for form in (row, *row.get("costumes", [])):
        assets = form.get("extraAssets", {})
        for field in fields:
            yield from _urls(assets.get(field))
    yield from _skill_art(row)


def _war_art(row: dict[str, Any]) -> Iterator[str]:
    for field in ("banner", "headerImage"):
        yield from _urls(row.get(field))
    for item in row.get("maps", []):
        yield from _urls(item.get("mapImage"))
        yield from _urls(item.get("headerImage"))


def _catalog_art(row: dict[str, Any], dataset: str, timestamp: int) -> Iterator[str]:
    match dataset:
        case "nice_servant":
            yield from _servant_art(row)
        case "nice_equip" | "nice_command_code" | "nice_mystic_code":
            yield from _equipment_art(row, _ART[dataset])
        case "nice_item":
            yield from _urls(row.get("icon"))
        case "nice_event" if row["startedAt"] <= timestamp:
            yield from _urls(row.get("banner"))
            yield from _urls(row.get("noticeBanner"))
        case "nice_war":
            yield from _war_art(row)
        case "nice_bgm" if not row.get("notReleased", True):
            yield from _urls(row.get("audioAsset"))
            yield from _urls(row.get("logo"))


def _extension(url: str) -> str | None:
    parts = urlsplit(url)
    extension = Path(parts.path).suffix.lower()
    if (
        parts.scheme == "https"
        and parts.netloc == "static.atlasacademy.io"
        and parts.path.startswith("/NA/")
        and not parts.query
        and not parts.fragment
        and extension in {".png", ".mp3"}
    ):
        return extension
    return None


def _read(folder: Path) -> dict[str, Any]:
    try:
        report = json.loads((folder / _INVENTORY).read_bytes())
    except (FileNotFoundError, ValueError):
        return {}
    return report if isinstance(report, dict) else {}


def media_status(folder: Path) -> MediaStatus:
    report = _read(folder)
    assets, failed = report.get("assets", []), report.get("failed", [])
    unavailable = sum(item.get("http_status") == 404 for item in failed)
    return MediaStatus(
        available=len(assets),
        unavailable=unavailable,
        pending=len(report.get("pending", [])) + len(failed) - unavailable,
        bytes=sum(item["bytes"] for item in assets),
    )


def _safe_file(data: Path, file: dict[str, Any]) -> bool:
    relative, size = file.get("path"), file.get("bytes")
    if not isinstance(relative, str) or not isinstance(size, int):
        return False
    path = (data / relative).resolve()
    return path.is_relative_to(data) and path.is_file() and path.stat().st_size == size


def _previous_files(root: Path, folder: Path, current: dict[str, Any]) -> dict[str, dict[str, Any]]:
    known = {item["url"]: item for item in current.get("assets", [])}
    for other in root.iterdir():
        if other != folder and other.is_dir() and not other.name.startswith("."):
            for item in _read(other).get("assets", []):
                known.setdefault(item["url"], item)
    return known


def _download(client: httpx.Client, url: str, folder: Path, data: Path) -> dict[str, Any]:
    extension = _extension(url)
    if extension is None:
        raise ValueError("Atlas media URL is outside the NA sources.")
    target = folder / (hashlib.sha256(url.encode()).hexdigest() + extension)
    if not target.exists():
        temp = None
        try:
            with client.stream("GET", url, headers={"Accept": "image/png,audio/mpeg"}) as response:
                response.raise_for_status()
                with NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as output:
                    temp = Path(output.name)
                    size = 0
                    for chunk in response.iter_bytes(chunk_size=128 * 1024):
                        size += len(chunk)
                        if size > _MEDIA_LIMIT:
                            raise ValueError("Atlas media exceeds the local size limit.")
                        output.write(chunk)
            _validate_header(temp, extension)
            temp.rename(target)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    _validate_header(target, extension)
    with target.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {
        "url": url,
        "path": target.relative_to(data).as_posix(),
        "format": extension[1:],
        "bytes": target.stat().st_size,
        "sha256": digest,
    }


def _validate_header(path: Path, extension: str) -> None:
    with path.open("rb") as stream:
        header = stream.read(16)
    if extension == ".png" and header == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
        return
    if (
        extension == ".mp3"
        and len(header) == 16
        and (header.startswith(b"ID3") or (header[0] == 255 and header[1] & 0xE0 == 0xE0))
    ):
        return
    raise ValueError(f"Atlas response does not match {extension}.")


def refresh_media(root: Path, folder: Path, timestamp: int, client: httpx.Client | None) -> None:
    current = _read(folder)
    data = root.parents[1]
    settled = not current.get("pending") and all(
        entry.get("http_status") == 404 for entry in current.get("failed", [])
    )
    if (
        current
        and (client is None or settled)
        and all(_safe_file(data, entry) for entry in current.get("assets", []))
    ):
        return
    by_url: dict[str, set[str]] = {}
    for dataset in ("nice_servant", *_ART, "nice_item", "nice_event", "nice_war", "nice_bgm"):
        for row in export_rows(folder / "exports" / f"{dataset}.json"):
            for url in _catalog_art(row, dataset, timestamp):
                if _extension(url):
                    by_url.setdefault(url, set()).add(dataset)

    known = _previous_files(root, folder, current)
    assets = {
        url: known[url] for url in by_url.keys() & known.keys() if _safe_file(data, known[url])
    }
    failed = {
        item["url"]: item
        for item in current.get("failed", [])
        if item["http_status"] == 404 and item["url"] in by_url and item["url"] not in assets
    }
    pending = sorted(by_url.keys() - assets.keys() - failed.keys())
    if client is not None and pending:
        destination = (folder / "media").resolve()
        if not destination.is_relative_to(folder):
            raise ValueError("The Atlas media folder is outside the local revision.")
        destination.mkdir(exist_ok=True)
        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs = {url: pool.submit(_download, client, url, destination, data) for url in pending}
            for url, result in jobs.items():
                try:
                    assets[url] = result.result()
                except httpx.HTTPStatusError as exc:
                    failed[url] = {"url": url, "http_status": exc.response.status_code}
                except (httpx.TransportError, ValueError):
                    failed[url] = {"url": url, "http_status": None}
        pending = []

    report = {
        "region": "NA",
        "revision": folder.name.split("-")[0],
        "path_base": "data",
        "provider_timestamp": timestamp,
        "unique_requested_urls": len(by_url),
        "unique_verified_files": len(assets),
        "assets": [
            {**item, "datasets": sorted(by_url[url])} for url, item in sorted(assets.items())
        ],
        "pending": [{"url": url, "datasets": sorted(by_url[url])} for url in pending],
        "failed": [
            {**item, "datasets": sorted(by_url[url])} for url, item in sorted(failed.items())
        ],
    }
    temporary = folder / (_INVENTORY + ".part")
    try:
        temporary.write_text(json.dumps(report, ensure_ascii=True, indent=2) + "\n", "utf-8")
        temporary.replace(folder / _INVENTORY)
    finally:
        temporary.unlink(missing_ok=True)
