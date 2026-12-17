"""Import reviewed timeline positions from a private Craft Essence recording."""

from collections import defaultdict
from collections.abc import Mapping
from hashlib import sha256
from io import BytesIO
from typing import Annotated
from uuid import UUID

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from chaldea_ai.application.account_vision import (
    ESSENCE_TIMELINE_PREFIX,
    VisionEntry,
    vision_copy_id,
)
from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.domain.account import Account
from chaldea_ai.domain.catalog import CatalogKind
from chaldea_ai.domain.vision import Candidate, Proposal, Screen, Sighting, Token

_Identity = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,9}$")]
_Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
_Position = Annotated[int, Field(ge=1, le=9999)]
_Level = Annotated[int, Field(ge=1, le=100)]
_Coordinate = Annotated[float, Field(ge=0, le=1)]
MAX_TIMELINE_CROP_BYTES = 512 * 1024


class TimelineCopy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    catalog_id: _Identity
    section: _Position
    row: _Position
    column: _Position
    frame_ms: Annotated[int, Field(ge=0)]
    bounds: tuple[_Coordinate, _Coordinate, _Coordinate, _Coordinate]
    level: _Level
    level_cap: _Level
    image_sha256: _Hash

    def position(self) -> str:
        return f"{self.section}/{self.row}/{self.column}"

    def crop(self, recording: str) -> str:
        return sha256(f"timeline/{recording}/{self.position()}".encode()).hexdigest()[:32]

    def proposal(self, recording: str, entry: VisionEntry) -> Proposal:
        if entry.essence_growth is None or not entry.essence_growth.agrees(
            self.level, self.level_cap, None
        ):
            raise ApplicationError(
                "The recorded level and cap do not agree with the pinned catalog."
            )
        x, y, width, height = self.bounds
        if width <= 0 or height <= 0 or x + width > 1.000001 or y + height > 1.000001:
            raise ApplicationError("Timeline evidence bounds are outside the recording frame.")
        values = {"level": self.level, "level_cap": self.level_cap}
        observation = Sighting(
            recording,
            self.frame_ms,
            self.row,
            self.column,
            Screen.ESSENCE,
            self.crop(recording),
            self.bounds,
            (Candidate(self.catalog_id, entry.entry.name, 0),),
            True,
            tuple(Token(name, str(value), value, reviewed=True) for name, value in values.items()),
        )
        return Proposal(
            f"{ESSENCE_TIMELINE_PREFIX}{recording}/{self.position()}",
            CatalogKind.CRAFT_ESSENCE,
            self.catalog_id,
            entry.entry.name,
            (observation,),
            True,
            values,
        )


class TimelineSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    recording: _Hash
    prior_counts: dict[_Identity, Annotated[int, Field(ge=0)]]
    copies: Annotated[tuple[TimelineCopy, ...], Field(min_length=1, max_length=400)]

    def proposals(
        self,
        catalog: Mapping[tuple[CatalogKind, str], VisionEntry],
        duration_ms: int,
    ) -> tuple[Proposal, ...]:
        positions = {row.position() for row in self.copies}
        frame_cells = {(row.frame_ms, row.bounds) for row in self.copies}
        if (
            len(positions) != len(self.copies)
            or len(frame_cells) != len(self.copies)
            or self.prior_counts.keys() != {row.catalog_id for row in self.copies}
        ):
            raise ApplicationError(
                "Review unique timeline positions and their existing copy counts."
            )
        rows = []
        for copy in self.copies:
            entry = catalog.get((CatalogKind.CRAFT_ESSENCE, copy.catalog_id))
            if entry is None or copy.frame_ms >= duration_ms:
                raise ApplicationError("Timeline entry is outside its recording or pinned catalog.")
            rows.append(copy.proposal(self.recording, entry))
        return tuple(rows)


class TimelineReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    submission: TimelineSubmission
    baseline: dict[str, tuple[UUID, ...]]

    @staticmethod
    def owned(account: Account, identities: Mapping[str, object]) -> dict[str, tuple[UUID, ...]]:
        copies: dict[str, list[UUID]] = defaultdict(list)
        for copy in account.craft_essences:
            if (
                copy.reference.region == account.profile.region
                and copy.reference.catalog_id in identities
            ):
                copies[copy.reference.catalog_id].append(copy.id)
        return {key: tuple(sorted(copies[key])) for key in identities}

    def available(
        self,
        account: Account,
        catalog: Mapping[tuple[CatalogKind, str], VisionEntry],
        rows: tuple[Proposal, ...],
    ) -> tuple[Proposal, ...]:
        imported: dict[str, set[UUID]] = defaultdict(set)
        for row in rows:
            entry = catalog[row.kind, row.catalog_id]
            imported[row.catalog_id].add(
                vision_copy_id(account.profile.id, entry.entry.reference, row.id)
            )
        groups = self.owned(account, self.baseline)
        valid = {
            key for key in groups if set(groups[key]) - imported[key] == set(self.baseline[key])
        }
        return tuple(row for row in rows if row.catalog_id in valid)


def verify_timeline_crop(payload: bytes, expected: str) -> None:
    if not 1 <= len(payload) <= MAX_TIMELINE_CROP_BYTES or sha256(payload).hexdigest() != expected:
        raise ApplicationError("Timeline crop bytes do not match the reviewed evidence.")
    try:
        with Image.open(BytesIO(payload)) as image:
            if image.format != "PNG" or not all(16 <= side <= 1024 for side in image.size):
                raise ApplicationError("Use a bounded PNG crop from the reviewed frame.")
            image.verify()
    except OSError as exc:
        raise ApplicationError("The timeline crop could not be verified.") from exc
