import json
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from chaldea_ai.application.contracts import CatalogRelease
from chaldea_ai.application.guidance import GuidanceRequest
from chaldea_ai.application.planning import PlanningData, RankingObjective
from chaldea_ai.application.verified_planning import VerifiedScenario
from chaldea_ai.domain.account import Account, EssenceStat, ServantStat, SpoilerPreference
from chaldea_ai.domain.catalog import CatalogEntry, CatalogSnapshot, Region
from chaldea_ai.domain.progression import DevelopmentFocus, Objective
from chaldea_ai.infrastructure.planning_data import decode_verified_scenario


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NewAccount(Input):
    name: str = Field(min_length=1, max_length=100)
    region: Region
    spoilers: SpoilerPreference = SpoilerPreference.HIDE


class EditAccount(Input):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    story: str | None = Field(default=None, max_length=240)
    team_cost: StrictInt | None = None
    spoilers: SpoilerPreference | None = None
    preferences: tuple[str, ...] | None = Field(default=None, max_length=30)
    objectives: tuple[str, ...] | None = Field(default=None, max_length=30)


class NewOwned(Input):
    catalog_id: str = Field(min_length=1, max_length=120)
    snapshot_id: str = Field(min_length=1, max_length=160)
    level: StrictInt | None = None


class EditServant(Input):
    stats: dict[ServantStat, StrictInt]
    expected_updated_at: datetime | None = None


class EditEssence(Input):
    stats: dict[EssenceStat, StrictInt]
    expected_updated_at: datetime | None = None


class EditSkill(Input):
    skill_id: str = Field(min_length=1, max_length=96)
    kind: Literal["active", "append"]
    level: StrictInt | None = None
    expected_updated_at: datetime | None = None


class ScoreInput(Input):
    class_id: str = Field(min_length=1, max_length=64)
    effect_id: str = Field(min_length=1, max_length=96)
    unit: str = Field(min_length=1, max_length=40)
    value: str | None = Field(default=None, max_length=40)


class DevelopmentInput(Input):
    servant_id: UUID
    track: str = Field(min_length=1, max_length=120)
    target: StrictInt = Field(ge=0, le=1000)
    objective: Objective = Objective.CUSTOM
    focus: DevelopmentFocus | None = None
    fetch_atlas: bool = False


class OperationInput(Input):
    objective: RankingObjective = RankingObjective.MINIMUM_ACTIONS
    top: StrictInt = Field(default=5, ge=1, le=10)


class VerifiedOperationInput(OperationInput):
    scenario: VerifiedScenario

    @field_validator("scenario", mode="before")
    @classmethod
    def validate_scenario(cls, value: object) -> VerifiedScenario:
        if isinstance(value, VerifiedScenario):
            return value
        return decode_verified_scenario(json.dumps(value).encode())


class AdviceInput(Input):
    objective: GuidanceRequest
    planning: PlanningData | None = None
    use_demo: bool = False


class CatalogPage(BaseModel):
    items: tuple[CatalogEntry, ...]
    total: int


class AccountDetail(BaseModel):
    account: Account
    catalog: tuple[CatalogRelease, ...]
    pending_scan_count: int


class SystemStatus(BaseModel):
    version: str
    database: Literal["ready", "uninitialized", "upgrade-required", "unavailable"]
    schema_version: int | None
    expected_schema_version: int
    snapshots: tuple[CatalogSnapshot, ...]
    capabilities: tuple[str, ...]
