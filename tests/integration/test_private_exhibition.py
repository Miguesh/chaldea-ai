import asyncio
import copy
import hashlib
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from chaldea_ai.infrastructure.exhibition_manifest import manifest_digest
from chaldea_ai.infrastructure.private_exhibition import (
    DeliveryUnavailable,
    ExhibitionConfig,
    PrivateExhibition,
    Unassigned,
)

WEBP = b"RIFF\x0c\x00\x00\x00WEBPtest exhibition"


def media_bytes(width: int) -> bytes:
    return WEBP + width.to_bytes(2, "little")


def asset(identity: str) -> dict[str, Any]:
    variants = []
    for width, height in ((320, 180), (1080, 608), (1536, 864)):
        media_id = str(uuid4())
        variants.append(
            {
                "media_id": media_id,
                "role": f"web-{width}",
                "width": width,
                "height": height,
                "mime": "image/webp",
                "bytes": len(media_bytes(width)),
                "sha256": hashlib.sha256(media_bytes(width)).hexdigest(),
                "availability": {
                    "local": True,
                    "private_remote_verified": True,
                    "published": False,
                },
                "url": f"/api/v1/consumers/chalde-ai/media/{media_id}",
            }
        )
    return {
        "asset_id": str(uuid4()),
        "assignment_id": str(uuid4()),
        "revision_id": str(uuid4()),
        "revision": 1,
        "purpose": "hero-background",
        "entity_id": identity,
        "region": "NA",
        "entity_type": "craft_essence",
        "edition": "exhibition-v1",
        "source_type": "generated",
        "official": False,
        "media": variants,
    }


def index(assets: list[dict[str, Any]], absent: tuple[str, ...] = ()) -> dict[str, Any]:
    raw = {
        "version": "1.1",
        "consumer_id": "chalde-ai",
        "edition": "exhibition-v1",
        "purpose": "hero-background",
        "delivery": "studio-private",
        "assets": assets,
        "coverage": {
            "region": "NA",
            "entity_type": "craft_essence",
            "unassigned": list(absent),
            "inventory_count": len(absent) + len(assets),
            "assigned_count": len(assets),
        },
    }
    return raw | {"digest": manifest_digest(raw)}


def test_index_replacement_revocation_rollback_and_restart(tmp_path: Path) -> None:
    first, unchanged = asset("100"), asset("200")
    source = index([first, unchanged])

    async def provider_api(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("craft-essence-environments"):
            return httpx.Response(200, json=source)
        return httpx.Response(
            200, headers={"Content-Type": "image/webp"}, content=media_bytes(1536)
        )

    async def run() -> None:
        nonlocal source
        transport = httpx.MockTransport(provider_api)
        console = PrivateExhibition(ExhibitionConfig(), tmp_path, transport=transport)
        await console.refresh()
        original = console.resolve("NA", 100)
        assert original and console.resolve("JP", 100) is None
        await console.media(original.revision_id, original.desktop_media)

        # Even a checksum-consistent partial index cannot remove a known identity by omission.
        source = index([unchanged])
        await console.refresh(force=True)
        assert console.resolve("NA", 100) == original
        assert (await console.status(lambda: {"100", "200"}))["health"] == "invalid"

        replacement = asset("100")
        source = index([replacement, unchanged])
        await console.refresh(force=True)
        promoted = console.resolve("NA", 100)
        assert promoted and promoted.revision_id != original.revision_id
        assert console.cache.usage() == 0
        with pytest.raises(Unassigned):
            await console.media(original.revision_id, original.desktop_media)
        assert await console.rollback()
        assert console.resolve("NA", 100) is None and console.resolve("NA", 200)
        restarted = PrivateExhibition(ExhibitionConfig(), tmp_path, transport=transport)
        assert restarted.resolve("NA", 100) is None and restarted.resolve("NA", 200)

        source = index([replacement], ("200",))
        await restarted.refresh(force=True)
        assert restarted.resolve("NA", 100) == promoted and restarted.resolve("NA", 200) is None
        assert await restarted.rollback()
        assert restarted.resolve("NA", 200) is None

    asyncio.run(run())


def test_media_coalescing_bounded_cache_and_timeout_fallback(tmp_path: Path) -> None:
    item = asset("100")
    seen: list[str] = []
    mode = "ok"

    async def provider_api(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "127.0.0.1" and "authorization" not in request.headers
        seen.append(request.url.path)
        if mode == "offline":
            raise httpx.ConnectError("Offline fixture", request=request)
        if request.url.path.endswith("craft-essence-environments"):
            return httpx.Response(200, json=index([item]))
        await asyncio.sleep(0.01)
        if mode == "timeout":
            raise httpx.ReadTimeout("Timed out fixture", request=request)
        if mode == "broken":
            return httpx.Response(200, headers={"Content-Type": "image/webp"}, content=b"bad")
        return httpx.Response(
            200, headers={"Content-Type": "image/webp"}, content=media_bytes(1536)
        )

    async def run() -> None:
        nonlocal mode
        console = PrivateExhibition(
            ExhibitionConfig(cache_bytes=len(media_bytes(1536))),
            tmp_path,
            transport=httpx.MockTransport(provider_api),
        )
        await asyncio.gather(*(console.refresh() for _ in range(5)))
        scene = console.resolve("NA", 100)
        assert scene
        data = await asyncio.gather(
            *(console.media(scene.revision_id, scene.desktop_media) for _ in range(5))
        )
        assert [result[1] for result in data].count("miss") == 1
        assert len(seen) == 2 and console.cache.usage() == len(media_bytes(1536))
        with pytest.raises(Unassigned):
            await console.media(scene.revision_id, str(uuid4()))
        assert len(seen) == 2
        mode = "offline"
        await console.refresh(force=True)
        assert (await console.status(lambda: {"100"}))["stale"]
        assert await console.media(scene.revision_id, scene.desktop_media) == (
            media_bytes(1536),
            "hit",
        )
        for failure_mode in ("offline", "timeout", "broken"):
            mode = failure_mode
            with pytest.raises(DeliveryUnavailable):
                await console.media(scene.revision_id, scene.mobile_media)

    asyncio.run(run())


def test_legacy_rejects_incomplete_or_unsafe_indexes(tmp_path: Path) -> None:
    first, second = asset("100"), asset("200")
    withdrawn = False
    source = [first]

    def provider_api(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/assets"):
            assert request.url.params["entity_id"] == "100"
            return httpx.Response(
                200, json={"consumer_id": "chalde-ai", "assets": [] if withdrawn else [first]}
            )
        return httpx.Response(
            200,
            json={
                "version": "1.0",
                "consumer_id": "chalde-ai",
                "edition": "exhibition-v1",
                "purpose": "hero-background",
                "delivery": "studio-private",
                "assets": source,
            },
        )

    async def run() -> None:
        nonlocal source, withdrawn
        console = PrivateExhibition(
            ExhibitionConfig(legacy_count=2), tmp_path, transport=httpx.MockTransport(provider_api)
        )
        await console.refresh()
        assert console.resolve("NA", 100) is None
        bad = copy.deepcopy(second)
        bad["media"][1]["url"] = "http://192.0.2.90/foreign"
        source = [first, bad]
        await console.refresh(force=True)
        assert console.resolve("NA", 100) is None
        source = [first, second]
        await console.refresh(force=True)
        assert console.resolve("NA", 100)
        source = [second]
        await console.refresh(force=True)
        assert console.resolve("NA", 100)
        withdrawn = True
        await console.refresh(force=True)
        assert console.resolve("NA", 100) is None and console.resolve("NA", 200)

    asyncio.run(run())
