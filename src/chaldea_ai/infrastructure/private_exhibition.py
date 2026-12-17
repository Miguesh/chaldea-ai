"""Resolve private environments and cache only the derivatives requested by this console."""

import asyncio
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import TypeAdapter

from chaldea_ai.infrastructure.exhibition_manifest import (
    MAX_DERIVATIVE_BYTES,
    MAX_IDENTITIES,
    Assignment,
    Derivative,
    Manifest,
    Slug,
    manifest_digest,
)

_MAX_INDEX_BYTES = 8 * 1024 * 1024
_SNAPSHOT_FORMAT = 1
_CACHE_FILE = re.compile(r"[0-9a-f-]{36}--[0-9a-f]{64}\.webp")
Health = Literal["disabled", "unchecked", "ready", "unavailable", "invalid", "storage-error"]


@dataclass(frozen=True, slots=True)
class ExhibitionConfig:
    origin: str = "http://127.0.0.1:8766"
    consumer: str = "chalde-ai"
    edition: str = "exhibition-v1"
    enabled: bool = True
    refresh_seconds: int = 300
    stale_seconds: int = 86400
    cache_bytes: int = 256 * 1024 * 1024
    legacy_count: int = 0
    allow_local: bool = False

    def __post_init__(self) -> None:
        parsed = urlsplit(self.origin)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
            or parsed.port is None
        ):
            raise ValueError(
                "Art Studio artwork requires an explicit loopback HTTP origin and port"
            )
        host = "[::1]" if parsed.hostname == "::1" else "127.0.0.1"
        object.__setattr__(self, "origin", f"http://{host}:{parsed.port}")
        for value in (self.consumer, self.edition):
            TypeAdapter(Slug).validate_python(value)
        if not (
            10 <= self.refresh_seconds <= self.stale_seconds
            and 0 <= self.cache_bytes <= 2**31
            and 0 <= self.legacy_count <= MAX_IDENTITIES
        ):
            raise ValueError("Invalid private exhibition refresh interval or cache budget")

    @classmethod
    def from_environment(cls) -> "ExhibitionConfig":
        return cls(
            origin=os.getenv("CHALDEA_ART_STUDIO_URL", "http://127.0.0.1:8766"),
            consumer=os.getenv("CHALDEA_ART_CONSUMER", "chalde-ai"),
            edition=os.getenv("CHALDEA_ART_EDITION", "exhibition-v1"),
            enabled=os.getenv("CHALDEA_ART_ENABLED", "1") == "1",
            refresh_seconds=int(os.getenv("CHALDEA_ART_REFRESH_SECONDS", "300")),
            stale_seconds=int(os.getenv("CHALDEA_ART_STALE_SECONDS", "86400")),
            cache_bytes=int(os.getenv("CHALDEA_ART_CACHE_MB", "256")) * 2**20,
            legacy_count=int(os.getenv("CHALDEA_ART_LEGACY_COUNT", "0")),
            allow_local=os.getenv("CHALDEA_ART_ALLOW_LOCAL", "0") == "1",
        )


class DeliveryUnavailable(Exception):
    pass


class Unassigned(Exception):
    pass


async def _download(
    origin: str,
    route: str,
    mime: str,
    limit: int,
    *,
    exact: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    try:
        async with (
            asyncio.timeout(4),
            httpx.AsyncClient(
                base_url=origin,
                timeout=httpx.Timeout(2.5, connect=0.6),
                trust_env=False,
                follow_redirects=False,
                transport=transport,
            ) as client,
        ):
            for attempt in range(2):
                try:
                    async with client.stream(
                        "GET", route, headers={"Accept-Encoding": "identity"}
                    ) as response:
                        if response.status_code in {404, 410} and exact is not None:
                            raise Unassigned
                        response.raise_for_status()
                        if (
                            response.headers.get("content-type", "").partition(";")[0] != mime
                            or response.headers.get("content-encoding", "identity") != "identity"
                        ):
                            raise ValueError("Unexpected private provider content type or encoding")
                        length = response.headers.get("content-length")
                        if length is not None and (
                            not length.isascii()
                            or not length.isdecimal()
                            or len(length) > 9
                            or int(length) > limit
                            or (exact is not None and int(length) != exact)
                        ):
                            raise ValueError("Unexpected private provider length")
                        data = bytearray()
                        async for chunk in response.aiter_bytes(64 * 1024):
                            if len(data) + len(chunk) > limit:
                                raise ValueError("Private provider payload exceeds limit")
                            data.extend(chunk)
                        if exact is not None and len(data) != exact:
                            raise ValueError("Private provider payload size does not match")
                        return bytes(data)
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    if attempt:
                        raise
    except (TimeoutError, httpx.HTTPError) as exc:
        raise DeliveryUnavailable from exc
    raise DeliveryUnavailable


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            pending = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        pending.replace(path)
    finally:
        if pending:
            pending.unlink(missing_ok=True)


def _verified(payload: bytes, media: Derivative) -> bool:
    return (
        len(payload) == media.bytes
        and payload[:4] == b"RIFF"
        and payload[8:12] == b"WEBP"
        and hashlib.sha256(payload).hexdigest() == media.sha256
    )


class DerivativeCache:
    def __init__(self, folder: Path, budget: int) -> None:
        self.folder = folder
        self.budget = budget
        self._lock = Lock()

    def _files(self) -> list[tuple[float, int, Path]]:
        if not self.folder.is_dir():
            return []
        files = []
        for path in self.folder.iterdir():
            if _CACHE_FILE.fullmatch(path.name) and not path.is_symlink():
                try:
                    info = path.stat()
                    files.append((info.st_mtime, info.st_size, path))
                except FileNotFoundError:
                    continue
        return files

    def usage(self) -> int:
        with self._lock:
            return sum(size for _, size, _ in self._files())

    def read(self, key: str, media: Derivative) -> bytes | None:
        path = self.folder / key
        with self._lock:
            try:
                if not self.budget or path.is_symlink():
                    return None
                with path.open("rb") as handle:
                    payload = handle.read(media.bytes + 1)
                if _verified(payload, media):
                    os.utime(path, None)
                    return payload
                path.unlink(missing_ok=True)
            except OSError:
                return None
        return None

    def put(self, key: str, data: bytes) -> None:
        if len(data) > self.budget:
            return
        with self._lock:
            files = self._files()
            total = sum(size for _, size, _ in files) + len(data)
            for _, size, path in sorted(files):
                if total <= self.budget:
                    break
                path.unlink(missing_ok=True)
                total -= size
            _atomic_write(self.folder / key, data)

    def reconcile(self, authorized: set[str]) -> None:
        with self._lock:
            files = self._files()
            total = sum(size for _, size, _ in files)
            for _, size, path in sorted(files):
                if path.name not in authorized or total > self.budget:
                    path.unlink(missing_ok=True)
                    total -= size


@dataclass(frozen=True, slots=True)
class Snapshot:
    raw: dict[str, Any]
    manifest: Manifest

    @property
    def identities(self) -> set[str]:
        return {asset.entity_id for asset in self.manifest.assets} | set(
            self.manifest.coverage.unassigned
        )


@dataclass(frozen=True, slots=True)
class ExhibitionScene:
    revision_id: str
    edition: str
    desktop_media: str
    mobile_media: str


class PrivateExhibition:
    def __init__(
        self,
        config: ExhibitionConfig,
        root: Path,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self.snapshot_path = root / "index.json"
        self.cache = DerivativeCache(root / "derivatives", config.cache_bytes)
        self._transport = transport
        self._current: Snapshot | None = None
        self._previous: Snapshot | None = None
        self._confirmed: datetime | None = None
        self._rolled_back = False
        self._health: Health = "unchecked" if config.enabled else "disabled"
        self._next = 0.0
        self._refresh = asyncio.Lock()
        self._media_locks = tuple(asyncio.Lock() for _ in range(64))
        self._upstream_slots = asyncio.Semaphore(6)
        self._scenes: dict[str, Assignment] = {}
        self._media: dict[tuple[str, str], Derivative] = {}
        if config.enabled:
            self._load()

    def _snapshot(self, raw: dict[str, Any]) -> Snapshot:
        return Snapshot(
            raw,
            Manifest.validate_index(
                raw, self.config.consumer, self.config.edition, allow_local=self.config.allow_local
            ),
        )

    def _load(self) -> None:
        try:
            with self.snapshot_path.open("rb") as handle:
                raw = json.loads(handle.read(2 * _MAX_INDEX_BYTES + 4096))
            if raw["format"] != _SNAPSHOT_FORMAT or raw["origin"] != self.config.origin:
                return
            current = self._snapshot(raw["current"])
            previous = self._snapshot(raw["previous"]) if raw["previous"] is not None else None
            confirmed = datetime.fromisoformat(raw["confirmed"])
            if (
                confirmed.tzinfo is None
                or confirmed > datetime.now(UTC)
                or type(raw["rollback"]) is not bool
            ):
                raise ValueError("Invalid private index timestamp or state")
            self._activate(current, previous, confirmed, raw["rollback"] and previous is not None)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            self._health = "invalid"

    def _activate(
        self, current: Snapshot, previous: Snapshot | None, confirmed: datetime, rollback: bool
    ) -> None:
        self._current, self._previous, self._confirmed, self._rolled_back = (
            current,
            previous,
            confirmed,
            rollback,
        )
        active = {item.entity_id: item for item in current.manifest.assets}
        if rollback and previous is not None:
            # A previous layout can only reselect revisions and media still authorized today.
            active = {
                item.entity_id: item
                for item in previous.manifest.assets
                if (latest := active.get(item.entity_id)) is not None
                and (latest.asset_id, latest.revision_id, latest.media)
                == (item.asset_id, item.revision_id, item.media)
            }
        self._scenes = active
        self._media = {
            (item.revision_id, media.media_id): media
            for item in active.values()
            for media in item.media
        }

    async def _save(
        self,
        current: Snapshot,
        previous: Snapshot | None,
        confirmed: datetime,
        rollback: bool,
    ) -> None:
        payload = json.dumps(
            {
                "format": _SNAPSHOT_FORMAT,
                "origin": self.config.origin,
                "current": current.raw,
                "previous": previous.raw if previous else None,
                "confirmed": confirmed.isoformat(),
                "rollback": rollback,
            },
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode()
        await asyncio.to_thread(_atomic_write, self.snapshot_path, payload)
        self._activate(current, previous, confirmed, rollback)

    async def _index_json(self, route: str) -> dict[str, Any]:
        data = await _download(
            self.config.origin,
            route,
            "application/json",
            _MAX_INDEX_BYTES,
            transport=self._transport,
        )
        raw = json.loads(data)
        if not isinstance(raw, dict):
            raise ValueError("Invalid private exhibition index object")
        return raw

    async def _legacy_index(self, raw: dict[str, Any], consumer_path: str) -> dict[str, Any]:
        """Build a verified index when the running Studio still serves the original 1.0 contract."""
        assets = raw.get("assets")
        if (
            not isinstance(assets, list)
            or not self.config.legacy_count
            or len(assets) > MAX_IDENTITIES
        ):
            raise ValueError("Legacy private index is disabled or malformed")
        for item in assets:
            for media in item["media"]:
                media["media_id"] = media["url"].rsplit("/", 1)[-1]
                media["role"] = f"web-{media['width']}"
        identities = {item["entity_id"] for item in assets}
        if self._current is None and len(identities) != self.config.legacy_count:
            raise ValueError("Legacy private index does not cover the configured initial campaign")
        absent = self._current.identities - identities if self._current else set()
        previously_absent = (
            set(self._current.manifest.coverage.unassigned) if self._current else set()
        )
        omitted = sorted(absent - previously_absent)
        if len(omitted) > 8:
            raise ValueError("Use the authoritative Studio 1.1 index for bulk removals")
        for identity in omitted:
            entry = await self._index_json(
                f"{consumer_path}/assets?entity_type=craft_essence&entity_id={identity}"
                f"&region=NA&purpose=hero-background&edition={self.config.edition}"
            )
            if entry.get("consumer_id") != self.config.consumer or entry.get("assets") != []:
                raise ValueError("Legacy private index omitted an assigned identity")
        raw.update(
            version="1.1",
            source_version="1.0",
            coverage={
                "region": "NA",
                "entity_type": "craft_essence",
                "inventory_count": len(identities | absent),
                "assigned_count": len(identities),
                "unassigned": sorted(absent),
            },
        )
        raw["digest"] = manifest_digest(raw)
        return raw

    async def refresh(self, *, force: bool = False) -> None:
        if not self.config.enabled or (not force and monotonic() < self._next):
            return
        async with self._refresh:
            if not force and monotonic() < self._next:
                return
            consumer_path = f"/api/v1/consumers/{self.config.consumer}"
            try:
                async with asyncio.timeout(8):
                    raw = await self._index_json(
                        f"{consumer_path}/craft-essence-environments?index=true"
                    )
                    if raw.get("version") == "1.0":
                        raw = await self._legacy_index(raw, consumer_path)
                    new = self._snapshot(raw)
                if self._current is not None and not self._current.identities <= new.identities:
                    raise ValueError("The index omitted identities without declaring their removal")
            except (DeliveryUnavailable, TimeoutError):
                self._health = "unavailable"
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                self._health = "invalid"
            else:
                different = (
                    self._current is not None
                    and new.manifest.digest != self._current.manifest.digest
                )
                rollback = self._rolled_back and not force
                previous = self._current if different and not rollback else self._previous
                try:
                    await self._save(new, previous, datetime.now(UTC), rollback)
                    self._health = "ready"
                except OSError:
                    # Honor verified removals immediately even if local persistence is unavailable.
                    self._activate(new, previous, datetime.now(UTC), rollback)
                    self._health = "storage-error"
                try:
                    await asyncio.to_thread(
                        self.cache.reconcile,
                        {
                            self._key(item.revision_id, media)
                            for item in new.manifest.assets
                            for media in item.media
                        },
                    )
                except OSError:
                    self._health = "storage-error"
            wait = self.config.refresh_seconds if self._health == "ready" else 15
            self._next = monotonic() + wait

    async def rollback(self) -> bool:
        async with self._refresh:
            if not self._current or not self._previous or not self._confirmed:
                return False
            await self._save(self._current, self._previous, self._confirmed, True)
            return True

    def _usable(self) -> bool:
        return bool(
            self._confirmed
            and (datetime.now(UTC) - self._confirmed).total_seconds() <= self.config.stale_seconds
        )

    def resolve(self, region: str, catalog_id: int) -> ExhibitionScene | None:
        if region != "NA" or not self._usable() or not (item := self._scenes.get(str(catalog_id))):
            return None
        variants = {media.width: media.media_id for media in item.media}
        return ExhibitionScene(item.revision_id, item.edition, variants[1536], variants[1080])

    @staticmethod
    def _key(revision: str, media: Derivative) -> str:
        return f"{revision}--{media.sha256}.webp"

    async def media(self, revision: str, media_id: str) -> tuple[bytes, str]:
        await self.refresh()
        reference = (revision, media_id)
        async with self._media_locks[hash(reference) % len(self._media_locks)]:
            media = self._media.get(reference) if self._usable() else None
            if media is None or media.width == 320:
                raise Unassigned
            key = self._key(revision, media)
            async with self._upstream_slots:
                payload = await asyncio.to_thread(self.cache.read, key, media)
                cache = "hit" if payload is not None else "miss"
                if payload is None:
                    route = f"/api/v1/consumers/{self.config.consumer}/media/{media_id}"
                    try:
                        payload = await _download(
                            self.config.origin,
                            route,
                            media.mime,
                            MAX_DERIVATIVE_BYTES,
                            exact=media.bytes,
                            transport=self._transport,
                        )
                    except ValueError as exc:
                        raise DeliveryUnavailable from exc
                    if not _verified(payload, media):
                        raise DeliveryUnavailable
                    if self._media.get(reference) == media:
                        with suppress(OSError):
                            await asyncio.to_thread(self.cache.put, key, payload)
            if not self._usable() or self._media.get(reference) != media:
                raise Unassigned
            return payload, cache

    async def status(self, playable: Callable[[], set[str]]) -> dict[str, Any]:
        displayed = self._previous if self._rolled_back else self._current
        playable_ids = await asyncio.to_thread(playable)
        matched = len(playable_ids & self._scenes.keys())
        try:
            usage = await asyncio.to_thread(self.cache.usage)
        except OSError:
            usage = None
        return {
            "enabled": self.config.enabled,
            "health": self._health,
            "edition": self.config.edition,
            "last_success": self._confirmed,
            "stale": bool(self._current and (not self._usable() or self._health != "ready")),
            "version": displayed.manifest.source_version if displayed else None,
            "digest": displayed.manifest.digest if displayed else None,
            "authority_digest": self._current.manifest.digest if self._current else None,
            "assigned": len(self._scenes),
            "matched": matched,
            "unresolved": len(self._scenes) - matched,
            "unassigned": len(self._current.manifest.coverage.unassigned)
            if self._current
            else None,
            "can_rollback": self._previous is not None and not self._rolled_back,
            "rolled_back": self._rolled_back,
            "cache_bytes": usage,
            "cache_budget_bytes": self.config.cache_bytes,
        }
