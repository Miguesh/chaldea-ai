"""Estimate an isolated NP hit against recorded enemy stat lines."""

from dataclasses import dataclass, replace
from uuid import UUID

from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.mechanics import Modifiers, NPConstants, NPTarget, np_range
from chaldea_ai.domain.quest_replay import Fighter, Phantasm, State


@dataclass(frozen=True, slots=True)
class NPBenchmark:
    copy_id: UUID
    servant: str
    np: str
    minimum_damage: int
    maximum_damage: int


@dataclass(frozen=True, slots=True)
class BenchTarget:
    wave: int
    slot: int
    name: str
    class_name: str
    hp: int
    attribute: str
    traits: frozenset[int]
    np_rate: int


@dataclass(frozen=True, slots=True)
class BenchAttacker:
    fighter: Fighter
    np: Phantasm
    class_name: str
    attribute: str


@dataclass(frozen=True, slots=True)
class TargetBenchmark:
    target: BenchTarget
    single: NPBenchmark | None
    area: NPBenchmark | None


def benchmark_targets(
    attackers: tuple[BenchAttacker, ...],
    targets: tuple[BenchTarget, ...],
    class_rates: dict[str, dict[str, int]],
    attribute_rates: dict[tuple[str, str], int],
    constants: NPConstants,
) -> tuple[TargetBenchmark, ...]:
    states = []
    for candidate in attackers:
        state = State()
        for effect in (
            *candidate.fighter.passive,
            *(effect for skill in candidate.fighter.skills for effect in skill.effects),
            *candidate.np.before[0],
        ):
            if effect.target not in {"enemy", "enemies", "other-allies"}:
                state.add(effect)
        states.append((candidate, state))
    results = []
    scores: dict[
        tuple[str, str, frozenset[int], int], tuple[NPBenchmark | None, NPBenchmark | None]
    ] = {}
    for target in targets:
        key = (target.class_name, target.attribute, target.traits, target.np_rate)
        if key not in scores:
            leaders: dict[bool, NPBenchmark] = {}
            for candidate, state in states:
                rate = class_rates.get(candidate.class_name, {}).get(target.class_name)
                attr = attribute_rates.get((candidate.attribute, target.attribute))
                if rate is None or attr is None:
                    continue
                np = candidate.np
                actor = (
                    replace(np.actor, special_attack=np.bonus[0])
                    if np.bonus_trait is not None and np.bonus_trait in target.traits
                    else np.actor
                )
                card = state.magnitude(np.card)
                damage = np_range(
                    Region.NA,
                    actor,
                    NPTarget(1, rate, attr, target.np_rate),
                    Modifiers(
                        card,
                        card,
                        state.magnitude("attack"),
                        0,
                        state.magnitude("power", target.traits),
                        state.magnitude("np-damage"),
                        0,
                        0,
                        state.magnitude("flat"),
                        0,
                    ),
                    constants,
                )
                existing = leaders.get(np.area)
                if existing is None or (damage.minimum_damage, damage.maximum_damage) > (
                    existing.minimum_damage,
                    existing.maximum_damage,
                ):
                    leaders[np.area] = NPBenchmark(
                        candidate.fighter.id,
                        candidate.fighter.name,
                        np.name,
                        damage.minimum_damage,
                        damage.maximum_damage,
                    )
            scores[key] = leaders.get(False), leaders.get(True)
        results.append(TargetBenchmark(target, *scores[key]))
    return tuple(results)
