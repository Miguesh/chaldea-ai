from dataclasses import replace
from uuid import UUID

import pytest

from chaldea_ai.domain.battle import (
    Action,
    ActionKind,
    Battle,
    Build,
    Member,
    NPOutcome,
    Scenario,
    UnsupportedMechanic,
    Wave,
)
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.mechanics import (
    Modifiers,
    NPActor,
    NPConstants,
    NPTarget,
    distribute_hits,
    np_range,
    refund_per_hit,
)

_NONE = Modifiers(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
_CONSTANTS = NPConstants(900, 1100, 1500)
_NEUTRAL = NPActor(10_001, 1000, 1000, 3000, 1000, 100, (33, 33, 34))


def test_independent_neutral_np_damage_and_refund_envelope() -> None:
    # 10001 * 0.23 * [0.900, 1.099] floors to [2070, 2527].
    # Each hit grants 3%. The third is after defeat at both extrema.
    # The upper bound also allows the killing hit to receive the 1.5 multiplier.
    target = NPTarget(1000, 1000, 1000, 1000)
    result = np_range(Region.NA, _NEUTRAL, target, _NONE, _CONSTANTS)
    assert (result.minimum_damage, result.maximum_damage) == (2070, 2527)
    assert (result.minimum_refund_bp, result.maximum_refund_bp) == (1050, 1200)
    assert result.guaranteed_defeat
    assert not np_range(
        Region.NA, _NEUTRAL, replace(target, hp=2071), _NONE, _CONSTANTS
    ).guaranteed_defeat


def test_additive_modifier_groups_and_affinity() -> None:
    # Exact rational reference before final floor. Net attack 1.2, card 1.2,
    # power + NP 1.7, special defense 0.75, class affinity 2, attribute 0.9.
    from fractions import Fraction

    m = Modifiers(200, 0, 300, 100, 400, 300, 0, 250, 5, -3)
    target = NPTarget(10, 2000, 900, 1000)
    low = Fraction(10001) * Fraction(23, 100) * Fraction(9, 10) * Fraction(6, 5) ** 2
    low *= Fraction(17, 10) * Fraction(3, 4) * 2 * Fraction(9, 10)
    high = low * Fraction(1099, 900)
    result = np_range(Region.NA, _NEUTRAL, target, m, _CONSTANTS)
    assert (result.minimum_damage, result.maximum_damage) == (int(low) + 2, int(high) + 2)


def test_published_binary32_refund_and_distribution_reference() -> None:
    # Atlas Academy's float32 reference yields 766, while double precision yields 767.
    assert refund_per_hit(25, 6000, 1000, 800, 300, first_bonus=1000, critical=True) == 766
    assert distribute_hits(15_228, (33, 33, 67, 67)) == (2512, 2512, 5101, 5103)


def test_unsupported_effect_and_region_are_explicit() -> None:
    target = NPTarget(1, 1000, 1000, 1000)
    with pytest.raises(UnsupportedMechanic, match="JP"):
        np_range(Region.JP, _NEUTRAL, target, _NONE, _CONSTANTS)
    with pytest.raises(UnsupportedMechanic, match="break bar"):
        np_range(Region.NA, _NEUTRAL, target, _NONE, _CONSTANTS, unsupported=("break bar",))


def test_replay_cooldown_orders_actions_and_preserves_fractional_charge() -> None:
    actor_id = UUID(int=1)
    outcomes = tuple(NPOutcome(wave, (100,), 80, 8025, 8200, (110,)) for wave in (1, 2, 3))
    build = Build("synthetic", 50, 2, 1, 100, 20, outcomes, charge_cooldown=1)
    scenario = Scenario("synthetic", (Wave((80,)),) * 3, 1, (build,))
    battle = Battle(scenario, (Member(actor_id, build),), Region.NA)
    np = Action(ActionKind.NOBLE_PHANTASM, actor_id)
    charge = Action(ActionKind.CHARGE, actor_id)
    with pytest.raises(UnsupportedMechanic):
        battle.replay((np, charge, charge))
    replay = battle.replay((np, charge, np, charge, np))
    assert replay.completed
    assert [step.turn for step in replay.steps] == [1, 2, 2, 3, 3]
    assert replay.steps[1].gauge_after_bp == 10025
    assert replay.steps[2].outcome == outcomes[1]
