"""Quest assessment and roster evidence without an account-specific ranking policy."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from chaldea_ai.application.account_vision import VisionEntry, active_slot_evidence
from chaldea_ai.domain.account import Account, OwnedServant
from chaldea_ai.domain.catalog import CatalogKind
from chaldea_ai.domain.evidence import Evidence, EvidenceStatus
from chaldea_ai.domain.game_data import SourceEvidence
from chaldea_ai.domain.quest_tactics import (
    ClassMatchup,
    DefeatStep,
    QuestEntry,
    ReviewedQuestPhase,
    TacticalEnemy,
)


@dataclass(frozen=True, slots=True)
class AttributeReading:
    value: int | None
    status: EvidenceStatus | Literal["conflicting"]


@dataclass(frozen=True, slots=True)
class PlanningCopy:
    copy_id: UUID
    catalog_id: str
    name: str
    class_name: str | None
    level: AttributeReading
    np: AttributeReading
    atk: AttributeReading
    skills: tuple[AttributeReading, ...]
    matchups: tuple[ClassMatchup, ...]


def _reading(values: tuple[Evidence[int], ...]) -> AttributeReading:
    known = {value.value for value in values if value.value is not None}
    if len(known) > 1:
        return AttributeReading(None, "conflicting")
    row = next((row for row in values if row.status is EvidenceStatus.CONFIRMED), None)
    if row is None:
        row = next((row for row in values if row.value is not None), Evidence())
    return AttributeReading(row.value, row.status)


def _planning_copy(
    item: OwnedServant,
    entry: VisionEntry | None,
    reviewed: ReviewedQuestPhase | None,
) -> PlanningCopy:
    name = entry.entry.name if entry else item.reference.catalog_id
    class_name = entry.entry.class_name if entry else None
    slots = active_slot_evidence(item, entry)
    return PlanningCopy(
        item.id,
        item.reference.catalog_id,
        name,
        class_name,
        _reading((item.level,)),
        _reading((item.np_level,)),
        _reading((item.atk,)),
        tuple(_reading(values) for values in slots),
        reviewed.matchups(class_name) if reviewed else (),
    )


@dataclass(frozen=True, slots=True)
class QuestAssessment:
    quest: QuestEntry
    phase: int
    enemies: tuple[TacticalEnemy, ...]
    defeat_orders: tuple[tuple[DefeatStep, ...], ...]
    evidence: tuple[SourceEvidence, ...]
    unlock_label: str | None
    team_cost_limit: AttributeReading
    candidates: tuple[PlanningCopy, ...]


def assess_quest(
    quest: QuestEntry,
    phase: int,
    account: Account,
    entries: Mapping[tuple[CatalogKind, str], VisionEntry],
    reviewed: ReviewedQuestPhase | None,
) -> QuestAssessment:
    candidates = (
        _planning_copy(
            item, entries.get((CatalogKind.SERVANT, item.reference.catalog_id)), reviewed
        )
        for item in account.servants
        if item.reference.region == account.profile.region
    )
    return QuestAssessment(
        quest,
        phase,
        reviewed.enemies if reviewed else (),
        reviewed.defeat_orders() if reviewed else (),
        reviewed.evidence if reviewed else (),
        reviewed.unlock_label if reviewed else None,
        _reading((account.profile.team_cost_limit,)),
        tuple(
            sorted(
                candidates, key=lambda item: (item.name.casefold(), item.catalog_id, item.copy_id)
            )
        ),
    )
