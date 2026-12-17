from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from chaldea_ai.application.contracts import MissingEvidence
from chaldea_ai.application.planning import (
    NurturingGoal,
    PlanningData,
    PlanningService,
    StrategyReport,
)
from chaldea_ai.application.ports import Transaction
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import DomainError, EvidenceStatus
from chaldea_ai.domain.progression import DevelopmentFocus, FarmingEstimate, Objective


class Goal(StrEnum):
    ACCOUNT = "account"
    TEAM = "team"
    FARM = "farm"
    DEVELOPMENT = "development"


@dataclass(frozen=True, slots=True)
class GuidanceRequest:
    version: int
    goal: Goal
    quest_id: str | None = None
    material_id: str | None = None
    track: str | None = None
    target: int | None = None
    servant_id: UUID | None = None
    objective: Objective = Objective.CUSTOM
    focus: DevelopmentFocus | None = None
    accessible: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if self.version != 1:
            raise DomainError("Guidance request must use version 1.")


@dataclass(frozen=True, slots=True)
class AccountReadiness:
    region: Region
    owned_servants: int
    owned_essences: int
    team_cost_known: bool
    unconfirmed_servants: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class EvidenceClaim:
    field: str
    value: int | bool
    evidence_ref: str


@dataclass(frozen=True, slots=True)
class Guidance:
    version: int
    tool: str
    result: (
        AccountReadiness
        | StrategyReport
        | tuple[FarmingEstimate, ...]
        | tuple[NurturingGoal, ...]
        | None
    )
    claims: tuple[EvidenceClaim, ...] = ()
    missing: tuple[str, ...] = ()


class GuidanceService:
    def __init__(self, transaction: Transaction, planning: PlanningService) -> None:
        self._transaction = transaction
        self._planning = planning

    def analyze(
        self, account_id: UUID, request: GuidanceRequest, data: PlanningData | None
    ) -> Guidance:
        if request.goal == Goal.ACCOUNT:
            with self._transaction(False) as repositories:
                account = repositories.accounts.get(account_id)
            readiness = AccountReadiness(
                account.profile.region,
                len(account.servants),
                len(account.craft_essences),
                account.profile.team_cost_limit.status == EvidenceStatus.CONFIRMED,
                tuple(
                    item.id
                    for item in account.servants
                    if any(
                        value.status != EvidenceStatus.CONFIRMED
                        for value in (item.level, item.np_level)
                    )
                ),
            )
            return Guidance(
                1,
                "account-readiness",
                readiness,
                (
                    EvidenceClaim(
                        "owned_servants", readiness.owned_servants, "result.owned_servants"
                    ),
                    EvidenceClaim(
                        "team_cost_known", readiness.team_cost_known, "result.team_cost_known"
                    ),
                ),
                ("Confirm the account team cost limit.",) if not readiness.team_cost_known else (),
            )
        if data is None:
            return Guidance(1, request.goal, None, missing=("Pinned planning input is required.",))
        accessible = frozenset(request.accessible) if request.accessible is not None else None
        match request.goal:
            case Goal.TEAM:
                if not request.quest_id:
                    return Guidance(1, "rank-team", None, missing=("Quest ID is required.",))
                try:
                    report = self._planning.rank(account_id, data, request.quest_id)
                except MissingEvidence as exc:
                    return Guidance(1, "rank-team", None, missing=(str(exc),))
                claims = (
                    EvidenceClaim(
                        "teams_evaluated", report.teams_evaluated, "result.teams_evaluated"
                    ),
                    EvidenceClaim(
                        "search_complete", report.search_complete, "result.search_complete"
                    ),
                )
                return Guidance(1, "rank-team", report, claims)
            case Goal.FARM:
                if not request.material_id:
                    return Guidance(
                        1, "estimate-farming", None, missing=("Material ID is required.",)
                    )
                rows = self._planning.farm(
                    account_id, data, request.material_id, accessible=accessible
                )
                missing = () if rows else ("No matching drop observations are available.",)
                return Guidance(1, "estimate-farming", rows, missing=missing)
            case Goal.DEVELOPMENT:
                if request.track is None or request.target is None:
                    return Guidance(
                        1, "plan-development", None, missing=("Track and target are required.",)
                    )
                goals = self._planning.nurture(
                    account_id,
                    data,
                    request.track,
                    request.target,
                    servant_id=request.servant_id,
                    objective=request.objective,
                    accessible=accessible,
                    focus=request.focus,
                )
                missing = () if goals else ("No owned Servants match the pinned planning input.",)
                return Guidance(1, "plan-development", goals, missing=missing)
        raise DomainError("Unknown guidance goal.")
