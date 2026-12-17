"""Typed contract for the complete, loopback-only Art Studio exhibition index."""

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
CatalogID = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,9}$")]
StudioID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
MAX_DERIVATIVE_BYTES = 2 * 1024 * 1024
MAX_IDENTITIES = 4000


def manifest_digest(raw: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(
            {key: value for key, value in raw.items() if key != "digest"},
            sort_keys=True,
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


class ContractModel(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)


class Availability(ContractModel):
    local: bool
    private_remote_verified: bool
    published: Literal[False]


class Derivative(ContractModel):
    media_id: StudioID
    role: Literal["web-320", "web-1080", "web-1536"]
    width: Literal[320, 1080, 1536]
    height: Literal[180, 608, 864]
    mime: Literal["image/webp"]
    bytes: Annotated[int, Field(gt=12, le=MAX_DERIVATIVE_BYTES)]
    sha256: Digest
    availability: Availability
    url: str


class Assignment(ContractModel):
    assignment_id: StudioID
    asset_id: StudioID
    revision_id: StudioID
    revision: Annotated[int, Field(ge=1)]
    entity_id: CatalogID
    region: Literal["NA"]
    entity_type: Literal["craft_essence"]
    purpose: Literal["hero-background"]
    edition: Slug
    source_type: Literal["generated"]
    official: Literal[False]
    media: Annotated[list[Derivative], Field(min_length=3, max_length=3)]


class Coverage(ContractModel):
    region: Literal["NA"]
    entity_type: Literal["craft_essence"]
    inventory_count: Annotated[int, Field(ge=0, le=MAX_IDENTITIES)]
    assigned_count: Annotated[int, Field(ge=0, le=MAX_IDENTITIES)]
    unassigned: Annotated[list[CatalogID], Field(max_length=MAX_IDENTITIES)]


class Manifest(ContractModel):
    version: Literal["1.1"]
    consumer_id: Slug
    edition: Slug
    purpose: Literal["hero-background"]
    delivery: Literal["studio-private"]
    coverage: Coverage
    digest: Digest
    assets: Annotated[list[Assignment], Field(max_length=MAX_IDENTITIES)]
    source_version: Literal["1.0", "1.1"] = "1.1"

    @classmethod
    def validate_index(
        cls, raw: Any, consumer: str, edition: str, *, allow_local: bool = False
    ) -> "Manifest":
        index = cls.model_validate(raw)
        if (index.consumer_id, index.edition) != (consumer, edition):
            raise ValueError("Private exhibition scope does not match configuration")
        if manifest_digest(raw) != index.digest:
            raise ValueError("Private exhibition index digest does not match")
        assigned = {item.entity_id for item in index.assets}
        absent = set(index.coverage.unassigned)
        if (
            len(assigned) != len(index.assets)
            or len(assigned) != index.coverage.assigned_count
            or len(absent) != len(index.coverage.unassigned)
            or assigned & absent
            or len(assigned | absent) != index.coverage.inventory_count
        ):
            raise ValueError("Private exhibition index has incomplete or duplicate coverage")
        for attribute in ("assignment_id", "revision_id", "asset_id"):
            if len({getattr(item, attribute) for item in index.assets}) != len(assigned):
                raise ValueError("Private exhibition index reuses an identity reference")
        media_ids: set[str] = set()
        for item in index.assets:
            if item.edition != edition or {media.width for media in item.media} != {
                320,
                1080,
                1536,
            }:
                raise ValueError("Private exhibition assignment has invalid edition or variants")
            for media in item.media:
                if not media.availability.private_remote_verified and not (
                    allow_local and media.availability.local
                ):
                    raise ValueError(
                        "Private exhibition media is unavailable in the configured storage"
                    )
                if (
                    media.role != f"web-{media.width}"
                    or media.height != (media.width * 9 + 8) // 16
                    or media.url != f"/api/v1/consumers/{consumer}/media/{media.media_id}"
                    or media.media_id in media_ids
                ):
                    raise ValueError("Private exhibition index has an invalid media reference")
                media_ids.add(media.media_id)
        return index
