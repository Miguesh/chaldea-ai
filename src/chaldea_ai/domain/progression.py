from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from math import sqrt

from chaldea_ai.domain.account import AppendState, OwnedServant
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import DomainError, Evidence, EvidenceStatus, require_aware


@dataclass(frozen=True, slots=True)
class Material:
    id: str
    quantity: int
    name: str | None = None

    def __post_init__(self) -> None:
        if not self.id.strip() or self.quantity < 1:
            raise DomainError("Material quantities must be positive and have an ID.")


@dataclass(frozen=True, slots=True)
class Upgrade:
    catalog_id: str
    track: str
    from_level: int
    costs: tuple[Material, ...]
    source: str

    def __post_init__(self) -> None:
        if self.from_level < 0 or not all(
            (self.catalog_id.strip(), self.track.strip(), self.source.strip())
        ):
            raise DomainError("Invalid upgrade transition or missing cost provenance.")
        if len({cost.id for cost in self.costs}) != len(self.costs):
            raise DomainError("Duplicate resource in an upgrade transition.")


class Objective(StrEnum):
    COMBAT_READY = "combat-ready"
    OPTIMIZED = "optimized"
    MAXIMUM_POTENTIAL = "maximum-potential"
    CUSTOM = "custom"


class ServantRole(StrEnum):
    WAVE_CLEAR = "wave-clear"
    SINGLE_TARGET = "single-target"
    SUPPORT = "support"
    SURVIVAL = "survival"


@dataclass(frozen=True, slots=True)
class DevelopmentFocus:
    role: ServantRole
    target_provenance: str

    def __post_init__(self) -> None:
        if not self.target_provenance.strip():
            raise DomainError(
                "A role-specific target requires evidence or a player-defined reason."
            )


@dataclass(frozen=True, slots=True)
class MaterialPlan:
    current: int | None
    target: int
    missing_from_levels: tuple[int, ...] = ()
    materials: tuple[Material, ...] | None = None
    sources: tuple[str, ...] = ()


def confirmed_progress(servant: OwnedServant, track: str) -> int | None:
    evidence: Evidence[int] | None
    if track == "level":
        evidence = servant.level
    elif track == "ascension":
        evidence = servant.ascension
    elif track.startswith("skill:") and track[6:]:
        skill = next((s for s in servant.active_skills if s.skill_id == track[6:]), None)
        evidence = skill.level if skill else None
    elif track.startswith("append:") and track[7:]:
        append = servant.append_progress(track[7:])
        if append.status != EvidenceStatus.CONFIRMED or append.value is None:
            return None
        return 0 if append.value.state == AppendState.LOCKED else append.value.level
    else:
        raise DomainError("Choose level, ascension, skill:ID or append:ID.")
    return (
        evidence.value
        if evidence is not None and evidence.status == EvidenceStatus.CONFIRMED
        else None
    )


def materials_for(
    current: int | None, target: int, track: str, catalog_id: str, upgrades: tuple[Upgrade, ...]
) -> MaterialPlan:
    if not 0 <= target <= 1000:
        raise DomainError("Choose an upgrade target between 0 and 1000.")
    if current is None:
        return MaterialPlan(current, target)
    rows = {
        row.from_level: row
        for row in upgrades
        if row.catalog_id == catalog_id and row.track == track
    }
    missing = tuple(level for level in range(current, target) if level not in rows)
    if missing:
        return MaterialPlan(current, target, missing)
    totals: Counter[str] = Counter()
    names: dict[str, str | None] = {}
    for level in range(current, target):
        totals.update({cost.id: cost.quantity for cost in rows[level].costs})
        names.update({cost.id: cost.name for cost in rows[level].costs})
    sources = tuple(dict.fromkeys(rows[level].source for level in range(current, target)))
    return MaterialPlan(
        current,
        target,
        materials=tuple(
            Material(key, amount, names[key]) for key, amount in sorted(totals.items())
        ),
        sources=sources,
    )


@dataclass(frozen=True, slots=True)
class DropSample:
    material_id: str
    runs: int
    runs_with_drop: int
    total_drops: int
    source: str
    region: Region | None = None
    collected_at: datetime | None = None
    independent_runs: bool | None = None

    def __post_init__(self) -> None:
        if (
            not self.material_id.strip()
            or not self.source.strip()
            or self.runs < 1
            or not 0 <= self.runs_with_drop <= self.runs
            or self.total_drops < self.runs_with_drop
            or (self.runs_with_drop == 0 and self.total_drops != 0)
        ):
            raise DomainError("Inconsistent drop observations.")
        if self.collected_at is not None:
            require_aware(self.collected_at)

    def hit_interval_95(self) -> tuple[float, float]:
        """Wilson interval for the chance of one or more drops in a run."""
        z = 1.959963984540054
        proportion = self.runs_with_drop / self.runs
        divisor = 1 + z * z / self.runs
        center = (proportion + z * z / (2 * self.runs)) / divisor
        margin = (
            z
            * sqrt((proportion * (1 - proportion) + z * z / (4 * self.runs)) / self.runs)
            / divisor
        )
        return max(0.0, center - margin), min(1.0, center + margin)


@dataclass(frozen=True, slots=True)
class FarmingQuest:
    id: str
    name: str
    ap: int
    drops: tuple[DropSample, ...]
    phase: int | None = None
    event_conditions: str | None = None

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.name.strip() or self.ap < 1:
            raise DomainError("A farming quest requires an ID, name, and positive AP cost.")
        if len({drop.material_id for drop in self.drops}) != len(self.drops):
            raise DomainError("A quest can have only one drop sample per material.")
        if self.phase is not None and self.phase < 1:
            raise DomainError("Quest phase must be positive when supplied.")


@dataclass(frozen=True, slots=True)
class FarmingEstimate:
    quest_id: str
    quest: str
    accessible: bool | None
    has_replay_scenario: bool
    ap: int
    mean_drops: float
    estimated_ap_per_item: float | None
    hit_interval_95: tuple[float, float] | None
    sample: DropSample
    secondary_materials: tuple[str, ...]
    hit_probability_estimate: float
    phase: int | None
    event_conditions: str | None
    interval_note: str
