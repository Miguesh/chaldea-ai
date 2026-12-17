from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from itertools import islice
from typing import Protocol
from uuid import UUID

from chaldea_ai.application.contracts import ApplicationError, MissingEvidence, NotFound
from chaldea_ai.application.ports import Transaction
from chaldea_ai.domain.account import Account
from chaldea_ai.domain.battle import (
    Action,
    Battle,
    BattleState,
    Member,
    Replay,
    Scenario,
    UnsupportedMechanic,
    can_clear,
)
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import DomainError, EvidenceStatus
from chaldea_ai.domain.progression import (
    DevelopmentFocus,
    FarmingEstimate,
    FarmingQuest,
    MaterialPlan,
    Objective,
    Upgrade,
    confirmed_progress,
    materials_for,
)


class InputScope(StrEnum):
    SYNTHETIC = "synthetic"
    USER_SUPPLIED = "user-supplied"
    ATLAS = "atlas-academy"


class SearchOutcome(StrEnum):
    FEASIBLE = "feasible"
    INFEASIBLE = "proven-infeasible-within-scope"
    INCOMPLETE = "incomplete-search"
    MISSING = "missing-data"


class RankingObjective(StrEnum):
    MINIMUM_ACTIONS = "minimum-actions"
    MINIMUM_COST = "minimum-cost"
    MINIMUM_TURNS = "minimum-turns"


class DropEvidenceProvider(Protocol):
    """Authorized, phase-specific observations for a pinned region and release."""

    def load(self, region: Region, snapshot_id: str) -> tuple[FarmingQuest, ...]: ...


@dataclass(frozen=True, slots=True)
class PlanningData:
    version: int
    region: Region
    snapshot_id: str
    source: str
    scope: InputScope
    upgrades: tuple[Upgrade, ...] = ()
    farming: tuple[FarmingQuest, ...] = ()
    scenarios: tuple[Scenario, ...] = ()

    def __post_init__(self) -> None:
        if self.version != 1 or not self.source.strip() or not self.snapshot_id.strip():
            raise DomainError("Planning data requires version 1, a snapshot, and a source.")
        if len({(u.catalog_id, u.track, u.from_level) for u in self.upgrades}) != len(
            self.upgrades
        ):
            raise DomainError("Duplicate progression transition.")
        if len({(q.id, q.phase, q.event_conditions) for q in self.farming}) != len(self.farming):
            raise DomainError("Duplicate farming quest and phase context.")
        if any(
            sample.region not in (None, self.region)
            for quest in self.farming
            for sample in quest.drops
        ):
            raise DomainError("Farming observations must match the planning region.")
        if len({s.quest_id for s in self.scenarios}) != len(self.scenarios):
            raise DomainError("Duplicate quest scenario.")
        if self.scope == InputScope.ATLAS and (self.scenarios or self.farming):
            raise DomainError("Atlas upgrade exports contain material transitions only.")


@dataclass(frozen=True, slots=True)
class TeamPlan:
    team: tuple[Member, ...]
    cost: int
    replay: Replay


@dataclass(frozen=True, slots=True)
class StrategyReport:
    quest_id: str
    region: Region
    snapshot_id: str
    source: str
    scope: InputScope
    ranks: tuple[TeamPlan, ...]
    search_complete: bool
    teams_evaluated: int
    cost_limit: int
    assumptions: tuple[str, ...] = (
        "Scenario-provided lower bounds apply to the recorded builds and selected actions.",
        "One NP must clear each wave. Each modeled self-charge skill is used at most once.",
        "Class Score, cards, supports, equipment and quest effects require separate evidence.",
    )
    outcome: SearchOutcome = SearchOutcome.FEASIBLE
    objective: RankingObjective = RankingObjective.MINIMUM_ACTIONS
    optimal_within_modeled_space: bool = False
    partial_branches_pruned: int = 0
    states_expanded: int = 0
    unassessed_owned_copies: int = 0
    enemy_hp_by_wave: tuple[tuple[int, ...], ...] = ()


@dataclass(slots=True)
class _SearchWork:
    pruned: int = 0


@dataclass(frozen=True, slots=True)
class NurturingGoal:
    servant_id: UUID
    catalog_id: str
    objective: Objective
    track: str
    progress: MaterialPlan
    farming: dict[str, tuple[FarmingEstimate, ...]]
    focus: DevelopmentFocus | None = None


def _shortest(battle: Battle, budget: int) -> tuple[tuple[Action, ...] | None, int, bool]:
    queue: deque[tuple[BattleState, tuple[Action, ...]]] = deque([(battle.initial, ())])
    visited = {battle.initial}
    expanded = 0
    while queue:
        state, sequence = queue.popleft()
        if battle.completed(state):
            return sequence, expanded, True
        if expanded >= budget:
            return None, expanded, False
        expanded += 1
        for action in battle.actions(state):
            next_state, _ = battle.transition(state, action)
            if next_state not in visited:
                queue.append((next_state, (*sequence, action)))
                visited.add(next_state)
    return None, expanded, True


def _teams(
    candidates: list[Member],
    scenario: Scenario,
    limit: int,
    work: _SearchWork,
) -> Iterator[tuple[Member, ...]]:
    groups: dict[str, list[Member]] = {}
    covered = {}
    for candidate in candidates:
        groups.setdefault(candidate.build.catalog_id, []).append(candidate)
        covered[candidate.owned_id] = sum(
            1 << (outcome.wave - 1)
            for outcome in candidate.build.outcomes
            if can_clear(outcome, scenario.waves[outcome.wave - 1])
        )
    grouped = tuple(groups.values())
    cheapest = tuple(min(item.build.cost for item in group) for group in grouped)
    all_waves = (1 << len(scenario.waves)) - 1
    suffix = [0] * (len(grouped) + 1)
    for index in range(len(grouped) - 1, -1, -1):
        suffix[index] = suffix[index + 1]
        for member in grouped[index]:
            suffix[index] |= covered[member.owned_id]

    def visit(
        start: int,
        team: tuple[Member, ...],
        cost: int,
        waves: int,
        equipment: frozenset[UUID],
    ) -> Iterator[tuple[Member, ...]]:
        missing = scenario.team_size - len(team)
        if missing == 0:
            if waves == all_waves:
                yield team
            else:
                work.pruned += 1
            return
        if len(grouped) - start < missing or waves | suffix[start] != all_waves:
            work.pruned += 1
            return
        if cost + sum(sorted(cheapest[start:])[:missing]) > limit:
            work.pruned += 1
            return
        for index in range(start, len(grouped) - missing + 1):
            for member in grouped[index]:
                ce = member.build.essence_id
                if cost + member.build.cost > limit or (ce is not None and ce in equipment):
                    work.pruned += 1
                    continue
                used = equipment | {ce} if ce is not None else equipment
                yield from visit(
                    index + 1,
                    (*team, member),
                    cost + member.build.cost,
                    waves | covered[member.owned_id],
                    used,
                )

    return visit(0, (), 0, 0, frozenset())


class PlanningService:
    def __init__(self, transaction: Transaction) -> None:
        self._transaction = transaction

    def _account(self, account_id: UUID, data: PlanningData) -> Account:
        with self._transaction(False) as repositories:
            account = repositories.accounts.get(account_id)
            if account.profile.region != data.region:
                raise ApplicationError("Planning data must match the account region.")
            snapshot = repositories.catalog.get_snapshot(data.region, data.snapshot_id)
            if snapshot.synthetic != (data.scope == InputScope.SYNTHETIC):
                raise ApplicationError(
                    "Planning evidence scope does not match the catalog snapshot."
                )
        return account

    def rank(
        self,
        account_id: UUID,
        data: PlanningData,
        quest_id: str,
        *,
        top: int = 5,
        max_teams: int = 5000,
        state_budget: int = 100_000,
        objective: RankingObjective = RankingObjective.MINIMUM_ACTIONS,
    ) -> StrategyReport:
        account = self._account(account_id, data)
        return self.rank_snapshot(
            account,
            data,
            quest_id,
            top=top,
            max_teams=max_teams,
            state_budget=state_budget,
            objective=objective,
        )

    def rank_snapshot(
        self,
        account: Account,
        data: PlanningData,
        quest_id: str,
        *,
        top: int = 5,
        max_teams: int = 5000,
        state_budget: int = 100_000,
        objective: RankingObjective = RankingObjective.MINIMUM_ACTIONS,
    ) -> StrategyReport:
        """Search the same immutable account read used to resolve the scenario."""
        if account.profile.region != data.region:
            raise ApplicationError("Planning data must match the account region.")
        if top < 1 or max_teams < 1 or state_budget < 1:
            raise ApplicationError("Planning limits must be positive.")
        scenario = next((s for s in data.scenarios if s.quest_id == quest_id), None)
        if scenario is None:
            raise NotFound(f"No replay scenario was supplied for quest {quest_id}.")
        if scenario.unsupported:
            raise UnsupportedMechanic(
                f"Unsupported quest mechanics: {', '.join(scenario.unsupported)}."
            )
        if data.region != Region.NA:
            raise UnsupportedMechanic("Battle replay is currently supported for NA.")
        cost_limit = account.profile.team_cost_limit
        if cost_limit.status != EvidenceStatus.CONFIRMED or cost_limit.value is None:
            raise MissingEvidence("Record the confirmed team cost limit before planning.")
        build_by_key = {(b.catalog_id, b.level, b.np_level, b.owned_id): b for b in scenario.builds}
        owned_hints = {b.owned_id for b in scenario.builds if b.owned_id is not None}
        has_generic_build = any(b.owned_id is None for b in scenario.builds)
        candidates = []
        unassessed = 0
        for servant in sorted(account.servants, key=lambda item: item.id):
            if not has_generic_build and servant.id not in owned_hints:
                continue
            if servant.reference.snapshot_id != data.snapshot_id or any(
                value.status != EvidenceStatus.CONFIRMED
                for value in (servant.level, servant.np_level)
            ):
                unassessed += 1
                continue
            level, np_level = servant.level.value, servant.np_level.value
            if level is None or np_level is None:
                unassessed += 1
                continue
            catalog_id = servant.reference.catalog_id
            build = build_by_key.get((catalog_id, level, np_level, servant.id))
            if build is None:
                build = build_by_key.get((catalog_id, level, np_level, None))
            if build is not None:
                candidates.append(Member(servant.id, build))
            else:
                unassessed += 1

        results: list[TeamPlan] = []
        teams_evaluated = 0
        states = 0
        complete = True
        work = _SearchWork()
        for index, team in enumerate(
            islice(_teams(candidates, scenario, cost_limit.value, work), max_teams + 1)
        ):
            if index == max_teams or not state_budget:
                complete = False
                break
            cost = sum(member.build.cost for member in team)
            teams_evaluated += 1
            battle = Battle(scenario, team, data.region)
            path, visited, finished = _shortest(battle, state_budget)
            state_budget -= visited
            states += visited
            complete &= finished
            if path is not None:
                results.append(TeamPlan(team, cost, battle.replay(path)))
        results.sort(
            key=lambda plan: (
                plan.cost if objective == RankingObjective.MINIMUM_COST else len(plan.replay.steps),
                len(plan.replay.steps) if objective == RankingObjective.MINIMUM_COST else plan.cost,
                tuple(sorted(m.owned_id for m in plan.team)),
            )
        )
        outcome = SearchOutcome.FEASIBLE
        if not results:
            if not complete:
                outcome = SearchOutcome.INCOMPLETE
            elif unassessed or not scenario.builds:
                outcome = SearchOutcome.MISSING
            else:
                outcome = SearchOutcome.INFEASIBLE
        return StrategyReport(
            quest_id,
            data.region,
            data.snapshot_id,
            data.source,
            data.scope,
            tuple(results[:top]),
            complete,
            teams_evaluated,
            cost_limit.value,
            outcome=outcome,
            objective=objective,
            optimal_within_modeled_space=bool(results) and complete,
            partial_branches_pruned=work.pruned,
            states_expanded=states,
            unassessed_owned_copies=unassessed,
            enemy_hp_by_wave=tuple(wave.hp for wave in scenario.waves),
        )

    def farm(
        self,
        account_id: UUID,
        data: PlanningData,
        material_id: str,
        *,
        accessible: frozenset[str] | None = None,
    ) -> tuple[FarmingEstimate, ...]:
        self._account(account_id, data)
        return _farm(data, material_id, accessible)

    def nurture(
        self,
        account_id: UUID,
        data: PlanningData,
        track: str,
        target: int,
        *,
        objective: Objective = Objective.CUSTOM,
        servant_id: UUID | None = None,
        accessible: frozenset[str] | None = None,
        focus: DevelopmentFocus | None = None,
    ) -> tuple[NurturingGoal, ...]:
        account = self._account(account_id, data)
        if servant_id is not None and not any(unit.id == servant_id for unit in account.servants):
            raise NotFound(f"Owned Servant {servant_id} was not found in this account.")
        goals = []
        for servant in account.servants:
            if servant_id is not None and servant.id != servant_id:
                continue
            reference = servant.reference
            if reference.snapshot_id != data.snapshot_id:
                if servant_id is not None:
                    raise ApplicationError(
                        "This Servant is pinned to a different catalog snapshot."
                    )
                continue
            current = confirmed_progress(servant, track)
            plan = materials_for(current, target, track, reference.catalog_id, data.upgrades)
            goals.append(
                NurturingGoal(
                    servant.id,
                    reference.catalog_id,
                    objective,
                    track,
                    plan,
                    {
                        material.id: _farm(data, material.id, accessible)
                        for material in plan.materials or ()
                    },
                    focus,
                )
            )
        return tuple(goals)


def _farm(
    data: PlanningData,
    material_id: str,
    accessible: frozenset[str] | None,
) -> tuple[FarmingEstimate, ...]:
    estimates = []
    scenarios = {scenario.quest_id for scenario in data.scenarios if not scenario.unsupported}
    for quest in data.farming:
        if accessible is not None and quest.id not in accessible:
            continue
        sample = next((drop for drop in quest.drops if drop.material_id == material_id), None)
        if sample is None:
            continue
        mean = sample.total_drops / sample.runs
        estimates.append(
            FarmingEstimate(
                quest.id,
                quest.name,
                True if accessible is not None else None,
                quest.id in scenarios and data.region == Region.NA,
                quest.ap,
                mean,
                quest.ap / mean if mean else None,
                sample.hit_interval_95() if sample.independent_runs is True else None,
                sample,
                tuple(drop.material_id for drop in quest.drops if drop.material_id != material_id),
                sample.runs_with_drop / sample.runs,
                quest.phase,
                quest.event_conditions,
                "Wilson 95% under the declared independent-run design."
                if sample.independent_runs is True
                else "No interval. Independence and comparable conditions were not established.",
            )
        )
    estimates.sort(
        key=lambda row: (
            row.estimated_ap_per_item if row.estimated_ap_per_item is not None else float("inf"),
            row.quest_id,
        )
    )
    return tuple(estimates)
