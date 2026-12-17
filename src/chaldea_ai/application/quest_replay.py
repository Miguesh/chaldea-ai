"""Read-only battle scenarios and roster-wide screening for The Three Knights."""

from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import combinations, permutations
from typing import Literal
from uuid import UUID

from chaldea_ai.domain.evidence import DomainError
from chaldea_ai.domain.mechanics import NPConstants
from chaldea_ai.domain.quest_cards import (
    CARD_FACTORS,
    CombatScenario,
    Command,
    EnemyTargeting,
)
from chaldea_ai.domain.quest_replay import (
    STANDARD_BATTLE_RULES,
    Battle,
    BattleRules,
    EnemyPolicy,
    Equipment,
    Fighter,
    Member,
    Opponent,
    ReplayResult,
    Roll,
    SkillUse,
    Turn,
)

MAX_TURNS = 10
MAX_REPLAY_TURNS = 64
LONG_COMBAT_SEARCH_TURNS = 32
STANDARD_COMBAT_TURNS = 20

type RosterProfile = Literal["saved", "projected"]


@dataclass(frozen=True, slots=True)
class Choice:
    servant: UUID
    essence: UUID | None


@dataclass(frozen=True, slots=True)
class Strategy:
    team: tuple[Choice, ...]
    cost: int
    spells: int
    target_order: tuple[int, ...]
    early_evade: ReplayResult
    skip_evade: ReplayResult
    max_roll: ReplayResult


@dataclass(frozen=True, slots=True)
class Search:
    tested_copies: int
    damaging_copies: int
    support_only_copies: int
    tested_formations: int
    no_spells: Strategy | None
    command_spells: Strategy | None


@dataclass(frozen=True, slots=True)
class CombatTrial:
    team: tuple[Choice, ...]
    spells: int
    target_order: tuple[int, ...]
    result: ReplayResult
    cost: int
    sampled: int = 1
    roll: Roll = "low"


@dataclass(frozen=True, slots=True)
class Encounter:
    roster: tuple[Fighter, ...]
    equipment: tuple[Equipment, ...]
    enemies: tuple[Opponent, ...]
    constants: NPConstants
    team_cost_limit: int | None
    rules: BattleRules = STANDARD_BATTLE_RULES

    def target_orders(self) -> tuple[tuple[int, ...], ...]:
        slots = tuple(enemy.slot for enemy in self.enemies)
        if len(slots) <= 3:
            return tuple(permutations(slots))
        ascending = tuple(enemy.slot for enemy in sorted(self.enemies, key=lambda row: row.hp))
        descending = ascending[::-1]
        return tuple(
            dict.fromkeys(
                (
                    slots,
                    ascending,
                    descending,
                    *((*slots[index:], *slots[:index]) for index in range(1, len(slots))),
                )
            )
        )

    def team(self, choices: tuple[Choice, ...]) -> tuple[Member, ...]:
        fighters = {row.id: row for row in self.roster}
        equipment = {row.id: row for row in self.equipment}
        if any(
            row.servant not in fighters
            or (row.essence is not None and row.essence not in equipment)
            for row in choices
        ):
            raise DomainError("Select owned copies available for this simulation.")
        team = tuple(
            Member(fighters[row.servant], equipment[row.essence] if row.essence else None)
            for row in choices
        )
        if self.team_cost_limit is not None and _cost(team) > self.team_cost_limit:
            raise DomainError("The selected party exceeds the saved team cost.")
        return team

    def battle(
        self,
        team: tuple[Member, ...],
        policy: EnemyPolicy,
        roll: Roll,
        spells: int,
        scenario: CombatScenario | None = None,
    ) -> Battle:
        return Battle(
            team, self.enemies, self.constants, policy, roll, spells, scenario, self.rules
        )

    def replay(
        self,
        choices: tuple[Choice, ...],
        turns: tuple[Turn, ...],
        policy: EnemyPolicy,
        roll: Roll,
        spells: int,
        scenario: CombatScenario | None = None,
    ) -> ReplayResult:
        if self.rules.chains and scenario is None:
            raise DomainError("This quest needs a command-card combat scenario.")
        battle = self.battle(self.team(choices), policy, roll, spells, scenario)
        log = []
        for turn in turns:
            log.append(battle.turn(turn))
            if battle.cleared or not battle.living or battle.timed_out:
                break
        return battle.result(tuple(log))


def _cost(team: tuple[Member, ...]) -> int:
    return sum(row.fighter.cost + (row.equipment.cost if row.equipment else 0) for row in team)


def _opening_charge(equipment: Equipment | None) -> int:
    return (
        sum(effect.value for effect in equipment.effects if effect.kind == "charge")
        if equipment
        else 0
    )


def _equip_score(equipment: Equipment) -> tuple[int, int, int, UUID]:
    damage = sum(
        effect.value
        for effect in equipment.effects
        if effect.kind in {"attack", "np-damage", "arts", "buster", "quick", "power"}
    )
    return _opening_charge(equipment), damage, equipment.atk, equipment.id


def _loadouts(encounter: Encounter) -> tuple[Equipment | None, ...]:
    ranked = sorted(encounter.equipment, key=_equip_score, reverse=True)
    no_charge = [row for row in ranked if not _opening_charge(row)]
    charge = [row for row in ranked if _opening_charge(row)]
    piercing = (
        [row for row in ranked if any(effect.kind == "pierce" for effect in row.effects)][:3]
        if encounter.rules.kiyohime or encounter.rules.extra_two or encounter.rules.fergus_fields
        else []
    )
    regeneration = (
        [row for row in ranked if any(effect.kind == "regen" for effect in row.effects)][:3]
        if encounter.rules.soul_gluttony
        else []
    )
    return tuple(dict.fromkeys((None, *charge[:5], *no_charge[:3], *piercing, *regeneration)))


def _auto_turn(battle: Battle, target: int, spell_limit: int, focused: bool) -> Turn:
    skills: list[SkillUse] = []
    spells: list[int] = []
    remaining = battle.spells
    planned_gauge = [ally.gauge for ally in battle.allies]
    target_index = target - 1
    damage_dealers = [
        index for index in battle.np_users if battle.team[index].fighter.phantasm is not None
    ]
    if not damage_dealers:
        return Turn(target)

    def value(index: int) -> tuple[int, int, int]:
        fighter = battle.team[index].fighter
        assert fighter.phantasm
        affinities = tuple(battle.matchup(index, slot) for slot in range(len(battle.enemies)))
        return (
            int(fighter.phantasm.area)
            * sum(aff for (aff, _), hp in zip(affinities, battle.hp, strict=True) if hp),
            affinities[target_index][0],
            fighter.phantasm.actor.atk * fighter.phantasm.actor.multiplier,
        )

    ordered = sorted(damage_dealers, key=value, reverse=True)
    if focused:

        def matchup_score(index: int) -> int:
            fighter = battle.team[index].fighter
            assert fighter.phantasm
            return (
                battle.matchup(index, target_index)[0]
                * fighter.phantasm.actor.atk
                * fighter.phantasm.actor.multiplier
            )

        ordered = sorted(damage_dealers, key=matchup_score, reverse=True)[:1]
    ready = [
        (index, skill)
        for index in battle.able
        if not battle.allies[index].has("skill-seal")
        for member, state in ((battle.team[index], battle.allies[index]),)
        for skill in member.fighter.skills
        if not state.cooldowns.get(skill.slot)
    ]
    # Use self and party batteries before choosing where a targeted battery can unlock an NP.
    ready.sort(key=lambda row: any(effect.target == "ally" for effect in row[1].effects))
    used = set()
    for index, skill in ready:
        gains = [effect for effect in skill.effects if effect.kind == "charge"]
        if not gains:
            continue
        recipient = next((idx for idx in ordered if planned_gauge[idx] < 10_000), ordered[0])
        increments = [
            sum(
                effect.value
                for effect in gains
                if (
                    effect.target == "party"
                    or (effect.target == "self" and pos == index)
                    or (effect.target == "ally" and pos == recipient)
                    or (effect.target == "other-allies" and pos != index)
                )
                and (
                    not effect.target_traits
                    or effect.target_traits & battle.team[pos].fighter.traits
                )
            )
            for pos in range(len(planned_gauge))
        ]
        if any(increments[pos] and planned_gauge[pos] < 10_000 for pos in ordered):
            skills.append(SkillUse(index, skill.slot, recipient))
            used.add((index, skill.slot))
            planned_gauge = [
                gain + amount for gain, amount in zip(planned_gauge, increments, strict=True)
            ]
    for index in ordered:
        if planned_gauge[index] < 10_000 and remaining and len(spells) < spell_limit:
            spells.append(index)
            remaining -= 1
            planned_gauge[index] += 10_000
    firing = [index for index in ordered if planned_gauge[index] >= 10_000]
    recipient = firing[0] if firing else ordered[0]
    offensive = {"attack", "np-damage", "np-gain", "arts", "buster", "quick", "power", "flat"}
    if any(enemy.death_rate and hp for enemy, hp in zip(battle.enemies, battle.hp, strict=True)):
        offensive.add("instant-death-rate")
    if battle.rules.soul_gluttony:
        offensive.add("regen")
    for index, skill in ready:
        if (index, skill.slot) in used:
            continue
        if any(effect.kind == "dream-end" for effect in skill.effects):
            continue
        if any(
            (
                effect.kind in offensive
                and ((effect.target in {"party", "ally"} and bool(firing)) or index in firing)
            )
            or (
                effect.kind in {"sure-hit", "pierce"}
                and ((effect.target == "party" and bool(firing)) or index in firing)
            )
            for effect in skill.effects
        ):
            skills.append(SkillUse(index, skill.slot, recipient))
    return Turn(target, tuple(skills), tuple(spells), tuple(firing))


def _auto_replay(
    encounter: Encounter,
    team: tuple[Member, ...],
    order: tuple[int, ...],
    spells: int,
    *,
    policy: EnemyPolicy = "early",
    roll: Roll = "low",
    horizon: int = MAX_TURNS,
    per_turn_spells: int = 3,
    focused: bool = False,
) -> ReplayResult:
    battle = encounter.battle(team, policy, roll, spells)
    turns = []
    for _ in range(horizon):
        hp = battle.hp
        target = next(
            (slot for slot in (*order, *range(1, len(hp) + 1)) if slot <= len(hp) and hp[slot - 1]),
            None,
        )
        if target is None or battle.cleared or battle.timed_out:
            break
        turns.append(battle.turn(_auto_turn(battle, target, per_turn_spells, focused)))
    return battle.result(tuple(turns))


@lru_cache(maxsize=12)
def _shortlist(
    encounter: Encounter,
    loadouts: tuple[Equipment | None, ...],
    spells: int,
) -> tuple[Member, ...]:
    # Score after finite damage-cut uses so a fully protected opening can still seed combat teams.
    screening = replace(
        encounter,
        enemies=tuple(
            replace(
                enemy,
                resistance_stacks=0 if encounter.rules.tear_rain_turns else enemy.resistance_stacks,
                passive=tuple(
                    effect
                    for effect in enemy.passive
                    if effect.kind != "damage-cut" or effect.uses is None
                    if not (
                        (encounter.rules.tear_rain_turns or encounter.rules.training_cycle)
                        and effect.kind == "special-defense"
                    )
                    if not any(
                        rule.source == enemy.slot and effect.kind in rule.remove_from_source
                        for rule in encounter.rules.arrivals
                    )
                ),
            )
            for enemy in encounter.enemies
        ),
        rules=replace(
            encounter.rules,
            witch_summons=False,
            opening_effects=tuple(
                effect
                for effect in encounter.rules.opening_effects
                if effect.kind != "opening-np-seal"
            ),
        ),
    )
    by_slot: list[list[tuple[int, Member]]] = [[] for _ in encounter.enemies]
    balanced: list[tuple[int, Member]] = []
    changing_hp = bool(
        encounter.rules.waves
        or encounter.rules.soul_gluttony
        or (encounter.rules.refill == "hit" and encounter.rules.reinforcements)
        or any(row.guts_to or row.break_to for row in encounter.enemies)
    )
    for fighter in encounter.roster:
        if fighter.phantasm is None:
            continue
        best = [0] * len(encounter.enemies)
        choices = [Member(fighter, item) for item in loadouts]
        for member in choices:
            if (
                encounter.team_cost_limit is not None
                and _cost((member,)) > encounter.team_cost_limit
            ):
                continue
            total = 0
            for index, enemy in enumerate(encounter.enemies):
                if not enemy.hp:
                    continue
                slot = enemy.slot
                replay = _auto_replay(screening, (member,), (slot,), spells, horizon=1)
                if changing_hp:
                    damage = sum(
                        event.value or 0
                        for event in replay.turns[0].events
                        if event.kind == "damage"
                        and (fighter.phantasm.area or event.target == enemy.name)
                    )
                else:
                    damage = enemy.hp - replay.remaining_hp[index]
                total = max(
                    total, sum(enemy.hp for enemy in encounter.enemies) - sum(replay.remaining_hp)
                )
                if changing_hp and fighter.phantasm.area:
                    total = max(
                        total,
                        sum(
                            event.value or 0
                            for event in replay.turns[0].events
                            if event.kind == "damage"
                        ),
                    )
                if damage > best[index]:
                    best[index] = damage
                    by_slot[index].append((damage, member))
            if fighter.phantasm.area and total:
                balanced.append((total, member))

    def best_distinct(rows: list[tuple[int, Member]], count: int) -> list[Member]:
        best: dict[str, Member] = {}
        for _, member in sorted(
            rows, key=lambda row: (-row[0], _cost((row[1],)), row[1].fighter.id)
        ):
            best.setdefault(member.fighter.catalog_id, member)
            if len(best) >= count:
                break
        return list(best.values())

    support = []
    for fighter in encounter.roster:
        score = sum(
            effect.value if effect.kind == "charge" else effect.value * 5
            for skill in fighter.skills
            for effect in skill.effects
            if effect.target != "self" and effect.kind in {"charge", "attack", "np-damage"}
        )
        if score:
            support.append((score, Member(fighter, None)))
    return tuple(
        dict.fromkeys(
            (
                *(member for rows in by_slot for member in best_distinct(rows, 3)),
                *best_distinct(balanced, 2),
                *best_distinct(support, 2),
            )
        )
    )


def _formation_equipment(
    members: tuple[Member, ...],
    loadouts: tuple[Equipment | None, ...],
    *,
    preserve_charge: bool,
) -> tuple[Member, ...]:
    used = set()
    result = []
    for member in members:
        item = member.equipment
        if item is not None and item.id in used:
            opening = _opening_charge(item)
            remaining = (
                row
                for row in loadouts
                if row is not None
                and row.id not in used
                and (not preserve_charge or _opening_charge(row) >= opening)
            )
            item = (
                next(remaining, None)
                if preserve_charge
                else min(
                    remaining, key=lambda row: abs(_opening_charge(row) - opening), default=None
                )
            )
        if item:
            used.add(item.id)
        result.append(Member(member.fighter, item))
    return tuple(result)


def _best(
    encounter: Encounter,
    loadouts: tuple[Equipment | None, ...],
    spells: int,
) -> tuple[Strategy | None, int]:
    shortlist = _shortlist(encounter, loadouts, spells)
    best: (
        tuple[
            tuple[int, int, int, int], tuple[Member, ...], tuple[int, ...], int, bool, ReplayResult
        ]
        | None
    ) = None
    count = 0
    for size in range(1, 4):
        for members in combinations(shortlist, size):
            if len({row.fighter.catalog_id for row in members}) != size:
                continue
            if not any(row.fighter.phantasm for row in members):
                continue
            teams = dict.fromkeys(
                _formation_equipment(members, loadouts, preserve_charge=preserve)
                for preserve in (True, False)
            )
            for team in teams:
                cost = _cost(team)
                if encounter.team_cost_limit is not None and cost > encounter.team_cost_limit:
                    continue
                count += 1
                for order in encounter.target_orders():
                    policies = (
                        ((2, False), (3, False), (1, True)) if spells else ((0, False), (0, True))
                    )
                    for per_turn, focused in policies:
                        replay = _auto_replay(
                            encounter,
                            team,
                            order,
                            spells,
                            per_turn_spells=per_turn,
                            focused=focused,
                        )
                        used = sum(len(turn.actions.spells) for turn in replay.turns)
                        hp = 0 if replay.cleared else sum(replay.remaining_hp) + replay.reserve_hp
                        key = (hp, replay.enemy_rounds, used, cost)
                        if best is None or key < best[0]:
                            best = (key, team, order, per_turn, focused, replay)
    if best is None:
        return None, count
    _, team, order, per_turn, focused, replay = best
    return Strategy(
        tuple(Choice(row.fighter.id, row.equipment.id if row.equipment else None) for row in team),
        _cost(team),
        spells,
        order,
        replay,
        _auto_replay(
            encounter, team, order, spells, policy="skip", per_turn_spells=per_turn, focused=focused
        ),
        _auto_replay(
            encounter, team, order, spells, roll="high", per_turn_spells=per_turn, focused=focused
        ),
    ), count


@lru_cache(maxsize=6)
def search(encounter: Encounter, total_copies: int) -> Search:
    damaging = sum(row.phantasm is not None for row in encounter.roster)
    if encounter.rules.chains:
        return Search(total_copies, damaging, len(encounter.roster) - damaging, 0, None, None)
    loadouts = _loadouts(encounter)
    no_spells, basic_count = _best(encounter, loadouts, 0)
    spells, spell_count = _best(encounter, loadouts, 3)
    return Search(
        total_copies,
        damaging,
        len(encounter.roster) - damaging,
        basic_count + spell_count,
        no_spells,
        spells,
    )


def _combat_turn(
    battle: Battle, target: int, focused: bool, spell_limit: int | None = None
) -> Turn:
    menu = battle.player_turns % 4
    training = battle.rules.training_cycle and menu < 3
    base = (
        Turn(target)
        if training
        else _auto_turn(
            battle, target, (1 if focused else 3) if spell_limit is None else spell_limit, focused
        )
    )
    slots = battle.able
    shell_damage = tuple(state.magnitude("poison-retaliation") for state in battle.opponents)
    if any(shell_damage):
        nps = tuple(
            index
            for index in base.nps
            if (
                sum(shell_damage)
                if (np := battle.team[index].fighter.phantasm) and np.area
                else shell_damage[target - 1]
            )
            < (battle.allies[index].hp or 0)
        )
        base = replace(base, nps=nps, spells=tuple(index for index in base.spells if index in nps))
    likely_np = any(
        state.hp and (spec := enemy.combat) is not None and spec.charges == state.charge
        for state, enemy in zip(battle.opponents, battle.enemies, strict=True)
    )
    defensive = []
    for index in slots:
        fighter, state = battle.team[index].fighter, battle.allies[index]
        if state.has("skill-seal"):
            continue
        for skill in fighter.skills:
            if state.cooldowns.get(skill.slot) or any(
                use.actor == index and use.slot == skill.slot for use in base.skills
            ):
                continue
            protect = likely_np and any(
                effect.kind in {"defense", "invincible", "special-invincible", "evade"}
                for effect in skill.effects
            )
            recover = (
                state.hp is not None
                and state.max_hp is not None
                and (
                    3 * state.hp < 2 * state.max_hp
                    and any(effect.kind == "heal" for effect in skill.effects)
                )
            )
            detox = (
                battle.rules.lethal_poison
                and any(battle.allies[ally].magnitude("poison") >= 1000 for ally in slots)
                and any(effect.kind == "cleanse" for effect in skill.effects)
            )
            if protect or recover or detox:
                recipient = min(slots, key=lambda position: battle.allies[position].hp or 0)
                defensive.append(SkillUse(index, skill.slot, recipient))
    commands = [Command(index, "np") for index in base.nps]
    if likely_np:
        support = next(
            (
                index
                for index in battle.np_users
                if battle.team[index].fighter.support_np is not None
                and battle.allies[index].gauge >= 10_000
            ),
            None,
        )
        if support is not None:
            commands = [Command(support, "np"), *commands[:2]]
    skills = (*base.skills, *defensive)
    cards = tuple(card for card in battle.hand(skills) if card.actor in battle.card_users)
    if len(commands) == 3:
        return replace(base, skills=skills, nps=(), commands=tuple(commands))

    def score(command: Command, position: int) -> int:
        row = battle.team[command.actor]
        fighter = row.fighter
        stats = fighter.combat
        assert stats is not None and command.card != "np"
        attack, refund = CARD_FACTORS[command.card][position]
        affinity, attr = battle.matchup(command.actor, target - 1)
        pressure = affinity * attr * attack * stats.atk // 1_000_000
        fill = stats.face(command.card).rate * refund * len(stats.face(command.card).hits)
        bonus = 5000 if training and command.card == ("quick", "arts", "buster")[menu] else 0
        return pressure + bonus + (fill // (18 if focused else 45) if fighter.phantasm else 0)

    faces = tuple(Command(card.actor, card.color) for card in cards)
    order = sorted(faces, key=lambda card: score(card, 2), reverse=True)
    if commands and battle.opponents[target - 1].has("invincible"):
        blocker = next(
            (card for card in order if not battle.allies[card.actor].has("pierce")),
            None,
        )
        if blocker and not battle.allies[commands[0].actor].has("pierce"):
            order.remove(blocker)
            commands.insert(0, blocker)
    commands.extend(order[: 3 - len(commands)])
    return replace(base, skills=skills, nps=(), commands=tuple(commands))


def _combat_attempt(
    encounter: Encounter,
    choices: tuple[Choice, ...],
    order: tuple[int, ...],
    spells: int,
    scenario: CombatScenario,
    focused: bool,
    roll: Roll = "low",
) -> CombatTrial:
    team = encounter.team(choices)
    battle = encounter.battle(team, "early", roll, spells, scenario)
    turns = []
    horizon = MAX_TURNS
    if encounter.rules.dead_hazard:
        horizon = LONG_COMBAT_SEARCH_TURNS
    elif encounter.rules.tear_rain_turns or encounter.rules.training_cycle:
        horizon = STANDARD_COMBAT_TURNS
    for _ in range(horizon):
        hp = battle.hp
        alive = tuple(
            slot
            for slot in dict.fromkeys((*order, *range(1, len(hp) + 1)))
            if slot <= len(hp) and hp[slot - 1]
        )
        target = next(
            (slot for slot in alive if not battle.opponents[slot - 1].has("poison-retaliation")),
            alive[0] if alive else None,
        )
        if alive and encounter.rules.tear_rain_turns and not focused:
            target = max(
                alive,
                key=lambda slot: (
                    battle.opponents[slot - 1].resistance_stacks,
                    battle.hp[slot - 1],
                ),
            )
        requested_form = encounter.rules.victory_form
        gate = encounter.rules.reinforcement_gate
        if requested_form or gate:
            target = next(
                (
                    slot
                    for form in (requested_form, gate)
                    if form
                    for slot in alive
                    if battle.enemies[slot - 1].form == form
                ),
                target,
            )
        if target is None or battle.cleared or not battle.living or battle.timed_out:
            break
        actions = (
            _chain_turn(battle, target)
            if encounter.rules.chains
            else _combat_turn(battle, target, focused)
        )
        turns.append(battle.turn(actions))
    return CombatTrial(choices, spells, order, battle.result(tuple(turns)), _cost(team), roll=roll)


def _chain_turn(battle: Battle, target: int) -> Turn:
    hand = tuple(card for card in battle.hand() if card.actor in battle.card_users)
    options: list[tuple[int, int, tuple[Command, ...], tuple[int, ...]]] = []
    for color in sorted(battle.rules.chains - battle.chain_progress):
        commands = [Command(card.actor, card.color) for card in hand if card.color == color]
        pending_seals: list[int] = []
        for index in battle.np_users:
            if len(commands) >= 3:
                break
            fighter = battle.team[index].fighter
            np = fighter.phantasm or fighter.support_np
            if np is not None and np.card == color:
                if battle.allies[index].gauge < 10_000:
                    if len(pending_seals) >= battle.spells or len(pending_seals) == 1:
                        continue
                    pending_seals.append(index)
                commands.append(Command(index, "np"))
        if len(commands) >= 3:
            rarity = sum(
                fighter.combat.deck.count(color)
                for row in battle.team
                if (fighter := row.fighter).combat is not None
            )
            options.append((len(pending_seals), rarity, tuple(commands[:3]), tuple(pending_seals)))
    if options:
        _, _, chosen, seals = min(options, key=lambda row: row[:2])
    else:
        chosen = tuple(
            Command(card.actor, card.color)
            for card in sorted(hand, key=lambda card: card.color != "arts")[:3]
        )
        seals = ()
    skills = []
    for index in battle.able:
        row, state = battle.team[index], battle.allies[index]
        if state.has("skill-seal"):
            continue
        margin = (state.hp or 0) * 2 < (state.max_hp or 0)
        for skill in row.fighter.skills:
            if not state.cooldowns.get(skill.slot) and any(
                effect.kind in {"evade", "invincible", "special-invincible", "defense"}
                or (margin and effect.kind == "heal")
                for effect in skill.effects
            ):
                recipient = min(battle.living, key=lambda slot: battle.allies[slot].hp or 0)
                skills.append(SkillUse(index, skill.slot, recipient))
    return Turn(target, tuple(skills), seals, commands=chosen)


def _chain_formations(encounter: Encounter) -> tuple[tuple[Choice, ...], ...]:
    def protection(row: Fighter) -> int:
        assert row.combat is not None
        affinity = row.combat.incoming[0][0]
        skills = sum(
            effect.kind in {"evade", "invincible", "special-invincible", "defense", "heal"}
            for skill in row.skills
            for effect in skill.effects
        )
        return row.combat.hp * 1000 // max(affinity, 100) + skills * 2000

    colors = tuple(sorted(encounter.rules.chains))
    groups: dict[tuple[int, ...], dict[str, Fighter]] = {}
    for row in encounter.roster:
        if row.combat is None:
            continue
        shape = tuple(row.combat.deck.count(color) for color in colors)
        group = groups.setdefault(shape, {})
        current = group.get(row.catalog_id)
        if current is None or protection(row) > protection(current):
            group[row.catalog_id] = row
    candidates = []
    for group in groups.values():
        candidates.extend(sorted(group.values(), key=protection, reverse=True)[:3])
    armor = sorted(encounter.equipment, key=lambda row: (-row.hp, row.cost, row.id))[:3]
    lineups = []
    for trio in combinations(candidates, 3):
        team = tuple(
            Member(fighter, item)
            for fighter, item in zip(trio, (*armor, None, None, None)[:3], strict=True)
        )
        if encounter.team_cost_limit is not None and _cost(team) > encounter.team_cost_limit:
            team = tuple(Member(fighter, None) for fighter in trio)
            if _cost(team) > encounter.team_cost_limit:
                continue
        count = [
            sum(row.fighter.combat.deck.count(color) for row in team if row.fighter.combat)
            for color in colors
        ]
        if min(count) < 3:
            continue
        choices = tuple(
            Choice(row.fighter.id, row.equipment.id if row.equipment else None) for row in team
        )
        lineups.append((min(count), sum(protection(row.fighter) for row in team), choices))
    ranked = sorted(lineups, key=lambda row: row[:2], reverse=True)
    return tuple(
        lineup
        for _, _, choices in ranked[:8]
        for lineup in (choices, (choices[1], choices[2], choices[0]), choices[::-1])
    )


def _trial_formations(
    encounter: Encounter,
    seeds: tuple[Strategy | None, ...],
    spells: int,
) -> tuple[tuple[Choice, ...], ...]:
    options = [row.team for row in seeds if row is not None]
    loadouts = _loadouts(encounter)
    members = tuple(
        member
        for member in _shortlist(encounter, loadouts, spells)
        if member.fighter.combat is not None
    )

    def damage(member: Member, slot: int) -> int:
        np = member.fighter.phantasm
        if np is None:
            return 0
        affinity, attr = member.fighter.affinities[slot]
        atk = np.actor.atk + (member.equipment.atk if member.equipment else 0)
        return atk * np.actor.multiplier * np.actor.card_damage * affinity * attr // 10**12

    scores = {
        member: tuple(damage(member, slot) for slot in range(len(encounter.enemies)))
        for member in members
    }
    groups = (
        team
        for team in combinations(members, 3)
        if len({row.fighter.catalog_id for row in team}) == 3
    )
    ordered = sorted(
        groups,
        key=lambda group: sum(
            min(enemy.hp, max(scores[row][slot] for row in group))
            for slot, enemy in enumerate(encounter.enemies)
        ),
        reverse=True,
    )
    seen = {frozenset(item.servant for item in row) for row in options}
    for group in ordered:
        ids = frozenset(row.fighter.id for row in group)
        if ids in seen:
            continue
        team = _formation_equipment(group, loadouts, preserve_charge=False)
        if encounter.team_cost_limit is not None and _cost(team) > encounter.team_cost_limit:
            continue
        options.append(
            tuple(
                Choice(row.fighter.id, row.equipment.id if row.equipment else None) for row in team
            )
        )
        seen.add(ids)
        if len(options) >= 7:
            break
    return tuple(
        row
        for row in dict.fromkeys(options)
        if all(member.fighter.combat is not None for member in encounter.team(row))
    )


@lru_cache(maxsize=6)
def combat_trials(encounter: Encounter, total_copies: int) -> tuple[CombatTrial, ...]:
    if any(enemy.hp and enemy.combat is None for enemy in encounter.enemies):
        return ()
    modes: tuple[EnemyTargeting, ...] = ("spread", "focus")
    if encounter.rules.chains:
        teams = _chain_formations(encounter)
        if not teams:
            return ()
        return tuple(
            replace(
                min(
                    (
                        _combat_attempt(
                            encounter, team, (1,), budget, CombatScenario(seed, mode), True
                        )
                        for team in teams
                        for seed in range(8)
                    ),
                    key=lambda trial: (
                        not trial.result.cleared,
                        -len(trial.result.turns[-1].chains_completed),
                        trial.result.defeated,
                        len(trial.result.turns),
                        sum(len(turn.actions.spells) for turn in trial.result.turns),
                        -sum(hp or 0 for hp in trial.result.turns[-1].ally_hp),
                    ),
                ),
                sampled=len(teams) * 8,
            )
            for budget in (0, 3)
            for mode in modes
        )
    results = search(encounter, total_copies)
    orders = encounter.target_orders()
    trials = []
    for strategy in (results.no_spells, results.command_spells):
        if strategy is None:
            continue
        teams = _trial_formations(
            encounter, (results.no_spells, results.command_spells), strategy.spells
        )
        if not teams:
            continue
        for mode in modes:
            pool = (
                _combat_attempt(
                    encounter,
                    team,
                    order,
                    strategy.spells,
                    CombatScenario(seed, mode),
                    focused,
                )
                for team in teams
                for order in orders
                for seed in (0, 1, 2, 3)
                for focused in (True, False)
            )
            best = min(
                pool,
                key=lambda trial: (
                    not trial.result.cleared,
                    trial.result.defeated,
                    0
                    if trial.result.cleared
                    else sum(trial.result.remaining_hp) + trial.result.reserve_hp,
                    trial.result.enemy_rounds,
                    sum(len(turn.actions.spells) for turn in trial.result.turns),
                    -sum(hp or 0 for hp in trial.result.turns[-1].ally_hp),
                ),
            )
            trials.append(replace(best, sampled=len(teams) * len(orders) * 8))
    return tuple(trials)
