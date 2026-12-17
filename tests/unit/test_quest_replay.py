from dataclasses import replace
from uuid import UUID

import pytest

from chaldea_ai.domain.evidence import DomainError
from chaldea_ai.domain.mechanics import NPActor, NPConstants
from chaldea_ai.domain.quest_cards import Combatant, CombatScenario, Command, EnemyAttack, Face
from chaldea_ai.domain.quest_replay import (
    Battle,
    BattleRules,
    Effect,
    EnemySacrifice,
    Fighter,
    FormAffinity,
    Member,
    Opponent,
    Phantasm,
    Skill,
    SkillUse,
    Transformation,
    Turn,
)

_EMPTY = ((), (), (), (), ())
_CONSTANTS = NPConstants(900, 1100, 1500)


def member(number: int, *, charge: bool = True, atk: int = 5000) -> Member:
    return Member(
        Fighter(
            UUID(int=number),
            str(number),
            f"Servant {number}",
            8,
            10_000,
            (
                Skill(1, "Battery", 3, (Effect("charge", 10_000, target="ally"),)),
                Skill(2, "Sure Hit", 4, (Effect("sure-hit", turns=1),)),
                Skill(3, "Charisma", 4, (Effect("attack", 300, turns=3, target="party"),)),
            ),
            Phantasm(
                "Test NP",
                NPActor(atk, 10_000, 1500, 0, 1000, 0, (35, 65)),
                "buster",
                False,
                False,
                _EMPTY,
                _EMPTY,
            ),
            (Effect("charge", 10_000),) if charge else (),
            ((1000, 1000),) * 3,
        ),
        None,
    )


def opponent(slot: int, hp: int, response: tuple[Effect, ...] = ()) -> Opponent:
    return Opponent(
        slot, f"Enemy {slot}", hp, frozenset(), Effect("attack", 500, turns=5), response
    )


def test_threshold_evasion_consumes_an_attack_and_sure_hit_preserves_a_use() -> None:
    enemies = (opponent(1, 25_000, (Effect("evade", uses=3),)),)
    team = (member(1), member(2), member(3))
    battle = Battle(team, enemies, _CONSTANTS, "early", "low", 3)
    first = battle.turn(Turn(nps=(0,)))
    assert 0 < first.hp[0] < 12_500
    assert first.enemies[0][0].uses == 3
    second = battle.turn(Turn(nps=(1,)))
    assert second.hp == first.hp
    assert second.enemies[0][0].uses == 2
    assert any(event.kind == "evade" for event in second.events)
    third = battle.turn(Turn(skills=(SkillUse(2, 2),), nps=(2,)))
    assert third.hp == (0,)
    assert third.enemies[0][0].uses == 2
    assert any(event.kind == "pierce" for event in third.events)


def test_one_turn_evade_can_block_a_chain_and_expires() -> None:
    response = (
        Effect("evade", turns=1),
        Effect("sure-hit", turns=1, progresses_on_enemy_action=True),
        Effect("critical-rate", 200, turns=2, progresses_on_enemy_action=True),
    )
    enemies = (opponent(1, 25_000, response),)
    team = (member(1), member(2), member(3))
    battle = Battle(team, enemies, _CONSTANTS, "early", "low", 3)
    first = battle.turn(Turn(nps=(0,)))
    assert [(effect.kind, effect.turns) for effect in first.enemies[0]] == [
        ("evade", 1),
        ("critical-rate", 1),
    ]
    second = battle.turn(Turn(nps=(1, 2)))
    assert second.hp == first.hp
    assert sum(event.kind == "evade" for event in second.events) == 2
    assert not second.enemies[0]
    assert battle.turn(Turn(spells=(0,), nps=(0,))).hp == (0,)


def test_targeted_charge_cooldown_and_defeat_buffs_follow_turn_order() -> None:
    enemies = (opponent(1, 1000), opponent(2, 220_000), opponent(3, 220_000))
    team = (member(1, charge=False), member(2))
    battle = Battle(team, enemies, _CONSTANTS, "skip", "low", 0)
    first = battle.turn(Turn(skills=(SkillUse(0, 1, 0), SkillUse(0, 3)), nps=(0, 1)))
    assert first.hp[0] == 0
    assert first.hp[1] == 220_000
    assert first.hp[2] < 220_000
    assert first.cooldowns[0] == {1: 2, 3: 3}
    assert first.allies[0][0].turns == 2
    assert first.enemies[1][0].turns == 4
    assert first.gauge == (0, 0)
    for _ in range(4):
        last = battle.turn(Turn(target=2))
    assert last.cooldowns[0] == {}
    assert last.allies[0] == ()
    assert last.enemies[1] == ()
    assert battle.turn(Turn(target=2, skills=(SkillUse(0, 1, 1),))).gauge == (0, 10_000)


def test_replay_requires_gauge_and_spell_budget() -> None:
    team = (member(1, charge=False),)
    enemies = (opponent(1, 25_000),)
    battle = Battle(team, enemies, _CONSTANTS, "skip", "low", 0)
    with pytest.raises(DomainError, match="charged"):
        battle.turn(Turn(nps=(0,)))
    with pytest.raises(DomainError, match="Command Spells"):
        battle.turn(Turn(spells=(0,), nps=(0,)))


def _combat_member(hp: int = 20_000) -> Member:
    row = member(1, charge=False)
    stats = Combatant(
        hp,
        5000,
        1000,
        ("arts", "arts", "arts", "quick", "buster"),
        (
            Face("arts", 100, (100,)),
            Face("quick", 100, (100,)),
            Face("buster", 100, (100,)),
            Face("extra", 100, (100,)),
        ),
        300,
        ((1000, 1000),) * 3,
    )
    return replace(
        row,
        fighter=replace(
            row.fighter,
            combat=stats,
            skills=(Skill(1, "Invincibility", 5, (Effect("invincible", turns=1),)),),
        ),
    )


def _normal_enemy(slot: int, *, atk: int = 5000, charges: int = 1) -> Opponent:
    return Opponent(
        slot,
        f"Enemy {slot}",
        100_000,
        frozenset(),
        None,
        combat=EnemyAttack(
            atk,
            1000,
            "arts",
            (100,),
            charges,
            "Test charge attack",
            "arts",
            9000,
            (100,),
            max_actions=1,
        ),
    )


def test_redraw_skill_replaces_faces_and_spends_defense_when_hit() -> None:
    caster = _combat_member()
    skill = Skill(
        1,
        "Idea Blood B",
        7,
        (
            Effect("redraw-own-cards"),
            Effect("charge", 4000),
            Effect("defense", 900, turns=3, uses=3),
            Effect("heal-when-hit", 1500, turns=3, uses=3),
        ),
    )
    ally = replace(caster, fighter=replace(caster.fighter, id=UUID(int=2), catalog_id="2"))
    caster = replace(caster, fighter=replace(caster.fighter, skills=(skill,)))
    battle = Battle(
        (caster, ally),
        (_normal_enemy(1, charges=5),),
        _CONSTANTS,
        "early",
        "seeded",
        0,
        CombatScenario(7, "focus"),
    )
    battle.allies[0].hp = 10_000
    skills = (SkillUse(0, 1),)
    preview = battle.hand(skills)
    assert {card.actor for card in preview} == {0}
    turn = Turn(skills=skills, commands=(Command(0, "arts"),) * 3)
    branch = battle.fork()
    result = battle.turn(turn)
    assert result == branch.turn(turn)
    assert result.hand == preview
    assert result.gauge[0] >= 4000
    assert result.ally_hp[0] > 10_000
    assert all(effect.uses == 2 for effect in result.allies[0])


def test_cards_charge_np_and_defense_expires_before_enemy_np() -> None:
    battle = Battle(
        (_combat_member(hp=5000),),
        (_normal_enemy(1),),
        _CONSTANTS,
        "early",
        "low",
        0,
        CombatScenario(5),
    )
    with pytest.raises(DomainError, match="unavailable"):
        battle.turn(Turn(commands=(Command(0, "quick"), Command(0, "quick"))))
    first = battle.turn(
        Turn(
            skills=(SkillUse(0, 1),),
            commands=(Command(0, "arts"),) * 3,
        )
    )
    assert len(first.hand) == 5
    assert first.ally_hp == (5000,)
    assert first.enemy_charge == (1,)
    assert first.gauge[0] > 3000
    assert any(event.kind == "blocked" for event in first.events)
    assert any(event.kind == "card" and event.name == "extra" for event in first.events)
    assert not first.allies[0]
    second = battle.turn(Turn(commands=(Command(0, "quick"),)))
    assert second.ally_hp == (0,)
    assert any(event.kind == "enemy-np" for event in second.events)
    assert battle.result((first, second)).defeated


def test_fracture_rewards_matching_color_and_reborn_moves_stacks() -> None:
    enemies = (
        replace(_normal_enemy(1, atk=1, charges=10), fracture="arts"),
        replace(_normal_enemy(2, atk=1, charges=10), fracture="buster"),
    )
    battle = Battle(
        (_combat_member(),),
        enemies,
        _CONSTANTS,
        "early",
        "low",
        0,
        CombatScenario(5),
    )
    first = battle.turn(Turn(commands=(Command(0, "arts"),) * 3))
    assert first.fractures == (2, 2)
    assert any(event.kind == "reborn" for event in first.events)
    attacks = [
        event.value for event in first.events if event.kind == "card" and event.name == "arts"
    ]
    assert attacks[0] == 1035
    assert attacks[-1] is not None and attacks[-1] > 2100


def test_threshold_transform_updates_hp_matchups_and_defeat_stuns_frontline() -> None:
    row = _combat_member()
    team = (
        replace(
            row,
            fighter=replace(
                row.fighter,
                alternate_forms=(FormAffinity("hyde", (6000, 1000), (330, 1000)),),
            ),
        ),
    )
    final = replace(
        _normal_enemy(1, atk=1, charges=0),
        name="Hyde",
        hp=32_000,
        form="hyde",
        defeat=Effect("stun", turns=2),
    )
    starting = replace(
        _normal_enemy(1, atk=1, charges=3),
        name="Jekyll",
        hp=25_000,
        transform=Transformation(final, 500),
    )
    other = replace(_normal_enemy(2, atk=1, charges=5), hp=200_000)
    battle = Battle(
        team,
        (starting, other),
        _CONSTANTS,
        "early",
        "low",
        2,
        CombatScenario(5),
    )
    first = battle.turn(Turn(spells=(0,), nps=(0,)))
    assert first.hp == (32_000, 200_000)
    assert first.enemy_names[0] == "Hyde"
    assert any(event.kind == "rewrite" for event in first.events)
    assert battle.matchup(0, 0) == (6000, 1000)
    assert battle.matchup(0, 0, incoming=True) == (330, 1000)
    second = battle.turn(Turn(spells=(0,), nps=(0,)))
    assert second.hp[0] == 0 and not battle.cleared
    assert second.allies[0][0].kind == "stun"
    assert second.allies[0][0].turns == 2
    assert battle.able == ()
    battle.turn(Turn(target=2))
    assert battle.able == ()
    battle.turn(Turn(target=2))
    assert battle.able == (0,)


def test_reserves_enter_between_aoe_attacks_without_reusing_same_hit() -> None:
    party = tuple(
        replace(
            row,
            fighter=replace(
                row.fighter,
                phantasm=replace(
                    row.fighter.phantasm,
                    area=True,
                ),
            ),
        )
        for row in (member(1), member(2))
        if row.fighter.phantasm is not None
    )
    opening = tuple(replace(opponent(slot, 1000), defeat=None) for slot in range(1, 4))
    reserve = tuple(replace(row, name=f"Reserve {row.slot}") for row in opening)
    battle = Battle(party, opening, _CONSTANTS, "early", "low", 0, rules=BattleRules(reserve))
    result = battle.turn(Turn(nps=(0, 1)))
    actions = [event.kind for event in result.events if event.kind in {"np", "reinforcement"}]
    assert actions == ["np", "reinforcement", "reinforcement", "reinforcement", "np"]
    assert battle.cleared


def test_timed_card_objective_checks_frontline_locks_and_turn_limit() -> None:
    rules = BattleRules(
        chains=frozenset(("arts", "buster", "quick")), card_locks=((2, 0),), turn_limit=2
    )
    battle = Battle(
        (_combat_member(),),
        (_normal_enemy(1, atk=1),),
        _CONSTANTS,
        "early",
        "low",
        0,
        CombatScenario(5),
        rules,
    )
    first = battle.turn(Turn(commands=(Command(0, "arts"),) * 3))
    assert first.chains_completed == ("arts",)
    with pytest.raises(DomainError, match="Servants who can act"):
        battle.turn(Turn(commands=(Command(0, "quick"),)))
    second = battle.turn(Turn())
    assert second.locked_cards == (0,)
    assert battle.result((first, second)).timed_out


def test_clearing_wave_does_not_attack_reinforcements_early_or_reset_gauge() -> None:
    first = replace(opponent(1, 500), defeat=None)
    second = replace(opponent(1, 123_456), defeat=None)
    battle = Battle(
        (member(1), member(2)),
        (first,),
        _CONSTANTS,
        "early",
        "low",
        0,
        rules=BattleRules(waves=((second,),)),
    )
    turn = battle.turn(Turn(nps=(0, 1)))
    assert turn.wave == 1
    assert turn.gauge[1] == 10_000
    assert [event.kind for event in turn.events if event.kind in {"np", "wave"}] == ["np", "wave"]
    assert turn.hp == (123_456,) and battle.enemy_rounds == 0 and not battle.cleared


def test_hit_summons_golem_and_defeating_it_damages_the_boss() -> None:
    empty = replace(opponent(1, 0), defeat=None)
    boss = replace(
        opponent(2, 120_000),
        defeat=None,
        passive=(Effect("special-defense", 990),),
        summon_chance=1000,
    )
    golem = replace(opponent(1, 500), defeat=None, defeat_effects=(Effect("hp-loss", 120_000),))
    rules = BattleRules((golem,), refill="summon", repeat_reinforcements=True, victory_slot=2)
    battle = Battle(
        (member(1), member(2)), (empty, boss), _CONSTANTS, "early", "low", 0, rules=rules
    )
    opening = battle.turn(Turn(target=2, nps=(0,)))
    assert opening.hp[0] == 500 and opening.hp[1] > 100_000
    assert {"summon-ready", "reinforcement"} <= {event.kind for event in opening.events}
    finale = battle.turn(Turn(target=1, nps=(1,)))
    assert finale.hp == (0, 0) and battle.cleared


def test_enemy_sacrifice_charges_leader_and_seals_taunted_frontliner() -> None:
    member_one = _combat_member()
    member_one = replace(
        member_one,
        fighter=replace(
            member_one.fighter, traits=frozenset((12,)), passive=(Effect("charge", 10000),)
        ),
    )
    insect = replace(_normal_enemy(1, atk=1), traits=frozenset((34,)))
    leader = _normal_enemy(2, atk=1, charges=5)
    rules = BattleRules(
        (insect,),
        refill="round",
        repeat_reinforcements=True,
        victory_slot=2,
        sacrifice=EnemySacrifice(
            2, frozenset((34,)), 34, 2, frozenset((12,)), (Effect("np-seal", turns=1),)
        ),
    )
    battle = Battle(
        (member_one,), (insect, leader), _CONSTANTS, "early", "low", 0, CombatScenario(1), rules
    )
    turn = battle.turn(Turn())
    assert turn.enemy_charge == (0, 3)
    assert turn.hp[0] == insect.hp
    assert any(event.kind == "enemy-sacrifice" for event in turn.events)
    assert battle.allies[0].has("np-seal")
    with pytest.raises(DomainError, match="distinct, available and charged"):
        battle.turn(Turn(commands=(Command(0, "np"),)))


def test_fork_keeps_hand_hp_and_spell_budgets_independent() -> None:
    combat = CombatScenario(0)
    battle = Battle(
        (_combat_member(10_000),),
        (_normal_enemy(1, atk=6500),),
        _CONSTANTS,
        "early",
        "low",
        1,
        combat,
    )
    battle.turn(Turn())
    hp = battle.allies[0].hp
    assert hp is not None and 0 < hp < 10_000
    hand = battle.hand()
    branch = battle.fork()
    with pytest.raises(DomainError, match="not enough Command Spells"):
        branch.turn(Turn(spells=(0,), healing_spells=(0,)))
    result = branch.turn(Turn(healing_spells=(0,)))
    assert result.hand == hand and branch.spells == 0
    assert any(event.kind == "heal" and event.remaining == 10_000 for event in result.events)
    assert battle.spells == 1 and battle.allies[0].hp == hp and battle.hand() == hand
    assert battle.turn(Turn(healing_spells=(0,))) == result


def test_town_penalizes_temporary_buffs_and_keeps_permanent_equipment() -> None:
    row = _combat_member()
    skills = (Skill(1, "Charisma", 5, (Effect("attack", 300, turns=3, target="party"),)),)
    good = replace(row, fighter=replace(row.fighter, skills=skills))
    evil = replace(
        row,
        fighter=replace(
            row.fighter,
            id=UUID(int=2),
            catalog_id="2",
            name="Evil Servant",
            traits=frozenset((304,)),
            passive=(Effect("np-damage", 300),),
        ),
    )
    enemy = _normal_enemy(1, atk=1, charges=5)
    battle = Battle(
        (good, evil),
        (enemy,),
        _CONSTANTS,
        "early",
        "low",
        0,
        CombatScenario(0),
        BattleRules(town_rules=True),
    )
    first = battle.turn(Turn(skills=(SkillUse(0, 1),)))
    assert any(event.kind == "buff-blocked" for event in first.events)
    assert battle.allies[0].has("buff-block") and battle.allies[1].magnitude("attack") == 300
    second = battle.turn(Turn())
    assert [event.target for event in second.events if event.kind == "town-penalty"] == [
        "Evil Servant"
    ]
    assert battle.able == (0,)
    assert battle.allies[1].magnitude("attack") == -500
    assert battle.allies[1].magnitude("np-damage") == 300
    battle.turn(Turn())
    assert battle.able == (0, 1)


def test_device_drain_carries_resistance_into_reinforcements_at_deadline() -> None:
    member_one = _combat_member()
    member_one = replace(
        member_one,
        fighter=replace(
            member_one.fighter,
            passive=(Effect("charge", 10000),),
            alternate_forms=tuple(
                FormAffinity(form, (1000, 1000), (1000, 1000))
                for form in ("device-scout", "device-final")
            ),
        ),
    )
    scout = replace(_normal_enemy(1, atk=1), hp=100, form="device-scout")
    final = replace(_normal_enemy(0, atk=1), form="device-final")
    battle = Battle(
        (member_one,),
        (scout,),
        _CONSTANTS,
        "early",
        "low",
        1,
        CombatScenario(0),
        BattleRules((final,), refill="round", turn_limit=2, doomsday_devices=True),
    )
    opening = battle.turn(Turn())
    assert any(event.kind == "np-drain" and event.value == 1000 for event in opening.events)
    assert opening.enemy_charge == (0,)
    deadline = battle.turn(Turn(spells=(0,), nps=(0,)))
    assert battle.timed_out and not battle.cleared
    assert deadline.hp == (final.hp,)
    assert battle.opponents[0].magnitude("buster-resist") == 150
    assert any(event.kind == "device-adaptation" for event in deadline.events)


def test_hp_cost_cannot_defeat_its_user_and_np_spends_one_card_buff_use() -> None:
    row = _combat_member(500)
    skills = (
        Skill(
            1,
            "Test charge",
            5,
            (
                Effect("hp-loss", 500),
                Effect("charge", 10000),
                Effect("buster", 300, turns=3, uses=2),
            ),
        ),
    )
    row = replace(row, fighter=replace(row.fighter, skills=skills))
    battle = Battle(
        (row,), (_normal_enemy(1, atk=1),), _CONSTANTS, "early", "low", 0, CombatScenario(0)
    )
    replay = battle.turn(Turn(skills=(SkillUse(0, 1),), nps=(0,)))
    assert any(event.kind == "skill-hp-cost" and event.remaining == 1 for event in replay.events)
    assert next(item for item in replay.allies[0] if item.kind == "buster").uses == 1


def test_owned_reserve_enters_after_enemy_attack_with_its_starting_gauge() -> None:
    reserve = _combat_member()
    reserve = replace(
        reserve,
        fighter=replace(
            reserve.fighter, id=UUID(int=4), catalog_id="4", passive=(Effect("charge", 8000),)
        ),
    )
    frontline = tuple(
        replace(row, fighter=replace(row.fighter, id=UUID(int=index), catalog_id=str(index)))
        for index in (1, 2, 3)
        for row in (_combat_member(250),)
    )
    enemy = _normal_enemy(1)
    assert enemy.combat is not None
    enemy = replace(enemy, combat=replace(enemy.combat, np_area=True), starts_charged=True)
    battle = Battle(
        (*frontline, reserve), (enemy,), _CONSTANTS, "early", "low", 0, CombatScenario(0)
    )
    assert battle.living == (0, 1, 2)
    first = battle.turn(Turn())
    assert first.ally_hp[:3] == (0, 0, 0)
    assert first.gauge[3] == 8000
    assert battle.living == (3,) and {card.actor for card in battle.hand()} == {3}


def test_break_bar_keeps_the_next_hp_bar_intact_during_the_same_chain() -> None:
    row = _combat_member()
    row = replace(row, fighter=replace(row.fighter, passive=(Effect("charge", 10000),)))
    next_bar = _normal_enemy(1, atk=1, charges=5)
    opening = replace(next_bar, hp=100, break_to=next_bar)
    battle = Battle((row,), (opening,), _CONSTANTS, "early", "low", 0, CombatScenario(0))
    commands = (Command(0, "np"), *(Command(card.actor, card.color) for card in battle.hand()[:2]))
    result = battle.turn(Turn(commands=commands))
    assert result.hp == (next_bar.hp,)
    assert any(event.kind == "break-bar" for event in result.events)
    assert not battle.opponents[0].breaking


def test_seeded_damage_replays_the_same_rolls_after_forking() -> None:
    row = _combat_member()
    enemy = _normal_enemy(1, atk=300, charges=5)
    rules = (row,), (enemy,), _CONSTANTS, "early", "seeded", 1
    original = Battle(*rules, CombatScenario(7))
    turn = Turn(spells=(0,), nps=(0,))
    result = original.fork().turn(turn)
    assert result == original.turn(turn)
    other = Battle(*rules, CombatScenario(8)).turn(turn)
    assert next(event.value for event in result.events if event.kind == "damage") != next(
        event.value for event in other.events if event.kind == "damage"
    )


def test_sunlight_removes_tears_and_rain_replenishes_them() -> None:
    gazer = replace(
        _normal_enemy(1, atk=1, charges=5),
        resistance_stacks=10,
        resistance_per_stack=50,
        passive=(Effect("special-defense", 500),),
    )
    rules = BattleRules(tear_rain_turns=frozenset((2, 3)))
    battle = Battle(
        (_combat_member(),),
        (gazer, replace(gazer, slot=2)),
        _CONSTANTS,
        "early",
        "low",
        0,
        CombatScenario(0),
        rules,
    )
    first = battle.turn(
        Turn(commands=tuple(Command(card.actor, card.color) for card in battle.hand()[:3]))
    )
    assert 0 < first.hp[0] < gazer.hp and first.hp[1] == gazer.hp
    assert first.enemy_resistance == (7, 10)
    assert any(event.kind == "weather" and event.actor == "Sunlight" for event in first.events)
    rain = battle.turn(
        Turn(commands=tuple(Command(card.actor, card.color) for card in battle.hand()[:3]))
    )
    assert rain.enemy_resistance == (8, 11)
    assert any(event.kind == "weather" and event.actor == "Waterside" for event in rain.events)


def test_fortification_blocks_damage_and_seven_siege_stacks_reduce_charge() -> None:
    attacker = _combat_member()
    attacker = replace(
        attacker, fighter=replace(attacker.fighter, passive=(Effect("charge", 10000),))
    )
    hektor = replace(
        _normal_enemy(1, atk=1, charges=5),
        siege_threshold=7,
        passive=(Effect("damage-cut", 1_000_000, uses=15),),
    )
    battle = Battle((attacker,), (hektor,), _CONSTANTS, "early", "low", 0, CombatScenario(0))
    first = battle.turn(Turn(nps=(0,)))
    assert first.hp == (hektor.hp,) and battle.opponents[0].siege == 2
    assert any(event.kind == "fortification" and event.remaining == 14 for event in first.events)
    battle.turn(Turn(commands=tuple(Command(card.actor, card.color) for card in battle.hand()[:3])))
    third = battle.turn(
        Turn(commands=tuple(Command(card.actor, card.color) for card in battle.hand()[:2]))
    )
    assert third.enemy_charge == (2,) and battle.opponents[0].siege == 0
    assert any(event.kind == "breakthrough" for event in third.events)


def test_poison_shell_resists_np_and_antibodies_cleanse_only_the_attacker() -> None:
    shell = replace(
        _normal_enemy(1, atk=1),
        passive=(
            Effect("np-resist", 990, turns=1),
            Effect("poison-retaliation", 10_000, turns=1),
            Effect("stun", turns=1),
        ),
    )
    crab = replace(
        _normal_enemy(2, atk=1),
        hp=1,
        remove_poison_on_defeat=True,
    )
    basic = _combat_member(10_000)
    party = tuple(
        replace(
            basic,
            fighter=replace(
                basic.fighter,
                id=row.fighter.id,
                catalog_id=row.fighter.catalog_id,
                name=row.fighter.name,
                phantasm=row.fighter.phantasm,
                passive=(Effect("charge", 10000),),
            ),
        )
        for row in (member(1), member(2))
    )
    rules = BattleRules(opening_effects=(Effect("poison", 1000, turns=10),), lethal_poison=True)
    battle = Battle(party, (shell, crab), _CONSTANTS, "early", "low", 0, CombatScenario(0), rules)
    turn = battle.turn(Turn(nps=(0,)))
    assert shell.hp - turn.hp[0] < 1000
    assert turn.ally_hp[0] == 0
    assert not turn.enemies[0]
    next_turn = battle.turn(Turn(target=2, nps=(1,)))
    assert any(
        event.kind == "antibodies" and event.target == "Servant 2" for event in next_turn.events
    )
