"""Schema and source identities for locally installed Atlas quest evidence."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from chaldea_ai.domain.game_data import SourceEvidence

type Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{6,64}$")]
type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type EncounterHash = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]


class EnemyRecord(BaseModel):
    slot: int
    id: int
    name: str
    label: str
    class_name: str
    hp: int
    atk: int
    charges: int
    ai: int
    breaks: tuple[int, ...]
    initial: bool | None
    passives: tuple[int, ...]
    attribute: str
    traits: tuple[int, ...]
    np_rate: int


class WaveRecord(BaseModel):
    number: int
    field_ai: tuple[int, ...]
    calls: tuple[int, ...]
    enemies: tuple[EnemyRecord, ...]


class PhaseRecord(BaseModel):
    quest: int = Field(gt=0)
    phase: int = Field(gt=0)
    digest: Digest
    enemy_hash: EncounterHash | None
    wave_data: tuple[WaveRecord, ...]
    restriction_codes: tuple[str, ...]


class Provider(BaseModel):
    hash: Revision
    timestamp: int = Field(gt=0)


class ClassTable(BaseModel):
    digest: Digest
    revision: Revision
    outgoing: dict[str, dict[str, int]]

    def source(self) -> SourceEvidence:
        return SourceEvidence(
            "base-class-relations",
            "https://api.atlasacademy.io/export/NA/NiceClassRelation.json",
            self.digest,
            self.revision,
        )


class Manifest(BaseModel):
    version: Literal[1] = 1
    region: Literal["NA"]
    provider: Provider
    phases: tuple[PhaseRecord, ...]
    class_table: ClassTable

    def record(self, quest: int, phase: int) -> PhaseRecord | None:
        return next((row for row in self.phases if (row.quest, row.phase) == (quest, phase)), None)


def source(record: PhaseRecord, provider: Provider) -> SourceEvidence:
    path = f"https://api.atlasacademy.io/nice/NA/quest/{record.quest}/{record.phase}"
    return SourceEvidence(
        "phase-structure",
        f"{path}?hash={record.enemy_hash}" if record.enemy_hash else path,
        record.digest,
        provider.hash,
    )
