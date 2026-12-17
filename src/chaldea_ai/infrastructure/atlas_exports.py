"""Revision-pinned North American Atlas exports for the local data library."""

import hashlib
import json
import shutil
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import uuid4

import httpx
import ijson  # type: ignore[import-untyped]
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from chaldea_ai.application.contracts import ApplicationError, Conflict
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.artwork_catalog import (
    ArtworkCatalog,
    ArtworkReference,
    GalleryRelease,
    GalleryServant,
    normalize_gallery_record,
)

ATLAS = "https://api.atlasacademy.io"
ATLAS_INFO = ATLAS + "/info"
EXPORTS = {
    "nice_servant": "Servants",
    "nice_servant_lore": "Servant lore",
    "nice_equip": "Craft Essences",
    "nice_equip_lore": "Craft Essence lore",
    "nice_war": "Wars and quests",
    "nice_event": "Events",
    "nice_command_code": "Command Codes",
    "nice_item": "Items and materials",
    "nice_mystic_code": "Mystic Codes",
    "nice_master_mission": "Master Missions",
    "nice_illustrator": "Illustrators",
    "nice_cv": "Voice actors",
    "nice_bgm": "Music catalog",
    "asset_storage": "Asset Storage",
}
_EXPORT_LIMIT = 300_000_000
type RevisionHash = Annotated[str, Field(pattern=r"^[a-f0-9]{6,64}$")]
type Row = dict[str, object]
type RecordHashes = dict[int | str, Counter[str]]
type GalleryRows = tuple[tuple[GalleryServant, tuple[ArtworkReference, ...]], ...]


def export_url(dataset: str) -> str:
    return f"{ATLAS}/export/NA/{dataset}.json"


class AtlasRevision(BaseModel):
    hash: RevisionHash
    timestamp: int = Field(gt=0)


class ExportChanges(BaseModel):
    added: int = 0
    updated: int = 0
    removed: int = 0


class ExportFile(BaseModel):
    dataset: str
    url: str
    records: int = Field(ge=0)
    bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    etag: str | None = None
    changes: ExportChanges | None = None


class ExportInventory(BaseModel):
    region: Literal["NA"] = "NA"
    revision: RevisionHash
    provider_timestamp: int = Field(gt=0)
    provider_revision_verified: Literal[True] = True
    verified_at_utc: AwareDatetime
    exports: tuple[ExportFile, ...]
    failed: tuple[object, ...] = ()


class MediaStatus(BaseModel):
    available: int = 0
    pending: int = 0
    unavailable: int = 0
    bytes: int = 0


class DatasetStatus(BaseModel):
    dataset: str
    label: str
    url: str
    records: int | None = None
    bytes: int | None = None
    changes: ExportChanges | None = None


class AtlasExportStatus(BaseModel):
    region: Literal["NA"] = "NA"
    revision: str | None = None
    updated_at: datetime | None = None
    datasets: tuple[DatasetStatus, ...]
    media: MediaStatus = Field(default_factory=MediaStatus)


class AtlasRefresh(BaseModel):
    outcome: Literal["updated", "current"]
    status: AtlasExportStatus


def export_rows(path: Path) -> Iterator[Row]:
    with path.open("rb") as source:
        if next(ijson.parse(source), None) != ("", "start_array", None):
            raise ValueError(f"{path.name} must contain an array of Atlas records.")
        source.seek(0)
        for row in ijson.items(source, "item"):
            if not isinstance(row, dict):
                raise ValueError(f"{path.name} contains an invalid Atlas record.")
            yield row


def _fingerprints(path: Path, dataset: str) -> RecordHashes:
    result: defaultdict[int | str, Counter[str]] = defaultdict(Counter)
    for row in export_rows(path):
        key = row.get("path" if dataset == "asset_storage" else "id")
        if not isinstance(key, (str, int)) or isinstance(key, bool):
            raise ValueError(f"Missing record identity in {path.name}.")
        body = json.dumps(
            row, ensure_ascii=True, default=str, sort_keys=True, separators=(",", ":")
        )
        result[key][hashlib.sha256(body.encode()).hexdigest()] += 1
    return result


def _changes(old: RecordHashes, new: RecordHashes) -> ExportChanges:
    changes = ExportChanges()
    for key in old.keys() | new.keys():
        before, after = old.get(key, Counter()), new.get(key, Counter())
        remaining_old, remaining_new = (before - after).total(), (after - before).total()
        updated = min(remaining_old, remaining_new)
        changes.added += remaining_new - updated
        changes.updated += updated
        changes.removed += remaining_old - updated
    return changes


def _inventory(folder: Path) -> ExportInventory | None:
    path = folder / "export-inventory.json"
    if not path.is_file():
        return None
    try:
        report = ExportInventory.model_validate_json(path.read_bytes())
        if report.failed or {entry.dataset for entry in report.exports} != EXPORTS.keys():
            return None
        if len(report.exports) != len(EXPORTS):
            return None
        for entry in report.exports:
            payload = folder / "exports" / f"{entry.dataset}.json"
            if entry.url != export_url(entry.dataset) or payload.stat().st_size != entry.bytes:
                return None
    except (FileNotFoundError, ValidationError):
        return None
    return report


def _pull_export(
    client: httpx.Client, dataset: str, folder: Path, previous: tuple[Path, ExportFile] | None
) -> ExportFile:
    url = export_url(dataset)
    target = folder / f"{dataset}.json"
    size = 0
    digest = hashlib.sha256()
    old_path, old = previous if previous else (None, None)
    headers = {"If-None-Match": old.etag} if old and old.etag and old_path else {}
    if headers and old_path is not None and old is not None:
        with old_path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != old.sha256:
                headers.clear()
    with client.stream("GET", url, headers=headers) as response:
        if response.status_code == 304 and headers and old and old_path:
            shutil.copyfile(old_path, target)
            return old.model_copy(update={"changes": ExportChanges()})
        response.raise_for_status()
        etag = response.headers.get("etag")
        with target.open("xb") as stream:
            for chunk in response.iter_bytes(chunk_size=256 * 1024):
                size += len(chunk)
                if size > _EXPORT_LIMIT:
                    raise ValueError(f"Atlas export exceeds the local size limit: {dataset}.")
                digest.update(chunk)
                stream.write(chunk)
    checksum = digest.hexdigest()
    if old and old.sha256 == checksum:
        return old.model_copy(update={"etag": etag, "changes": ExportChanges()})
    new = _fingerprints(target, dataset)
    before = _fingerprints(old_path, dataset) if old_path else {}
    return ExportFile(
        dataset=dataset,
        url=url,
        bytes=size,
        sha256=checksum,
        etag=etag,
        records=sum(entry.total() for entry in new.values()),
        changes=_changes(before, new),
    )


def _read_gallery(path: Path) -> GalleryRows:
    records = tuple(
        record
        for row in export_rows(path)
        if (record := normalize_gallery_record(Region.NA, row)) is not None
    )
    if not records:
        raise ValueError("Atlas returned no playable NA Servants.")
    return records


class AtlasExports:
    def __init__(self, root: Path, gallery: ArtworkCatalog) -> None:
        self.root = root.resolve()
        self.gallery = gallery

    def _local(self, revision: str | None = None) -> tuple[Path, ExportInventory] | None:
        if not self.root.is_dir():
            return None
        return max(
            (
                (folder, inventory)
                for folder in self.root.iterdir()
                if folder.is_dir()
                and not folder.name.startswith(".")
                and (inventory := _inventory(folder)) is not None
                and (revision is None or inventory.revision == revision)
            ),
            key=lambda item: (item[1].provider_timestamp, item[1].verified_at_utc),
            default=None,
        )

    def status(self) -> AtlasExportStatus:
        from chaldea_ai.infrastructure.atlas_export_media import media_status

        local = self._local()
        inventory = local[1] if local else None
        entries = {entry.dataset: entry for entry in inventory.exports} if inventory else {}
        return AtlasExportStatus(
            revision=inventory.revision if inventory else None,
            updated_at=inventory.verified_at_utc if inventory else None,
            datasets=tuple(
                DatasetStatus(
                    dataset=name,
                    label=label,
                    url=export_url(name),
                    records=entry.records if (entry := entries.get(name)) else None,
                    bytes=entry.bytes if entry else None,
                    changes=entry.changes if entry else None,
                )
                for name, label in EXPORTS.items()
            ),
            media=media_status(local[0]) if local else MediaStatus(),
        )

    def installed(self, revision: str | None = None) -> tuple[Path, ExportInventory] | None:
        """Return the installed, verified export folder and its inventory."""
        return self._local(revision)

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.root / ".refresh.sqlite3", timeout=0)) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                    raise Conflict("An Atlas refresh is already running.") from exc
                raise
            yield

    @staticmethod
    def _revision(client: httpx.Client) -> AtlasRevision:
        response = client.get(ATLAS_INFO)
        response.raise_for_status()
        return AtlasRevision.model_validate(response.json()["NA"])

    def _install(
        self,
        client: httpx.Client,
        revision: AtlasRevision,
        old: tuple[Path, ExportInventory] | None,
    ) -> tuple[Path, GalleryRows]:
        with TemporaryDirectory(dir=self.root, prefix=".refresh-") as temp:
            stage = Path(temp) / "snapshot"
            exports = stage / "exports"
            exports.mkdir(parents=True)
            previous = (
                {
                    entry.dataset: (old[0] / "exports" / f"{entry.dataset}.json", entry)
                    for entry in old[1].exports
                }
                if old
                else {}
            )
            with ThreadPoolExecutor(max_workers=4) as pool:
                jobs = [
                    pool.submit(
                        _pull_export,
                        client,
                        name,
                        exports,
                        previous.get(name),
                    )
                    for name in EXPORTS
                ]
                reports = tuple(job.result() for job in jobs)
            if self._revision(client) != revision:
                raise Conflict("Atlas changed revision during the refresh. Run the update again.")
            gallery = _read_gallery(exports / "nice_servant.json")
            report = ExportInventory(
                revision=revision.hash,
                provider_timestamp=revision.timestamp,
                verified_at_utc=datetime.now(UTC),
                exports=reports,
            )
            (stage / "export-inventory.json").write_text(report.model_dump_json(indent=2), "utf-8")
            destination = self.root / revision.hash
            if destination.exists():
                destination = self.root / f"{revision.hash}-{uuid4().hex[:8]}"
            stage.rename(destination)
        return destination, gallery

    def _update_gallery(
        self, folder: Path, revision: AtlasRevision, records: GalleryRows | None
    ) -> None:
        current = self.gallery.page(Region.NA, "", 0, 1).release
        if current and current.revision == revision.hash and current.complete:
            return
        path = folder / "exports" / "nice_servant.json"
        self.gallery.install(
            GalleryRelease(
                Region.NA, revision.hash, export_url("nice_servant"), path.stat().st_size, True
            ),
            records if records is not None else _read_gallery(path),
        )

    def refresh(
        self, *, download_media: bool = False, transport: httpx.BaseTransport | None = None
    ) -> AtlasRefresh:
        from chaldea_ai.infrastructure.atlas_export_media import refresh_media

        try:
            with (
                self._exclusive(),
                httpx.Client(
                    headers={"User-Agent": "CHALDE.AI", "Accept": "application/json"},
                    timeout=httpx.Timeout(60, connect=10),
                    follow_redirects=False,
                    transport=transport,
                ) as client,
            ):
                current = self._local()
                revision = self._revision(client)
                if current and current[1].provider_timestamp > revision.timestamp:
                    raise Conflict("Atlas reported a revision older than the installed one.")
                changed = current is None or (
                    current[1].revision,
                    current[1].provider_timestamp,
                ) != (revision.hash, revision.timestamp)
                if changed:
                    folder, records = self._install(client, revision, current)
                elif current is not None:
                    folder = current[0]
                    records = None
                else:
                    raise AssertionError("The initial Atlas refresh must install a snapshot.")
                self._update_gallery(folder, revision, records)
                refresh_media(
                    self.root, folder, revision.timestamp, client if download_media else None
                )
                return AtlasRefresh(
                    outcome="updated" if changed else "current", status=self.status()
                )
        except (httpx.HTTPError, ijson.JSONError, KeyError, ValueError) as exc:
            raise ApplicationError("Atlas refresh failed. Check the source and retry.") from exc
