"""Bounded combat search through real replay turns."""

from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import combinations, permutations, product

from chaldea_ai.application.quest_replay import (
    LONG_COMBAT_SEARCH_TURNS,
    STANDARD_COMBAT_TURNS,
    Choice,
    CombatTrial,
    Encounter,
    _combat_turn,
    _cost,
    _formation_equipment,
    _loadouts,
    _opening_charge,
    _shortlist,
    combat_trials,
)
from chaldea_ai.domain.evidence import DomainError
from chaldea_ai.domain.quest_cards import CARD_FACTORS, CombatScenario, Command
from chaldea_ai.domain.quest_replay import (
    Battle,
    Equipment,
    Fighter,
    Member,
    Opponent,
    Roll,
    SkillUse,
    Turn,
    TurnResult,
)


@dataclass(slots=True)
class Branch:
    battle: Battle
    turns: tuple[TurnResult, ...]
    score: tuple[int, int, int]


def _choices(team: tuple[Member, ...]) -> tuple[Choice, ...]:
    return tuple(
        Choice(row.fighter.id, row.equipment.id if row.equipment else None) for row in team
    )


def _support_value(fighter: Fighter) -> int:
    weights = {
        "evade": 1500,
        "invincible": 3200,
        "special-invincible": 3600,
        "regen": 2400,
        "heal": 1500,
        "defense": 1200,
        "damage-cut": 1400,
        "regen-np": 1200,
        "cooldown": 850,
        "enemy-charge": 2000,
        "guts": 1300,
    }
    effects = [effect for skill in fighter.skills for effect in skill.effects]
    if fighter.support_np:
        effects += fighter.support_np.effects[0]
    return sum(
        weights.get(effect.kind, 0) * (2 if effect.target in {"party", "enemies"} else 1)
        for effect in effects
        if effect.target != "self" or effect.kind in {"heal", "regen"}
    )


def _reserve_parties(
    encounter: Encounter,
    attackers: tuple[Member, ...],
    supports: tuple[Fighter, ...],
    charge_ce: tuple[Equipment, ...],
    limit: int,
) -> tuple[tuple[Choice, ...], ...]:
    ending = encounter.rules.waves[-1][0] if encounter.rules.dead_hazard else encounter.enemies[1]
    late_form = ending.form
    late_attackers = []
    for fighter in encounter.roster:
        if fighter.combat is None or fighter.phantasm is None:
            continue
        form = next((row for row in fighter.alternate_forms if row.key == late_form), None)
        if form is not None:
            affinity, attribute = form.outgoing
            actor = fighter.phantasm.actor
            endurance = max(500, form.incoming[0])
            late_attackers.append(
                (
                    actor.atk
                    * actor.multiplier
                    * actor.card_damage
                    * affinity
                    * attribute
                    // endurance,
                    fighter,
                )
            )
    late_attackers.sort(key=lambda entry: entry[0], reverse=True)
    medics = (
        tuple(
            row
            for row in sorted(encounter.roster, key=_support_value, reverse=True)
            if row.combat and row.catalog_id in {"504300", "701400", "203900", "601200", "501000"}
        )
        if encounter.rules.dead_hazard
        else ()
    )
    damage_ce = max(
        encounter.equipment,
        key=lambda ce: (sum(e.value for e in ce.effects if e.kind == "np-damage"), ce.atk),
        default=None,
    )
    opening = dict.fromkeys(
        row for row in attackers if row.fighter.phantasm and row.fighter.phantasm.area
    )
    sweepers: dict[str, Fighter] = {}
    for _, row in late_attackers:
        if row.phantasm and row.phantasm.area:
            sweepers.setdefault(row.catalog_id, row)
    for row in tuple(sweepers.values())[:5]:
        opening[Member(row, damage_ce)] = None
    openings = tuple(opening)
    pairs = tuple(combinations(supports, 2))
    parties: dict[tuple[Choice, ...], None] = {}
    for early, pair, late, reserve_area in sorted(
        product(
            range(len(openings)),
            range(len(pairs)),
            range(min(5, len(late_attackers))),
            (True, False),
        ),
        key=lambda row: row[0] + row[1] + row[2],
    ):
        damage = openings[early]
        members = [damage, *(Member(row, None) for row in pairs[pair])]
        if len({member.fighter.catalog_id for member in members}) != 3:
            continue
        used = {member.fighter.catalog_id for member in members}
        finisher = late_attackers[late][1]
        area_backup = next(
            (row for row in sweepers.values() if row.catalog_id not in used), finisher
        )
        for alternate in (
            *((area_backup, *medics[:1]) if reserve_area else ()),
            finisher,
            *medics[:1],
            *(row for _, row in late_attackers[:4]),
            *supports,
        ):
            if alternate.catalog_id not in used:
                used.add(alternate.catalog_id)
                members.append(Member(alternate, None))
                if len(members) == 6:
                    break
        for index in (1, 2, 3, 5):
            if index < len(members):
                identities = {m.equipment.id for m in members if m.equipment}
                ce = next((row for row in charge_ce if row.id not in identities), None)
                members[index] = replace(members[index], equipment=ce)
        team = tuple(members)
        if encounter.team_cost_limit is not None and _cost(team) > encounter.team_cost_limit:
            for index in (5, 2, 1, 3, 0):
                if index < len(team) and _cost(team) > encounter.team_cost_limit:
                    team = (*team[:index], Member(team[index].fighter, None), *team[index + 1 :])
            while len(team) > 3 and _cost(team) > encounter.team_cost_limit:
                team = team[:-1]
            if _cost(team) > encounter.team_cost_limit:
                continue
        parties[_choices(team)] = None
        if len(parties) >= limit:
            break
    return tuple(parties)


def _wolf_parties(encounter: Encounter, limit: int) -> tuple[tuple[Choice, ...], ...]:
    ranked = sorted(
        (row for row in encounter.roster if row.combat),
        key=lambda row: (
            row.combat.atk * row.affinities[0][0] * (5 + row.combat.deck.count("buster"))
            if row.combat
            else 0
        ),
        reverse=True,
    )
    distinct: dict[str, Fighter] = {}
    for row in ranked:
        distinct.setdefault(row.catalog_id, row)
    row_list = tuple(distinct.values())
    choices: dict[tuple[Choice, ...], None] = {}
    for opening in combinations(row_list[:9], 3):
        reserve = tuple(
            row for row in sorted(row_list, key=lambda fighter: fighter.cost) if row not in opening
        )
        for backup in (reserve[:3], tuple(row for row in row_list if row not in opening)[:3]):
            team = tuple(Member(row, None) for row in (*opening, *backup))
            if encounter.team_cost_limit is None or _cost(team) <= encounter.team_cost_limit:
                choices[_choices(team)] = None
                if len(choices) >= limit:
                    return tuple(choices)
    return tuple(choices)


def _hera_parties(
    encounter: Encounter,
    supports: tuple[Fighter, ...],
    charge_ce: tuple[Equipment, ...],
    limit: int,
) -> tuple[tuple[Choice, ...], ...]:
    def resilience(fighter: Fighter) -> int:
        assert fighter.combat is not None
        return fighter.combat.hp * 1000 // max(500, fighter.combat.incoming[0][0])

    ranked = sorted(
        (row for row in encounter.roster if row.combat and row.phantasm),
        key=lambda row: resilience(row) + _support_value(row),
        reverse=True,
    )
    fighters: dict[str, Fighter] = {}
    for row in ranked:
        fighters.setdefault(row.catalog_id, row)
    choices: dict[tuple[Choice, ...], None] = {}
    attackers = tuple(fighters.values())[:6]
    pairs = tuple(combinations(supports, 2))
    for attack, pair in sorted(product(range(len(attackers)), range(len(pairs))), key=sum):
        front = (attackers[attack], *pairs[pair])
        if len({row.catalog_id for row in front}) != 3:
            continue
        lineup = dict.fromkeys(row.catalog_id for row in front)
        party = [
            Member(row, charge_ce[index] if index < len(charge_ce) else None)
            for index, row in enumerate(front)
        ]
        for row in (*supports, *attackers):
            if row.catalog_id not in lineup:
                party.append(Member(row, None))
                lineup[row.catalog_id] = None
            if len(party) == 6:
                break
        team = tuple(party)
        if encounter.team_cost_limit is None or _cost(team) <= encounter.team_cost_limit:
            choices[_choices(team)] = None
            if len(choices) >= limit:
                break
    return tuple(choices)


def _teams(
    encounter: Encounter, trials: tuple[CombatTrial, ...], limit: int
) -> tuple[tuple[Choice, ...], ...]:
    if encounter.rules.wolf_game:
        return _wolf_parties(encounter, limit)
    loadouts = _loadouts(encounter)
    shortlist = _shortlist(encounter, loadouts, 3)
    parties = dict.fromkeys(trial.team for trial in trials if trial.result.turns)
    supports: dict[str, Fighter] = {}
    for row in sorted(encounter.roster, key=_support_value, reverse=True):
        if row.combat and _support_value(row):
            supports.setdefault(row.catalog_id, row)
            if len(supports) >= 5:
                break
    starters = tuple(
        row for row in encounter.equipment if any(e.kind == "charge" for e in row.effects)
    )
    charge_ce = tuple(
        sorted(
            starters,
            key=lambda row: (
                -_opening_charge(row),
                -row.atk,
                -row.hp,
                row.id,
            ),
        )[:5]
    )
    pairs = tuple(combinations(supports.values(), 2))
    if encounter.rules.hera:
        return _hera_parties(encounter, tuple(supports.values()), charge_ce, limit)
    attackers = tuple(row for row in shortlist if row.fighter.combat and row.fighter.phantasm)
    if encounter.rules.dead_hazard or encounter.rules.oni_arms:
        specialized = _reserve_parties(
            encounter, attackers, tuple(supports.values()), charge_ce, limit
        )
        parties = dict.fromkeys((*specialized, *parties))
        if encounter.rules.dead_hazard:
            return tuple(parties)[:limit]
    if encounter.rules.army_attack_on_charge:
        area = [row for row in attackers if row.fighter.phantasm and row.fighter.phantasm.area]
        area.sort(key=lambda row: row.equipment is None)
        safe_area = [
            (row.combat.atk * row.phantasm.actor.multiplier, row)
            for row in encounter.roster
            if row.combat
            and row.combat.incoming[0][0] <= 500
            and row.phantasm
            and row.phantasm.area
        ]
        safe_area.sort(key=lambda entry: entry[0], reverse=True)
        damage_ce = max(
            encounter.equipment,
            key=lambda row: (sum(e.value for e in row.effects if e.kind == "np-damage"), row.atk),
            default=None,
        )
        attackers = tuple(
            dict.fromkeys(
                (
                    *(Member(row, damage_ce) for _, row in safe_area[:3]),
                    *area,
                    *attackers,
                )
            )
        )
    pairings = sorted(product(range(len(pairs)), range(len(attackers))), key=lambda row: sum(row))
    for pair, candidate in pairings:
        first, second = pairs[pair]
        attacker = attackers[candidate]
        if len({attacker.fighter.catalog_id, first.catalog_id, second.catalog_id}) != 3:
            continue
        team = _formation_equipment(
            (
                attacker,
                Member(first, charge_ce[0] if charge_ce else None),
                Member(second, charge_ce[1] if len(charge_ce) > 1 else None),
            ),
            loadouts,
            preserve_charge=True,
        )
        if encounter.team_cost_limit is not None and _cost(team) > encounter.team_cost_limit:
            continue
        parties[_choices(team)] = None
        if len(parties) >= limit:
            return tuple(parties)
    return tuple(parties)


def _break_health(enemy: Opponent) -> int:
    health = 0
    while enemy.break_to is not None:
        enemy = enemy.break_to
        health += enemy.hp
    return health


def _score(battle: Battle, initial_hp: int) -> tuple[int, int, int]:
    states = battle.opponents
    boss = battle.rules.victory_slot
    if boss is not None:
        opponent = states[boss - 1]
        obstacle = opponent.hp + opponent.resistance_stacks * 13_000
        obstacle += sum(effect.value for effect in opponent.effects if effect.kind == "guts")
        if battle.rules.oni_arms:
            obstacle += sum(state.hp for index, state in enumerate(states) if index != boss - 1) * 2
        if battle.rules.witch_summons:
            obstacle += sum(
                state.hp
                + 6000 * sum(effect.uses or 0 for effect in state.effects if effect.kind == "guts")
                for index, state in enumerate(states)
                if index != boss - 1 and state.hp
            )
        if battle.rules.book_stories:
            obstacle += sum((row.hp - row.max_hp) // 2 for row in states[:2] if row.hp)
        if battle.rules.steam_machine:
            obstacle += sum(
                row.magnitude("steam-np-down") * 55
                for index, row in enumerate(battle.allies)
                if index in battle.living
            )
            obstacle += 20000 * (not states[0].hp) + 25000 * states[1].has("invincible")
        if (
            battle.rules.refill == "summon"
            and not battle.rules.witch_summons
            and any(state.hp for i, state in enumerate(states) if i != boss - 1)
        ):
            obstacle -= 40_000
        if battle.rules.army_attack_on_charge and opponent.resistance_stacks:
            obstacle += sum(
                state.hp * enemy.remove_stacks_on_defeat // 8
                for enemy, state in zip(battle.enemies, states, strict=True)
            )
    else:
        obstacle = sum(state.hp for state in states)
        obstacle += sum(
            _break_health(enemy)
            for enemy, state in zip(battle.enemies, states, strict=True)
            if state.hp
        )
        obstacle += sum(state.resistance_stacks for state in states if state.hp) * 12_000
        if battle.rules.highlights_forms:
            obstacle += sum(state.resistance_stacks for state in states if state.hp) * 100_000
        obstacle += sum(row.hp for row in battle.reserve)
        obstacle += sum(row.hp for wave in battle.pending_waves for row in wave)
        if battle.rules.tear_rain_turns:
            tears = tuple(state.resistance_stacks for state in states if state.hp)
            if len(tears) == 2:
                obstacle += abs(tears[0] - tears[1]) * 16_000
            elif tears:
                obstacle += tears[0] * 30_000
    if battle.rules.bored_spirits:
        obstacle = sum(
            140_000 * (9 * row.magnitude("spirit-boredom") - row.magnitude("spirit-interest"))
            + row.hp // 8
            for row in states
            if row.hp
        )
    if battle.rules.divine_wisdom:
        obstacle += sum(
            35_000
            for row in states
            if row.hp
            for effect in row.effects
            if effect.kind == "invincible"
        )
    if battle.rules.dragon_salon:
        dragon = states[0]
        care = sum(
            effect.kind in {"salon-nails", "salon-fangs", "salon-hair"} for effect in dragon.effects
        )
        if battle.enemies[0].break_to:
            obstacle += (25 - min(25, care)) * 18000
        elif dragon.has("salon-guts"):
            obstacle += (15 - min(15, care)) * 35000
    obstacle += sum(
        (effect.uses or 0) * 20_000
        for state in states
        if state.hp
        for effect in state.effects
        if effect.kind == "damage-cut"
    )
    survival = (
        sum(
            4_000
            + (row.hp or 0) * 9_000 // (row.max_hp or 1)
            + min(row.gauge, 12_000) // 3
            + row.magnitude("regen") * 2
            + row.magnitude("regen-np")
            + row.magnitude("defense") * 3
            - row.magnitude("infection") * 5
            for row in battle.allies
            if row.hp
        )
        + battle.spells * 3000
        + len(battle.waiting) * 3000
    )
    progress = -obstacle * 100_000 // initial_hp
    return (progress // 20 if battle.rules.hera else progress) + survival, progress, survival


def _prep(battle: Battle, target: int) -> tuple[Turn, ...]:
    plans = [
        _combat_turn(battle, target, focused, spells)
        for focused, spells in (
            (True, 0),
            (False, 0),
            (True, min(1, battle.spells)),
        )
    ]
    base = plans[0]
    threatened = min(
        battle.living, key=lambda i: (battle.allies[i].hp or 0) / (battle.allies[i].max_hp or 1)
    )
    ally = battle.allies[threatened]
    if battle.spells and (ally.hp or 0) * 2 <= (ally.max_hp or 1):
        plans.append(replace(base, healing_spells=(threatened,)))
    if battle.spells and (battle.rules.dead_hazard or battle.rules.extra_two):
        for recipient in battle.living:
            health = battle.allies[recipient]
            if (
                recipient != threatened
                and battle.team[recipient].fighter.phantasm
                and (health.hp or 0) * 2 <= (health.max_hp or 1)
            ):
                plans.append(replace(base, healing_spells=(recipient,)))
    extended = (
        battle.rules.army_attack_on_charge
        or battle.rules.dead_hazard
        or battle.rules.fergus_fields
        or battle.rules.fionn_guardian
        or battle.rules.forest_queen
        or battle.rules.extra_two
        or battle.rules.hera
        or bool(battle.rules.highlights_forms)
        or battle.rules.steam_machine is not None
    )
    if extended:
        plans.extend(_support_np_plans(battle, base))
    used = {(use.actor, use.slot) for use in base.skills}
    for actor in battle.able:
        if battle.allies[actor].has("skill-seal"):
            continue
        for skill in battle.team[actor].fighter.skills:
            if battle.allies[actor].cooldowns.get(skill.slot) or (actor, skill.slot) in used:
                continue
            if any(effect.kind == "redraw-own-cards" for effect in skill.effects):
                plans.insert(3, replace(base, skills=(*base.skills, SkillUse(actor, skill.slot))))
            if any(effect.kind == "dream-end" for effect in skill.effects):
                for candidate in tuple(plans[:3]):
                    damage = next(
                        (
                            cmd.actor
                            for cmd in candidate.commands
                            if cmd.card == "np" and battle.team[cmd.actor].fighter.phantasm
                        ),
                        None,
                    )
                    if damage is not None:
                        plans.append(
                            replace(
                                candidate,
                                skills=(*candidate.skills, SkillUse(actor, skill.slot, damage)),
                            )
                        )
            if any(
                effect.kind
                in {
                    "invincible",
                    "evade",
                    "special-invincible",
                    "guts",
                    "cooldown",
                    "charm",
                    "stun",
                    "remove-avoidance",
                    "retire-after-turn",
                }
                and (effect.target != "self" or actor == threatened)
                for effect in skill.effects
            ):
                plans.append(
                    replace(base, skills=(*base.skills, SkillUse(actor, skill.slot, threatened)))
                )
    return tuple(dict.fromkeys(plans))[: 10 if extended or battle.rules.fionn_guardian else 6]


def _support_np_plans(battle: Battle, base: Turn) -> tuple[Turn, ...]:
    plans = []
    for recipient in battle.np_users:
        if not battle.team[recipient].fighter.support_np or battle.allies[recipient].gauge >= 10000:
            continue
        redirected = replace(
            base,
            skills=tuple(
                replace(use, recipient=recipient)
                if any(
                    skill.slot == use.slot
                    and any(e.kind == "charge" and e.target == "ally" for e in skill.effects)
                    for skill in battle.team[use.actor].fighter.skills
                )
                else use
                for use in base.skills
            ),
        )
        if redirected != base:
            plans.append(redirected)
        if battle.spells:
            plans.append(replace(redirected, spells=(recipient,)))
    return tuple(plans)


def _np_candidates(battle: Battle, plan: Turn) -> tuple[Command, ...]:
    gauge = [state.gauge for state in battle.allies]
    for use in plan.skills:
        skill = next(
            skill for skill in battle.team[use.actor].fighter.skills if skill.slot == use.slot
        )
        for effect in skill.effects:
            if effect.kind != "charge":
                continue
            for index in battle.living:
                if (
                    effect.target == "party"
                    or (effect.target == "other-allies" and index != use.actor)
                    or (effect.target == "self" and index == use.actor)
                    or (effect.target == "ally" and index == use.recipient)
                ) and (
                    not effect.target_traits
                    or effect.target_traits & battle.team[index].fighter.traits
                ):
                    gauge[index] += effect.value
    for index in plan.spells:
        gauge[index] += 10000
    return tuple(
        Command(index, "np")
        for index in battle.np_users
        if gauge[index] >= 10000
        and (battle.team[index].fighter.phantasm or battle.team[index].fighter.support_np)
    )


def _chains(battle: Battle, target: int, plan: Turn) -> tuple[tuple[Command, ...], ...]:
    cards = tuple(
        Command(card.actor, card.color)
        for card in battle.hand(plan.skills)
        if card.actor in battle.card_users
    )
    candidates = (*cards, *_np_candidates(battle, plan))
    if len(candidates) < 3:
        return (candidates,)
    values = {}
    for card in set(candidates):
        member = battle.team[card.actor]
        fighter = member.fighter
        stats = fighter.combat
        assert stats is not None
        affinity, attribute = battle.matchup(card.actor, target - 1)
        if card.card == "np":
            np = fighter.phantasm or fighter.support_np
            assert np is not None
            attack = (
                fighter.phantasm.actor.multiplier * affinity * attribute // 300_000
                if fighter.phantasm
                else 0
            )
            if (
                (
                    battle.rules.dead_hazard
                    or battle.rules.witch_summons
                    or battle.rules.highlights_forms
                )
                and fighter.phantasm
                and fighter.phantasm.area
            ):
                spread = sum(
                    a * b
                    for index, hp in enumerate(battle.hp)
                    if hp
                    for a, b in (battle.matchup(card.actor, index),)
                )
                attack = fighter.phantasm.actor.multiplier * spread // 300_000
            support = 45 if fighter.support_np else 0
            values[card] = (np.card, attack, 0, support)
        else:
            atk = stats.atk + (member.equipment.atk if member.equipment else 0)
            attack = affinity * attribute * atk * CARD_FACTORS[card.card][1][0] // 350_000_000_000
            rates = stats.face(card.card)
            values[card] = (card.card, attack, rates.rate * len(rates.hits) // 14, 0)
    training_menu = (
        ("quick", "arts", "buster", None)[battle.player_turns % 4]
        if battle.rules.training_cycle
        else None
    )
    ranked = []
    for sequence in dict.fromkeys(permutations(candidates, 3)):
        rows = tuple(values[card] for card in sequence)
        colors = {row[0] for row in rows}
        brave = len({card.actor for card in sequence}) == 1
        weaved = len(colors) == 3
        damage = sum(row[1] * (3 + index) for index, row in enumerate(rows))
        damage += 14 * brave + 11 * weaved + 6 * (rows[0][0] == "buster")
        gauge = sum(row[2] for row in rows) + (40 if colors == {"arts"} else 0)
        if rows[0][0] == "arts" or weaved:
            gauge += 14
        if training_menu:
            gauge += 32 * sum(row[0] == training_menu for row in rows)
        support = sum(row[3] for row in rows)
        ranked.append((damage, gauge, support, sequence))
    best = {
        plan.commands: None,
        max(ranked, key=lambda row: row[0] + row[1] + row[2])[3]: None,
        max(ranked, key=lambda row: row[0] + 4 * row[1] + 3 * row[2])[3]: None,
        max(ranked, key=lambda row: row[0] + row[1] + 7 * row[2])[3]: None,
    }
    if regular := [row for row in ranked if all(cmd.card != "np" for cmd in row[3])]:
        best[max(regular, key=lambda row: row[0] + 3 * row[1])[3]] = None
    if battle.rules.training_cycle and not training_menu:
        best[max(ranked, key=lambda row: (sum(cmd.card == "np" for cmd in row[3]), row[0]))[3]] = (
            None
        )
    if battle.rules.bored_spirits:
        best[
            max(
                ranked,
                key=lambda row: (
                    sum(
                        battle.spirit_card(target - 1, cmd.card)
                        for cmd in row[3]
                        if cmd.card != "np"
                    )
                    + (len({cmd.actor for cmd in row[3]}) == 1)
                    - 4
                    * sum(
                        cmd.card == "np" and battle.team[cmd.actor].fighter.phantasm is not None
                        for cmd in row[3]
                    ),
                    row[2] + row[1],
                ),
            )[3]
        ] = None
    if (
        battle.rules.dead_hazard
        or battle.rules.oni_arms
        or battle.rules.witch_summons
        or battle.rules.highlights_forms
        or battle.rules.steam_machine
    ):
        for command in (card for card in candidates if card.card == "np"):
            eligible = (row for row in ranked if command in row[3])
            best[max(eligible, key=lambda row: row[0] + 3 * row[1] + 4 * row[2])[3]] = None
    return tuple(best)


def _targets(battle: Battle) -> tuple[int, ...]:
    alive = tuple(index + 1 for index, hp in enumerate(battle.hp) if hp)
    if battle.rules.book_stories:
        return tuple(slot for slot in alive if slot != 3) or (3,)
    if battle.rules.soul_keystone:
        return tuple(
            slot for slot in alive if battle.enemies[slot - 1].form == "keystone-fool"
        ) or tuple(slot for slot in alive if slot == battle.rules.victory_slot)
    if len(alive) <= 3:
        return alive
    boss = battle.rules.victory_slot
    if battle.rules.army_attack_on_charge and boss is not None:
        troops = tuple(slot for slot in alive if battle.enemies[slot - 1].remove_stacks_on_defeat)
        if troops and battle.opponents[boss - 1].resistance_stacks > 3:
            kings = tuple(
                slot for slot in troops if battle.enemies[slot - 1].remove_stacks_on_defeat > 1
            )
            return tuple(
                dict.fromkeys(
                    (
                        *((boss,) if battle.opponents[boss - 1].resistance_stacks <= 12 else ()),
                        min(troops, key=lambda slot: battle.hp[slot - 1]),
                        *((min(kings, key=lambda slot: battle.hp[slot - 1]),) if kings else ()),
                    )
                )
            )
    return tuple(
        dict.fromkeys(
            (
                *((boss,) if boss in alive else ()),
                min(alive, key=lambda slot: battle.hp[slot - 1]),
                max(alive, key=lambda slot: battle.hp[slot - 1]),
            )
        )
    )


def _signature(battle: Battle) -> tuple[object, ...]:
    return (
        battle.wave,
        battle.wave_start_turn,
        battle.hp,
        battle.spells,
        tuple(battle.frontline),
        tuple(battle.waiting),
        battle.additional_training,
        battle.soul_double_spawns,
        battle.hunter_protected,
        battle.bb_silence_turn,
        battle.training_burned,
        battle.damage_draws,
        battle.fergus_terrain,
        battle.fergus_threshold,
        battle.fergus_rotations,
        battle.steam_activations,
        battle.steam_turns,
        battle.steam_complete,
        tuple(row.passive for row in battle.reserve) if battle.rules.doomsday_devices else (),
        tuple(
            (s.hp, s.gauge, tuple(sorted(s.cooldowns.items())), tuple(s.effects))
            for s in battle.allies
        ),
        tuple(
            (
                e.form,
                s.charge,
                s.resistance_stacks,
                s.summon_pending,
                s.changed_turn,
                s.care_reward,
                tuple(s.effects),
            )
            for e, s in zip(battle.enemies, battle.opponents, strict=True)
        ),
    )


def search_team(
    encounter: Encounter,
    choices: tuple[Choice, ...],
    scenario: CombatScenario,
    spells: int,
    *,
    width: int = 5,
    roll: Roll = "low",
) -> CombatTrial | None:
    team = encounter.team(choices)
    battle = encounter.battle(team, "early", roll, spells, scenario)
    initial_hp = max(
        1,
        sum(
            enemy.hp + _break_health(enemy)
            for enemy in (
                *battle.enemies,
                *battle.reserve,
                *(enemy for wave in encounter.rules.waves for enemy in wave),
            )
        ),
    )
    frontier = [Branch(battle, (), _score(battle, initial_hp))]
    sampled = 0
    horizon = (
        LONG_COMBAT_SEARCH_TURNS
        if encounter.rules.dead_hazard
        or encounter.rules.steam_machine
        or encounter.rules.highlights_forms
        or encounter.rules.extra_two
        else STANDARD_COMBAT_TURNS
    )
    for _ in range(horizon):
        branches = []
        seen = set()
        for branch in frontier:
            branch.battle.hand()
            for target in _targets(branch.battle):
                for plan in _prep(branch.battle, target):
                    for commands in _chains(branch.battle, target, plan):
                        child = branch.battle.fork()
                        turn = replace(plan, commands=commands)
                        sampled += 1
                        try:
                            outcome = child.turn(turn)
                        except DomainError:
                            continue
                        history = (*branch.turns, outcome)
                        if child.cleared:
                            result = child.result(history)
                            verified = encounter.replay(
                                choices,
                                tuple(frame.actions for frame in history),
                                "early",
                                roll,
                                spells,
                                scenario,
                            )
                            if result != verified:
                                raise DomainError(
                                    "The selected combat sequence diverged on replay."
                                )
                            return CombatTrial(
                                choices,
                                spells,
                                tuple(range(1, len(battle.hp) + 1)),
                                result,
                                _cost(team),
                                sampled,
                                roll,
                            )
                        if not child.living or child.timed_out:
                            continue
                        signature = _signature(child)
                        if signature in seen:
                            continue
                        seen.add(signature)
                        candidate = Branch(child, history, _score(child, initial_hp))
                        branches.append(candidate)
        if not branches:
            break
        ranked = sorted(branches, key=lambda row: row.score, reverse=True)
        survival = max(branches, key=lambda row: (row.score[2], row.score[1]))
        frontier = ranked[:width]
        if survival not in frontier and width > 1:
            frontier[-1] = survival
    return None


@lru_cache(maxsize=6)
def refine_combat(
    encounter: Encounter,
    total_copies: int,
    *,
    formation_limit: int = 9,
    roll: Roll = "low",
) -> CombatTrial | None:
    trials = () if encounter.rules.wolf_game else combat_trials(encounter, total_copies)
    if encounter.rules.chains or (not trials and not encounter.rules.wolf_game):
        return None
    for i, team in enumerate(_teams(encounter, trials, formation_limit)):
        for targeting in ("spread", "focus"):
            for offset in range(2 if formation_limit > 9 else 1):
                result = search_team(
                    encounter,
                    team,
                    CombatScenario((i + offset) % 8, targeting),
                    3,
                    width=8 if formation_limit > 9 else 5,
                    roll=roll,
                )
                if result is not None:
                    return result
    return None
