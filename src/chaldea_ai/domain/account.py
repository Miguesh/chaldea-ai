from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from chaldea_ai.domain.catalog import CatalogKind, CatalogReference, Region
from chaldea_ai.domain.evidence import DomainError, Evidence, EvidenceStatus, require_aware
from chaldea_ai.domain.story import ChapterProgress


def _at_least(value: Evidence[int], minimum: int) -> None:
    if value.value is not None and (type(value.value) is not int or value.value < minimum):
        raise DomainError(f"Expected an integer of at least {minimum}.")


def _edit_stat[K](
    stats: Mapping[K, int],
    key: K,
    current: Evidence[int],
    at: datetime,
) -> Evidence[int]:
    return Evidence.confirmed(stats[key], at) if key in stats else current


def _check_level(level: Evidence[int], cap: Evidence[int]) -> None:
    _at_least(level, 1)
    _at_least(cap, 1)
    if level.value is not None and cap.value is not None and level.value > cap.value:
        raise DomainError("Level cannot exceed the unlocked cap.")


def _unique(keys: Iterable[object], label: str) -> None:
    values = tuple(keys)
    if len(values) != len(set(values)):
        raise DomainError(f"Duplicate {label} identifiers.")


class SpoilerPreference(StrEnum):
    HIDE = "hide"
    SHOW = "show"


class AppendState(StrEnum):
    LOCKED = "locked"
    UNLOCKED = "unlocked"


class ServantStat(StrEnum):
    LEVEL = "level"
    LEVEL_CAP = "level_cap"
    ASCENSION = "ascension"
    NP_LEVEL = "np_level"
    ATK = "atk"
    HP = "hp"
    FOU_ATK = "fou_atk"
    FOU_HP = "fou_hp"
    BOND = "bond"


class EssenceStat(StrEnum):
    LEVEL = "level"
    LEVEL_CAP = "level_cap"
    LIMIT_BREAK = "limit_break"
    ATK = "atk"
    HP = "hp"


@dataclass(frozen=True, slots=True)
class AppendProgress:
    state: AppendState
    level: int | None = None

    def __post_init__(self) -> None:
        if self.state == AppendState.LOCKED and self.level is not None:
            raise DomainError("A locked Append Skill has no level.")
        if self.state == AppendState.UNLOCKED and (type(self.level) is not int or self.level < 1):
            raise DomainError("An unlocked Append Skill requires a positive level.")


@dataclass(frozen=True, slots=True)
class ActiveSkill:
    skill_id: str
    level: Evidence[int] = field(default_factory=Evidence)

    def __post_init__(self) -> None:
        if not self.skill_id.strip():
            raise DomainError("Skill identifiers cannot be blank.")
        _at_least(self.level, 1)


@dataclass(frozen=True, slots=True)
class AppendSkill:
    skill_id: str
    progress: Evidence[AppendProgress] = field(default_factory=Evidence)

    def __post_init__(self) -> None:
        if not self.skill_id.strip():
            raise DomainError("Skill identifiers cannot be blank.")


@dataclass(frozen=True, slots=True)
class Strengthening:
    strengthening_id: str
    completed: Evidence[bool] = field(default_factory=Evidence)

    def __post_init__(self) -> None:
        if not self.strengthening_id.strip():
            raise DomainError("Strengthening identifiers cannot be blank.")


@dataclass(frozen=True, slots=True)
class ClassScoreEffect:
    effect_id: str
    unit: str
    magnitude: Evidence[Decimal] = field(default_factory=Evidence)

    def __post_init__(self) -> None:
        if not self.effect_id.strip() or not self.unit.strip():
            raise DomainError("A Class Score effect requires an identifier and unit.")
        if self.magnitude.value is not None and not self.magnitude.value.is_finite():
            raise DomainError("A Class Score magnitude must be finite.")


@dataclass(frozen=True, slots=True)
class ClassScore:
    class_id: str
    effects: tuple[ClassScoreEffect, ...] = ()

    def __post_init__(self) -> None:
        if not self.class_id.strip():
            raise DomainError("Class identifiers cannot be blank.")
        _unique((effect.effect_id for effect in self.effects), "Class Score effect")


@dataclass(frozen=True, slots=True)
class MysticCodeCapability:
    catalog_id: int
    source_revision: str
    available: Evidence[bool]
    level: Evidence[int] = field(default_factory=Evidence)

    def __post_init__(self) -> None:
        if self.catalog_id < 1 or not self.source_revision.strip():
            raise DomainError("Mystic Code capabilities require a catalog ID and revision.")
        if self.level.value is not None and self.available.value is not True:
            raise DomainError("A recorded level requires a confirmed available outfit.")
        _at_least(self.level, 1)


@dataclass(frozen=True, slots=True)
class MasterProfile:
    id: UUID
    display_name: str
    region: Region
    story_progression: Evidence[str] = field(default_factory=Evidence)
    team_cost_limit: Evidence[int] = field(default_factory=Evidence)
    preferences: tuple[str, ...] = ()
    development_objectives: tuple[str, ...] = ()
    spoiler_preference: SpoilerPreference = SpoilerPreference.HIDE
    story_chapters: tuple[ChapterProgress, ...] = ()
    master_level: Evidence[int] = field(default_factory=Evidence)
    mystic_codes: tuple[MysticCodeCapability, ...] = ()

    def __post_init__(self) -> None:
        if not self.display_name.strip():
            raise DomainError("Display name cannot be blank.")
        _at_least(self.team_cost_limit, 1)
        _at_least(self.master_level, 1)
        _unique((chapter.chapter_id for chapter in self.story_chapters), "story chapter")
        _unique((outfit.catalog_id for outfit in self.mystic_codes), "Mystic Code")


def _validate_owned(
    reference: CatalogReference,
    kind: CatalogKind,
    created_at: datetime,
    updated_at: datetime,
) -> None:
    require_aware(created_at)
    require_aware(updated_at)
    if created_at > updated_at:
        raise DomainError("Update time cannot precede creation time.")
    if reference.kind != kind:
        raise DomainError(f"Expected a catalog reference of kind {kind}.")


@dataclass(frozen=True, slots=True)
class OwnedServant:
    id: UUID
    reference: CatalogReference
    created_at: datetime
    updated_at: datetime
    level: Evidence[int] = field(default_factory=Evidence)
    level_cap: Evidence[int] = field(default_factory=Evidence)
    ascension: Evidence[int] = field(default_factory=Evidence)
    np_level: Evidence[int] = field(default_factory=Evidence)
    active_skills: tuple[ActiveSkill, ...] = ()
    append_skills: tuple[AppendSkill, ...] = ()
    atk: Evidence[int] = field(default_factory=Evidence)
    hp: Evidence[int] = field(default_factory=Evidence)
    fou_atk: Evidence[int] = field(default_factory=Evidence)
    fou_hp: Evidence[int] = field(default_factory=Evidence)
    bond: Evidence[int] = field(default_factory=Evidence)
    strengthening: tuple[Strengthening, ...] = ()

    def __post_init__(self) -> None:
        _validate_owned(self.reference, CatalogKind.SERVANT, self.created_at, self.updated_at)
        _check_level(self.level, self.level_cap)
        _at_least(self.np_level, 1)
        for attribute in (
            self.ascension,
            self.atk,
            self.hp,
            self.fou_atk,
            self.fou_hp,
            self.bond,
        ):
            _at_least(attribute, 0)
        _unique((skill.skill_id for skill in self.active_skills), "active skill")
        _unique((skill.skill_id for skill in self.append_skills), "Append Skill")
        _unique((state.strengthening_id for state in self.strengthening), "strengthening")

    def append_progress(self, skill_id: str) -> Evidence[AppendProgress]:
        return next(
            (skill.progress for skill in self.append_skills if skill.skill_id == skill_id),
            Evidence(),
        )

    def with_level(self, level: int, at: datetime) -> "OwnedServant":
        return self.with_stats({ServantStat.LEVEL: level}, at)

    def with_stats(self, stats: Mapping[ServantStat, int], at: datetime) -> "OwnedServant":
        require_aware(at)
        if at < self.updated_at:
            raise DomainError("A Servant update cannot precede its last recorded update.")
        return replace(
            self,
            updated_at=at,
            level=_edit_stat(stats, ServantStat.LEVEL, self.level, at),
            level_cap=_edit_stat(stats, ServantStat.LEVEL_CAP, self.level_cap, at),
            ascension=_edit_stat(stats, ServantStat.ASCENSION, self.ascension, at),
            np_level=_edit_stat(stats, ServantStat.NP_LEVEL, self.np_level, at),
            atk=_edit_stat(stats, ServantStat.ATK, self.atk, at),
            hp=_edit_stat(stats, ServantStat.HP, self.hp, at),
            fou_atk=_edit_stat(stats, ServantStat.FOU_ATK, self.fou_atk, at),
            fou_hp=_edit_stat(stats, ServantStat.FOU_HP, self.fou_hp, at),
            bond=_edit_stat(stats, ServantStat.BOND, self.bond, at),
        )

    def with_skill(self, skill: ActiveSkill | AppendSkill, at: datetime) -> "OwnedServant":
        require_aware(at)
        if at < self.updated_at:
            raise DomainError("A Servant update cannot precede its last recorded update.")
        if isinstance(skill, ActiveSkill):
            active = {item.skill_id: item for item in self.active_skills}
            active[skill.skill_id] = skill
            return replace(self, active_skills=tuple(active.values()), updated_at=at)
        append = {item.skill_id: item for item in self.append_skills}
        append[skill.skill_id] = skill
        return replace(self, append_skills=tuple(append.values()), updated_at=at)


@dataclass(frozen=True, slots=True)
class OwnedCraftEssence:
    id: UUID
    reference: CatalogReference
    created_at: datetime
    updated_at: datetime
    level: Evidence[int] = field(default_factory=Evidence)
    level_cap: Evidence[int] = field(default_factory=Evidence)
    limit_break: Evidence[int] = field(default_factory=Evidence)
    atk: Evidence[int] = field(default_factory=Evidence)
    hp: Evidence[int] = field(default_factory=Evidence)

    def __post_init__(self) -> None:
        _validate_owned(self.reference, CatalogKind.CRAFT_ESSENCE, self.created_at, self.updated_at)
        _check_level(self.level, self.level_cap)
        for attribute in (self.limit_break, self.atk, self.hp):
            _at_least(attribute, 0)

    def with_stats(self, stats: Mapping[EssenceStat, int], at: datetime) -> "OwnedCraftEssence":
        require_aware(at)
        if at < self.updated_at:
            raise DomainError("A Craft Essence update cannot precede its last recorded update.")
        development_changed = any(
            stat in stats and stats[stat] != getattr(self, stat.value).value
            for stat in (EssenceStat.LEVEL, EssenceStat.LEVEL_CAP, EssenceStat.LIMIT_BREAK)
        )
        atk = (
            Evidence()
            if development_changed and self.atk.status == EvidenceStatus.DERIVED
            else self.atk
        )
        hp = (
            Evidence()
            if development_changed and self.hp.status == EvidenceStatus.DERIVED
            else self.hp
        )
        return replace(
            self,
            updated_at=at,
            level=_edit_stat(stats, EssenceStat.LEVEL, self.level, at),
            level_cap=_edit_stat(stats, EssenceStat.LEVEL_CAP, self.level_cap, at),
            limit_break=_edit_stat(stats, EssenceStat.LIMIT_BREAK, self.limit_break, at),
            atk=_edit_stat(stats, EssenceStat.ATK, atk, at),
            hp=_edit_stat(stats, EssenceStat.HP, hp, at),
        )


@dataclass(frozen=True, slots=True)
class Account:
    profile: MasterProfile
    servants: tuple[OwnedServant, ...] = ()
    craft_essences: tuple[OwnedCraftEssence, ...] = ()
    class_scores: tuple[ClassScore, ...] = ()

    @property
    def owned(self) -> tuple[OwnedServant | OwnedCraftEssence, ...]:
        return (*self.servants, *self.craft_essences)

    def __post_init__(self) -> None:
        _unique((item.id for item in self.owned), "owned instance")
        _unique((score.class_id for score in self.class_scores), "Class Score class")
        if any(item.reference.region != self.profile.region for item in self.owned):
            raise DomainError(
                "Owned instances must use catalog references from the account region."
            )
