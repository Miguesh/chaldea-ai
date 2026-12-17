"""Account reconstruction observations and conservative copy reconciliation."""

from collections import defaultdict
from dataclasses import dataclass, field
from enum import StrEnum

from chaldea_ai.domain.catalog import CatalogKind


class Screen(StrEnum):
    UNKNOWN = "unknown"
    LEVEL = "servant_level"
    HP = "servant_hp"
    ATK = "servant_atk"
    SKILLS = "servant_skills"
    APPEND = "servant_np_append"
    ESSENCE = "craft_essence"
    SCORE = "class_score"
    OUTFIT = "mystic_code"


SERVANT_STAT_SCREENS = {"hp": Screen.HP, "atk": Screen.ATK}


@dataclass(frozen=True, slots=True)
class Candidate:
    catalog_id: str
    name: str
    score: float


@dataclass(frozen=True, slots=True)
class Token:
    field: str
    raw: str
    value: int | None = None
    quality: int | None = None
    reviewed: bool = False


@dataclass(frozen=True, slots=True)
class Sighting:
    recording: str
    frame_ms: int
    row: int
    column: int
    screen: Screen
    crop: str
    bounds: tuple[float, float, float, float]
    candidates: tuple[Candidate, ...]
    clear: bool
    fields: tuple[Token, ...] = ()

    @property
    def identity(self) -> str:
        return self.candidates[0].catalog_id if self.clear and self.candidates else ""


@dataclass(frozen=True, slots=True)
class Proposal:
    id: str
    kind: CatalogKind
    catalog_id: str
    name: str
    observations: tuple[Sighting, ...]
    duplicate: bool = False
    values: dict[str, int] = field(default_factory=dict)
    conflicts: dict[str, tuple[int, ...]] = field(default_factory=dict)


def _reconcile_field(readings: list[tuple[Sighting, Token]]) -> tuple[int | None, tuple[int, ...]]:
    reviewed = tuple(
        sorted({token.value for _, token in readings if token.reviewed and token.value is not None})
    )
    if reviewed:
        return (reviewed[0], ()) if len(reviewed) == 1 else (None, reviewed)
    optical = any(token.quality is not None for _, token in readings)
    numeric = [
        (sighting, token.value, token.quality)
        for sighting, token in readings
        if token.value is not None and (not optical or token.quality is not None)
    ]
    candidates = tuple(sorted({value for _, value, _ in numeric}))
    if not optical:
        return (candidates[0], ()) if len(candidates) == 1 else (None, candidates)
    votes: dict[int, dict[tuple[str, int], int]] = defaultdict(dict)
    for sighting, value, quality in numeric:
        frame = (sighting.recording, sighting.frame_ms)
        if quality is not None:
            votes[value][frame] = max(votes[value].get(frame, 0), quality)
    if not votes:
        return None, ()
    ranked = sorted(votes, key=lambda value: sum(votes[value].values()), reverse=True)
    lead = votes[ranked[0]]
    weight = sum(lead.values())
    opposition = sum(sum(votes[value].values()) for value in ranked[1:])
    # A stable reading needs agreement across sampled frames or a strong single
    # reading with no competing value. Keep unresolved disagreements reviewable.
    if (len(lead) >= 2 and weight >= opposition * 2) or (
        not opposition and max(lead.values()) >= 55
    ):
        return ranked[0], ()
    return None, candidates if len(candidates) > 1 else ()


def proposals(sightings: list[Sighting]) -> tuple[Proposal, ...]:
    groups: dict[tuple[CatalogKind, str], list[Sighting]] = defaultdict(list)
    for sighting in sightings:
        kind = (
            CatalogKind.CRAFT_ESSENCE if sighting.screen == Screen.ESSENCE else CatalogKind.SERVANT
        )
        groups[kind, sighting.identity or f"?{sighting.crop}"].append(sighting)

    result = []
    for (kind, group), rows in groups.items():
        if group.startswith("?"):
            row = rows[0]
            result.append(Proposal(group, kind, "", "Identity needs review", (row,)))
            continue
        frames: dict[tuple[str, int], list[Sighting]] = defaultdict(list)
        for sighting in rows:
            frames[sighting.recording, sighting.frame_ms].append(sighting)
        copies = max(frames.values(), key=len)
        values: dict[str, list[tuple[Sighting, Token]]] = defaultdict(list)
        if len(copies) == 1:
            for sighting in rows:
                for token in sighting.fields:
                    values[token.field].append((sighting, token))
        consistent = {}
        conflicts = {}
        for name, readings in values.items():
            value, disputed = _reconcile_field(readings)
            if value is not None:
                consistent[name] = value
            elif disputed:
                conflicts[name] = disputed
        if (
            "level" in consistent
            and "level_cap" in consistent
            and consistent["level"] > consistent["level_cap"]
        ):
            for name in ("level", "level_cap"):
                conflicts[name] = (consistent.pop(name),)
        evidence = tuple(sorted(rows, key=lambda row: (row.screen, row.recording, row.frame_ms)))
        for index, copy in enumerate(copies, 1):
            if len(copies) == 1:
                sources = evidence
            elif index == 1:
                sources = (copy, *(row for row in evidence if row != copy))
            else:
                sources = (copy,)
            result.append(
                Proposal(
                    f"{kind}/{group}/{index}",
                    kind,
                    group,
                    copy.candidates[0].name,
                    sources,
                    len(copies) > 1,
                    consistent if index == 1 else {},
                    conflicts if index == 1 else {},
                )
            )
    return tuple(sorted(result, key=lambda row: (not row.catalog_id, row.kind, row.name, row.id)))
