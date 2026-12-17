"""Same-origin exhibition API. The Studio origin and storage stay server-side."""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from chaldea_ai.application.contracts import NotFound
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.essence_catalog import EssenceCatalog
from chaldea_ai.infrastructure.exhibition_manifest import StudioID
from chaldea_ai.infrastructure.private_exhibition import (
    DeliveryUnavailable,
    ExhibitionScene,
    PrivateExhibition,
    Unassigned,
)


async def _disconnected(request: Request) -> None:
    while not await request.is_disconnected():
        await asyncio.sleep(0.15)


def exhibition_routes(api: APIRouter, provider: PrivateExhibition, catalog: EssenceCatalog) -> None:
    def playable() -> set[str]:
        try:
            _, records = catalog.read()
            return {
                str(identity)
                for identity, record in records.items()
                if record.card.category != "experience"
            }
        except NotFound:
            return set()

    @api.get("/private-art/status")
    async def status() -> dict[str, Any]:
        return await provider.status(playable)

    @api.post("/private-art/refresh")
    async def refresh() -> dict[str, Any]:
        await provider.refresh(force=True)
        return await provider.status(playable)

    @api.post("/private-art/rollback")
    async def rollback() -> dict[str, Any]:
        if not await provider.rollback():
            raise HTTPException(409, "No previous valid exhibition index is available.")
        return await provider.status(playable)

    @api.get("/private-art/essences/{region}/{catalog_id}")
    async def resolve(
        region: Region,
        catalog_id: Annotated[int, Path(gt=0, le=9_999_999_999)],
        atlas_revision: Annotated[str | None, Query(pattern=r"^[a-f0-9]{6,64}$")] = None,
    ) -> ExhibitionScene | None:
        if not provider.config.enabled or region is not Region.NA:
            return None
        try:
            _, record = await run_in_threadpool(catalog.record, catalog_id, atlas_revision)
        except NotFound:
            return None
        if record.card.category == "experience":
            return None
        await provider.refresh()
        return provider.resolve(region.value, catalog_id)

    @api.get("/private-art/media/{revision}/{media_id}")
    async def derivative(revision: StudioID, media_id: StudioID, request: Request) -> Response:
        load = asyncio.create_task(provider.media(revision, media_id))
        disconnect = asyncio.create_task(_disconnected(request))
        try:
            completed, _ = await asyncio.wait(
                (load, disconnect), return_when=asyncio.FIRST_COMPLETED
            )
            if load not in completed:
                return Response(status_code=499)
            payload, cache = load.result()
        except Unassigned:
            return Response(status_code=404)
        except DeliveryUnavailable:
            return Response(status_code=502)
        finally:
            disconnect.cancel()
            if not load.done():
                load.cancel()
            await asyncio.gather(load, disconnect, return_exceptions=True)
        return Response(payload, media_type="image/webp", headers={"X-Exhibition-Cache": cache})
