from dataclasses import dataclass, replace
from enum import StrEnum
from uuid import UUID

from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import DomainError

NA_NP_REFERENCE = "https://webview.fate-go.us/webview/notice/beginner_03.html"


class UnsupportedMechanic(DomainError):
    """The requested interaction falls outside the supported replay model."""


def np_capacity(np_level: int, region: Region) -> int:
    if region != Region.NA:
        raise UnsupportedMechanic("Verified NP capacity is currently implemented for NA.")
    if not 1 <= np_level <= 5:
        raise DomainError("NP level must be between 1 and 5 for this rule profile.")
    return 100 if np_level == 1 else 300 if np_level == 5 else 200


@dataclass(frozen=True, slots=True)
class NPReadiness:
    ready: bool
    capacity: int
    source: str = NA_NP_REFERENCE


def np_readiness(np_level: int, gauge: int, region: Region) -> NPReadiness:
    capacity = np_capacity(np_level, region)
    if not 0 <= gauge <= capacity:
        raise DomainError("NP gauge is outside the capacity for this NP level.")
    return NPReadiness(gauge >= 100, capacity)


@dataclass(frozen=True, slots=True)
class Wave:
    hp: tuple[int, ...]

    def __post_init__(self) -> None:
        if not self.hp or any(value < 1 for value in self.hp):
            raise DomainError("Each wave needs enemy HP values above zero.")


@dataclass(frozen=True, slots=True)
class NPOutcome:
    wave: int
    minimum_damage: tuple[int, ...]
    minimum_refund: int
    minimum_refund_bp: int | None = None
    maximum_refund_bp: int | None = None
    maximum_damage: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.wave < 1 or self.minimum_refund < 0 or any(x < 0 for x in self.minimum_damage):
            raise DomainError("Invalid NP outcome.")
        if (
            self.minimum_refund_bp is not None
            and self.minimum_refund_bp // 100 != self.minimum_refund
        ):
            raise DomainError("NP outcome refund fields disagree.")
        if self.maximum_refund_bp is not None and self.maximum_refund_bp < self.refund_bp:
            raise DomainError("Invalid refund range.")
        if self.maximum_damage and (
            len(self.maximum_damage) != len(self.minimum_damage)
            or any(
                low > high
                for low, high in zip(self.minimum_damage, self.maximum_damage, strict=True)
            )
        ):
            raise DomainError("Invalid damage range.")

    @property
    def refund_bp(self) -> int:
        return (
            self.minimum_refund * 100 if self.minimum_refund_bp is None else self.minimum_refund_bp
        )


@dataclass(frozen=True, slots=True)
class Build:
    catalog_id: str
    level: int
    np_level: int
    cost: int
    initial_charge: int
    charge_skill: int
    outcomes: tuple[NPOutcome, ...]
    owned_id: UUID | None = None
    essence_id: UUID | None = None
    charge_cooldown: int | None = None
    charge_skill_id: int | None = None
    np_variant_id: int | None = None
    advisories: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.catalog_id.strip() or self.level < 1 or min(self.cost, self.charge_skill) < 0:
            raise DomainError("Invalid battle build.")
        if len({result.wave for result in self.outcomes}) != len(self.outcomes):
            raise DomainError("A build may have only one NP outcome per wave.")
        if self.charge_cooldown is not None and (
            self.charge_skill <= 0 or self.charge_cooldown < 1
        ):
            raise DomainError("A repeatable charge needs a positive cooldown.")


@dataclass(frozen=True, slots=True)
class Scenario:
    quest_id: str
    waves: tuple[Wave, ...]
    team_size: int
    builds: tuple[Build, ...]
    unsupported: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.quest_id.strip() or not self.waves or not 1 <= self.team_size <= 3:
            raise DomainError("A scenario requires waves and one to three participating Servants.")
        keys = {(b.catalog_id, b.level, b.np_level, b.owned_id) for b in self.builds}
        if len(keys) != len(self.builds):
            raise DomainError("Duplicate scenario build.")
        for build in self.builds:
            for result in build.outcomes:
                if result.wave > len(self.waves) or len(result.minimum_damage) != len(
                    self.waves[result.wave - 1].hp
                ):
                    raise DomainError("The NP outcome must correspond to every enemy in its wave.")


class ActionKind(StrEnum):
    CHARGE = "charge"
    NOBLE_PHANTASM = "noble_phantasm"


@dataclass(frozen=True, slots=True)
class Member:
    owned_id: UUID
    build: Build


@dataclass(frozen=True, slots=True)
class Action:
    kind: ActionKind
    actor: UUID


@dataclass(frozen=True, slots=True)
class BattleState:
    wave: int
    gauges: tuple[int, ...]
    used_charge: frozenset[UUID] = frozenset()
    gauges_bp: tuple[int, ...] = ()
    charge_ready_turn: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Step:
    turn: int
    action: Action
    gauge_before: int
    gauge_after: int
    clears_wave: bool
    gauge_before_bp: int = 0
    gauge_after_bp: int = 0
    outcome: NPOutcome | None = None


@dataclass(frozen=True, slots=True)
class Replay:
    completed: bool
    state: BattleState
    steps: tuple[Step, ...]


class Battle:
    def __init__(self, scenario: Scenario, team: tuple[Member, ...], region: Region) -> None:
        if scenario.unsupported:
            raise UnsupportedMechanic(
                f"Unsupported scenario mechanics: {', '.join(scenario.unsupported)}."
            )
        if len(team) != scenario.team_size or len({member.owned_id for member in team}) != len(
            team
        ):
            raise DomainError("The team does not have the required number of distinct instances.")
        if len({member.build.catalog_id for member in team}) != len(team):
            raise DomainError("This scenario supports one active copy of each catalog Servant.")
        if any(member.build not in scenario.builds for member in team):
            raise DomainError("A team member does not have a pinned scenario build.")
        if any(m.build.owned_id is not None and m.build.owned_id != m.owned_id for m in team):
            raise DomainError("A team member does not match the pinned owned copy.")
        equipment = tuple(m.build.essence_id for m in team if m.build.essence_id is not None)
        if len(set(equipment)) != len(equipment):
            raise DomainError("A Craft Essence copy can be equipped by only one team member.")
        self.scenario = scenario
        self.team = team
        self._slots = {member.owned_id: slot for slot, member in enumerate(team)}
        self._capacities = tuple(
            np_capacity(member.build.np_level, region) * 100 for member in team
        )
        for member in team:
            np_readiness(member.build.np_level, member.build.initial_charge, region)
        self._clear = {
            (member.owned_id, outcome.wave): outcome
            for member in team
            for outcome in member.build.outcomes
            if can_clear(outcome, scenario.waves[outcome.wave - 1])
        }

    @property
    def initial(self) -> BattleState:
        gauges = tuple(member.build.initial_charge for member in self.team)
        return BattleState(
            1,
            gauges,
            gauges_bp=tuple(n * 100 for n in gauges),
            charge_ready_turn=(1,) * len(gauges),
        )

    def completed(self, state: BattleState) -> bool:
        return state.wave > len(self.scenario.waves)

    def actions(self, state: BattleState) -> tuple[Action, ...]:
        if self.completed(state):
            return ()
        options = []
        for slot, member in enumerate(self.team):
            build, actor = member.build, member.owned_id
            if self._gauge(state, slot) >= 10_000 and (actor, state.wave) in self._clear:
                options.append(Action(ActionKind.NOBLE_PHANTASM, actor))
            if (
                build.charge_skill
                and self._charge_ready(state, slot, member)
                and self._gauge(state, slot) < self._capacities[slot]
            ):
                options.append(Action(ActionKind.CHARGE, actor))
        return tuple(options)

    @staticmethod
    def _gauge(state: BattleState, slot: int) -> int:
        return state.gauges_bp[slot] if state.gauges_bp else state.gauges[slot] * 100

    @staticmethod
    def _charge_ready(state: BattleState, slot: int, member: Member) -> bool:
        if member.build.charge_cooldown is None:
            return member.owned_id not in state.used_charge
        return not state.charge_ready_turn or state.wave >= state.charge_ready_turn[slot]

    def transition(self, state: BattleState, action: Action) -> tuple[BattleState, Step]:
        if action not in self.actions(state):
            raise UnsupportedMechanic(
                "Action is illegal or cannot clear this wave under the supplied bounds."
            )
        slot = self._slots[action.actor]
        build = self.team[slot].build
        before = self._gauge(state, slot)
        gauges = [self._gauge(state, index) for index in range(len(self.team))]
        clears = action.kind == ActionKind.NOBLE_PHANTASM
        outcome = None
        if clears:
            outcome = self._clear[action.actor, state.wave]
            gauges[slot] = min(self._capacities[slot], outcome.refund_bp)
            next_state = replace(state, wave=state.wave + 1)
        else:
            gauges[slot] = min(before + build.charge_skill * 100, self._capacities[slot])
            if build.charge_cooldown is None:
                next_state = replace(state, used_charge=state.used_charge | {action.actor})
            else:
                ready = list(state.charge_ready_turn or (1,) * len(self.team))
                ready[slot] = state.wave + build.charge_cooldown
                next_state = replace(state, charge_ready_turn=tuple(ready))
        next_state = replace(
            next_state, gauges=tuple(n // 100 for n in gauges), gauges_bp=tuple(gauges)
        )
        return next_state, Step(
            state.wave,
            action,
            before // 100,
            gauges[slot] // 100,
            clears,
            before,
            gauges[slot],
            outcome,
        )

    def replay(self, actions: tuple[Action, ...]) -> Replay:
        state = self.initial
        steps = []
        for action in actions:
            state, step = self.transition(state, action)
            steps.append(step)
        return Replay(self.completed(state), state, tuple(steps))


def can_clear(outcome: NPOutcome, wave: Wave) -> bool:
    return all(damage >= hp for damage, hp in zip(outcome.minimum_damage, wave.hp, strict=True))
