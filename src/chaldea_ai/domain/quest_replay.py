"""Deterministic turn replay for reviewed quest mechanics."""

from collections import Counter, deque
from copy import copy
from dataclasses import dataclass, field, replace
from random import Random
from typing import Literal
from uuid import UUID

from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import DomainError
from chaldea_ai.domain.mechanics import (
    CardBonuses,
    Modifiers,
    NPActor,
    NPConstants,
    NPTarget,
    np_range,
    refund_per_hit,
)
from chaldea_ai.domain.quest_cards import (
    CARD_FACTORS,
    Card,
    CardType,
    Color,
    Combatant,
    CombatScenario,
    Command,
    Deck,
    EnemyAttack,
)

type EffectKind = Literal[
    "charge",
    "attack",
    "arts",
    "buster",
    "quick",
    "np-damage",
    "np-damage-boost",
    "np-gain",
    "power",
    "flat",
    "defense",
    "evade",
    "sure-hit",
    "pierce",
    "critical-rate",
    "critical-damage",
    "invincible",
    "special-invincible",
    "heal",
    "cleanse",
    "cleanse-dot",
    "poison",
    "stun",
    "charm",
    "chance-evade",
    "guardian-face-exposure",
    "guardian-hunted",
    "guardian-charmed",
    "mental-immunity",
    "charm-resistance",
    "neutral-defender",
    "neutral-defense",
    "regen-stars",
    "serpent-venom",
    "tactical-np-used",
    "terror",
    "medb-charm-vulnerability",
    "hera-boar-delay",
    "hera-hydra-delay",
    "immobilization-immune",
    "terrain-buff-block",
    "terrain-np-seal",
    "contract-assassin",
    "contract-debt",
    "contract-good",
    "retire",
    "retire-after-turn",
    "end-turn-drain",
    "dream-end",
    "guts",
    "ignore-defense",
    "burn",
    "skill-seal",
    "np-seal",
    "opening-np-seal",
    "taunt",
    "special-defense",
    "np-resist",
    "critical-resist",
    "extra-enemy-action",
    "crown-mantra",
    "death-immune",
    "instant-death-rate",
    "absorb-ally-np",
    "mental-resist",
    "wisdom-power",
    "wisdom-drain",
    "spirit-boredom",
    "spirit-interest",
    "spirit-annoyance",
    "spirit-cooldown",
    "salon-nails",
    "salon-fangs",
    "salon-hair",
    "salon-guts",
    "steam-vent",
    "steam-analysis",
    "steam-attack-down",
    "steam-np-down",
    "steam-burn",
    "poison-retaliation",
    "shell-poison",
    "pistol-poison",
    "max-hp",
    "regen",
    "regen-np",
    "cooldown",
    "enemy-charge",
    "hp-loss",
    "damage-cut",
    "on-hit-atk-down",
    "on-hit-def-down",
    "buff-block",
    "arts-resist",
    "buster-resist",
    "quick-resist",
    "poison-amplify",
    "burn-amplify",
    "diorama-white-dress",
    "curse",
    "curse-amplify",
    "curse-on-defeat",
    "debuff-immune",
    "remove-defense-buffs",
    "remove-avoidance",
    "caster-affinity",
    "infection",
    "infection-immunity",
    "infection-amplify",
    "heal-rate",
    "heal-when-hit",
    "redraw-own-cards",
]
type Target = Literal["self", "party", "ally", "other-allies", "enemy", "enemies"]
type EnemyPolicy = Literal["early", "skip"]
type Roll = Literal["low", "high", "seeded"]
type DeathChecks = tuple[tuple[int, frozenset[int]], ...]

_CARD_RESISTANCE: dict[Color, EffectKind] = {
    "arts": "arts-resist",
    "buster": "buster-resist",
    "quick": "quick-resist",
}

_NON_POSITIVE_EFFECTS = frozenset(
    (
        "buff-block",
        "charm",
        "guardian-charmed",
        "terrain-buff-block",
        "terrain-np-seal",
        "terror",
        "medb-charm-vulnerability",
        "hera-boar-delay",
        "hera-hydra-delay",
        "burn",
        "burn-amplify",
        "curse",
        "curse-amplify",
        "curse-on-defeat",
        "hp-loss",
        "infection",
        "infection-amplify",
        "opening-np-seal",
        "np-seal",
        "pistol-poison",
        "poison",
        "poison-amplify",
        "shell-poison",
        "skill-seal",
        "steam-attack-down",
        "steam-np-down",
        "steam-burn",
        "stun",
    )
)


@dataclass(frozen=True, slots=True)
class Effect:
    kind: EffectKind
    value: int = 0
    turns: int | None = None
    uses: int | None = None
    target: Target = "self"
    traits: frozenset[int] = frozenset()
    progresses_on_enemy_action: bool = False
    unremovable: bool = False
    target_traits: frozenset[int] = frozenset()
    chance: int = 1000

    @property
    def positive(self) -> bool:
        return self.value >= 0 and self.kind not in _NON_POSITIVE_EFFECTS


@dataclass(frozen=True, slots=True)
class Skill:
    slot: int
    name: str
    cooldown: int
    effects: tuple[Effect, ...]


@dataclass(frozen=True, slots=True)
class Phantasm:
    name: str
    actor: NPActor
    card: Literal["arts", "buster", "quick"]
    area: bool
    ignore_defense: bool
    before: tuple[tuple[Effect, ...], ...]
    after: tuple[tuple[Effect, ...], ...]
    bonus_trait: int | None = None
    bonus: tuple[int, ...] = ()
    dispel_before: frozenset[EffectKind] = frozenset()
    dispel_after: frozenset[EffectKind] = frozenset()
    extra_multiplier: tuple[int, ...] = (0, 0, 0, 0, 0)
    instant_before: tuple[DeathChecks, ...] = ((), (), (), (), ())
    instant_after: tuple[DeathChecks, ...] = ((), (), (), (), ())


@dataclass(frozen=True, slots=True)
class SupportNP:
    name: str
    card: Color
    effects: tuple[tuple[Effect, ...], ...]


@dataclass(frozen=True, slots=True)
class FormAffinity:
    key: str
    outgoing: tuple[int, int]
    incoming: tuple[int, int]


@dataclass(frozen=True, slots=True)
class Fighter:
    id: UUID
    catalog_id: str
    name: str
    cost: int
    cap: int
    skills: tuple[Skill, ...]
    phantasm: Phantasm | None
    passive: tuple[Effect, ...]
    affinities: tuple[tuple[int, int], ...]
    combat: Combatant | None = None
    support_np: SupportNP | None = None
    alternate_forms: tuple[FormAffinity, ...] = ()
    traits: frozenset[int] = frozenset()
    death_rate: int = 0


@dataclass(frozen=True, slots=True)
class Equipment:
    id: UUID
    name: str
    cost: int
    atk: int
    effects: tuple[Effect, ...]
    hp: int = 0


@dataclass(frozen=True, slots=True)
class Member:
    fighter: Fighter
    equipment: Equipment | None


@dataclass(frozen=True, slots=True)
class EnemyAura:
    hp: int = 0
    attack: int = 0
    critical: int = 0
    charge: int = 0


@dataclass(frozen=True, slots=True)
class EnemyCycle:
    period: int
    name: str
    allies: tuple[Effect, ...] = ()
    enemies: tuple[Effect, ...] = ()
    first_turn: bool = False
    after_actions: bool = False
    offset: int = 0


@dataclass(frozen=True, slots=True)
class Opponent:
    slot: int
    name: str
    hp: int
    traits: frozenset[int]
    defeat: Effect | None
    response: tuple[Effect, ...] = ()
    combat: EnemyAttack | None = None
    attribute: str = "human"
    fracture: Color | None = None
    seal: tuple[Effect, ...] = ()
    form: str = ""
    transform: "Transformation | None" = None
    np_buffs: tuple[Effect, ...] = ()
    heal_party: int = 0
    stances: tuple[Effect, ...] = ()
    passive: tuple[Effect, ...] = ()
    stance_requires_ally: bool = False
    class_name: str = ""
    starts_charged: bool = False
    attack_aura: Effect | None = None
    priority_matchup: bool = False
    resistance_stacks: int = 0
    resistance_per_stack: int = 0
    remove_stacks_on_defeat: int = 0
    np_debuffs: tuple[Effect, ...] = ()
    defeat_effects: tuple[Effect, ...] = ()
    defeat_recipient: str | None = None
    avoids_targets: frozenset[str] = frozenset()
    summon_chance: int = 0
    summon_chance_growth: int = 0
    summon_growth_limit: int = 0
    charge_reaction: bool = False
    normal_debuffs: tuple[Effect, ...] = ()
    remove_poison_on_defeat: bool = False
    prefers_poisoned: bool = False
    np_charge_loss: int = 0
    siege_threshold: int = 0
    disrupt_hp: int = 0
    np_ignore_defense: bool = False
    np_dispel_defense: bool = False
    aura: EnemyAura = EnemyAura()
    cycles: tuple[EnemyCycle, ...] = ()
    np_after: tuple[Effect, ...] = ()
    withdraw_on_guts: bool = False
    guts_buffs: tuple[Effect, ...] = ()
    defeat_ally_hp_loss: int = 0
    normal_buffs: tuple[Effect, ...] = ()
    guts_buffs_turn_limit: int | None = None
    defeat_frontline: tuple[Effect, ...] = ()
    np_before: tuple[Effect, ...] = ()
    np_bonus_trait: tuple[int, int] | None = None
    np_dispel_all: bool = False
    break_to: "Opponent | None" = None
    infection: int = 0
    infection_party: bool = False
    treatment: int = 0
    unburned: tuple[Effect, ...] = ()
    defeat_ally_effects: tuple[Effect, ...] = ()
    ward_retaliation: Effect | None = None
    appetite: tuple[int, int] | None = None
    guts_to: "Opponent | None" = None
    np_self_hp_loss: int = 0
    normal_max_hp_loss: int = 0
    np_is_extra: bool = False
    death_rate: int = 0


@dataclass(frozen=True, slots=True)
class Transformation:
    destination: Opponent
    threshold: int
    effects: tuple[Effect, ...] = ()


@dataclass(frozen=True, slots=True)
class EnemySacrifice:
    leader_slot: int
    tribute_traits: frozenset[int]
    charge_trait: int
    charge: int
    taunt_traits: frozenset[int]
    effects: tuple[Effect, ...]


@dataclass(frozen=True, slots=True)
class TimedArrival:
    turn: int
    source: int
    opponent: Opponent
    remove_from_source: frozenset[EffectKind] = frozenset()
    alternate: Opponent | None = None
    alternate_if: frozenset[int] = frozenset()


@dataclass(frozen=True, slots=True)
class OpeningField:
    trait: int
    name: str
    allies: tuple[Effect, ...] = ()
    enemies: tuple[Effect, ...] = ()


@dataclass(frozen=True, slots=True)
class BattleRules:
    reinforcements: tuple[Opponent, ...] = ()
    refill: Literal["hit", "round", "summon"] = "hit"
    repeat_reinforcements: bool = False
    victory_slot: int | None = None
    health_bonus_servants: frozenset[str] = frozenset()
    health_bonus: int = 0
    chains: frozenset[Color] = frozenset()
    card_locks: tuple[tuple[int, int], ...] = ()
    turn_limit: int | None = None
    enemy_actions: int = 3
    waves: tuple[tuple[Opponent, ...], ...] = ()
    field_wave: int | None = None
    field_servants: frozenset[str] = frozenset()
    field_effects: tuple[Effect, ...] = ()
    opening_effects: tuple[Effect, ...] = ()
    lethal_poison: bool = False
    sacrifice: EnemySacrifice | None = None
    lancer_advantage_traits: frozenset[int] = frozenset()
    arrivals: tuple[TimedArrival, ...] = ()
    opening_fields: tuple[OpeningField, ...] = ()
    reinforcement_gate: str | None = None
    victory_form: str | None = None
    tear_rain_turns: frozenset[int] = frozenset()
    training_cycle: bool = False
    town_rules: bool = False
    wave_slots: int = 0
    doomsday_devices: bool = False
    forbidden_tome: bool = False
    soul_keystone: bool = False
    dead_hazard: bool = False
    oni_arms: bool = False
    little_king: bool = False
    witch_summons: bool = False
    wolf_game: bool = False
    kiyohime: bool = False
    fionn_guardian: bool = False
    chivalry: bool = False
    centaur_bride: bool = False
    fergus_fields: bool = False
    contract_demands: tuple[Opponent, ...] = ()
    serpent_kings: bool = False
    extra_two: bool = False
    tactical_teachings: bool = False
    forest_queen: bool = False
    martial_might: bool = False
    cursed_mansion: bool = False
    lethal_dot: bool = False
    soul_dream: bool = False
    beach_medb: bool = False
    soul_gluttony: Opponent | None = None
    laboratory: bool = False
    hera: bool = False
    chicken_counter: bool = False
    focus_reinforcements: tuple[Opponent, ...] = ()
    army_attack_on_charge: bool = False
    deadly_fang: bool = False
    shining_crown: bool = False
    divine_wisdom: bool = False
    storm_arrival: Opponent | None = None
    bored_spirits: bool = False
    chimera_hunger: tuple[Opponent, Opponent] | None = None
    book_stories: bool = False
    dragon_salon: bool = False
    steam_machine: Opponent | None = None
    highlights_forms: tuple[tuple[Opponent, ...], ...] = ()


STANDARD_BATTLE_RULES = BattleRules()


@dataclass(frozen=True, slots=True)
class SkillUse:
    actor: int
    slot: int
    recipient: int | None = None


@dataclass(frozen=True, slots=True)
class Turn:
    target: int = 1
    skills: tuple[SkillUse, ...] = ()
    spells: tuple[int, ...] = ()
    nps: tuple[int, ...] = ()
    commands: tuple[Command, ...] = ()
    healing_spells: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Event:
    kind: str
    actor: str
    target: str = ""
    name: str = ""
    value: int | None = None
    remaining: int | None = None


@dataclass(frozen=True, slots=True)
class Active:
    kind: EffectKind
    value: int
    turns: int | None
    uses: int | None
    traits: frozenset[int]
    unremovable: bool = False


@dataclass(slots=True)
class State:
    effects: list[Active] = field(default_factory=list)

    def add(self, effect: Effect) -> None:
        self.effects.append(
            Active(
                effect.kind,
                effect.value,
                effect.turns,
                effect.uses,
                effect.traits,
                effect.unremovable,
            )
        )

    def magnitude(self, kind: EffectKind, traits: frozenset[int] = frozenset()) -> int:
        return sum(
            item.value
            for item in self.effects
            if item.kind == kind and (not item.traits or item.traits & traits)
        )

    def has(self, kind: EffectKind) -> bool:
        return any(item.kind == kind for item in self.effects)

    def consume(self, kind: EffectKind) -> None:
        for index in reversed(range(len(self.effects))):
            effect = self.effects[index]
            if effect.kind == kind and effect.uses is not None:
                if effect.uses == 1:
                    del self.effects[index]
                else:
                    self.effects[index] = replace(effect, uses=effect.uses - 1)

    def evade(self, bypass: bool, pierce: bool = False) -> Active | None:
        blocking = {"special-invincible"}
        if not pierce:
            blocking.add("invincible")
            if not bypass:
                blocking.add("evade")
        # A duration-based Evade can cover an attack without spending a limited-use buff.
        timed = next(
            (item for item in self.effects if item.kind in blocking and item.uses is None), None
        )
        if timed is not None:
            return timed
        for index, item in enumerate(self.effects):
            if item.kind in blocking and item.uses is not None:
                remaining = replace(item, uses=item.uses - 1)
                if remaining.uses == 0:
                    del self.effects[index]
                else:
                    self.effects[index] = remaining
                return remaining
        return None

    def damage_cut(self) -> int:
        result = 0
        for position in reversed(range(len(self.effects))):
            effect = self.effects[position]
            if effect.kind != "damage-cut":
                continue
            result += effect.value
            if effect.uses == 1:
                del self.effects[position]
            elif effect.uses is not None:
                self.effects[position] = replace(effect, uses=effect.uses - 1)
        return result

    def tick(self) -> None:
        self.effects[:] = [
            item if item.turns is None else replace(item, turns=item.turns - 1)
            for item in self.effects
            if item.turns != 1
        ]


@dataclass(slots=True)
class AllyState(State):
    gauge: int = 0
    cooldowns: dict[int, int] = field(default_factory=dict)
    hp: int | None = None
    max_hp: int | None = None


@dataclass(slots=True)
class EnemyState(State):
    hp: int = 0
    responded: bool = False
    charge: int = 0
    fractures: int = 0
    primed: bool = False
    resistance_stacks: int = 0
    max_hp: int = 0
    summon_attempts: int = 0
    summon_pending: bool = False
    siege: int = 0
    aura_hp: int = 0
    dry: bool = False
    last_enemy: bool = False
    breaking: bool = False
    changed_turn: int | None = None
    care_reward: int = 0


@dataclass(frozen=True, slots=True)
class TurnResult:
    actions: Turn
    events: tuple[Event, ...]
    hp: tuple[int, ...]
    gauge: tuple[int, ...]
    cooldowns: tuple[dict[int, int], ...]
    allies: tuple[tuple[Active, ...], ...]
    enemies: tuple[tuple[Active, ...], ...]
    ally_hp: tuple[int | None, ...] = ()
    enemy_charge: tuple[int, ...] = ()
    hand: tuple[Card, ...] = ()
    fractures: tuple[int, ...] = ()
    enemy_names: tuple[str, ...] = ()
    reserve_count: int | None = 0
    enemy_resistance: tuple[int, ...] = ()
    target_name: str = ""
    chains_completed: tuple[Color, ...] = ()
    locked_cards: tuple[int, ...] = ()
    wave: int = 1
    reserve_positions: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class ReplayResult:
    turns: tuple[TurnResult, ...]
    remaining_hp: tuple[int, ...]
    cleared: bool
    enemy_rounds: int
    defeated: bool = False
    combat: CombatScenario | None = None
    reserve_hp: int = 0
    timed_out: bool = False


class Battle:
    def __init__(
        self,
        team: tuple[Member, ...],
        enemies: tuple[Opponent, ...],
        constants: NPConstants,
        policy: EnemyPolicy,
        roll: Roll,
        spells: int,
        combat: CombatScenario | None = None,
        rules: BattleRules = STANDARD_BATTLE_RULES,
    ) -> None:
        limit = 6 if combat else 3
        if not 1 <= len(team) <= limit or len({row.fighter.catalog_id for row in team}) != len(
            team
        ):
            raise DomainError(f"Choose up to {limit} different owned Servants.")
        ce_ids = [row.equipment.id for row in team if row.equipment]
        if len(ce_ids) != len(set(ce_ids)):
            raise DomainError("Each equipped Craft Essence must be a different owned copy.")
        self.team = team
        self.frontline = list(range(min(3, len(team))))
        self.waiting = deque(range(3, len(team)))
        self.enemies = list(enemies)
        self.rules = rules
        self.reserve = deque(
            ()
            if rules.soul_keystone or rules.oni_arms or rules.witch_summons or rules.soul_dream
            else rules.focus_reinforcements
            if rules.focus_reinforcements and combat is not None and combat.targeting == "focus"
            else rules.reinforcements
        )
        self.pending_waves = deque(rules.waves)
        self.wave = 1
        self.wave_start_turn = 0
        self.player_turns = 0
        self.chain_progress: set[Color] = set()
        self.defeated_forms: set[str] = set()
        self.timed_out = False
        self.exam_hit = False
        self.additional_training = 0
        self.chicken_calls = 0
        self.soul_double_spawns = 0
        self.hunter_protected = False
        self.knight_formation = ""
        self.fergus_terrain = 0
        self.fergus_threshold = 0
        self.fergus_rotations = 0
        self.fergus_cast = False
        self.serpent_blessing = False
        self.bb_silence_turn = -3
        self.training_burned = False
        self.dream_souls = 0
        self.gluttony_called = False
        self.hera_finished = False
        self.hera_revives = 0
        self.hera_opening: tuple[Event, ...] = ()
        self.kiyohime_anger = False
        self.steam_activations = 0
        self.steam_turns = 0
        self.steam_complete = False
        self.constants = constants
        self.policy = policy
        self.roll = roll
        self.spells = spells
        self.combat = combat
        self.deck = Deck(combat.seed) if combat else None
        self.random = Random((combat.seed if combat else 0) ^ 0xC2A5)
        self.damage_random = Random((combat.seed if combat else 0) ^ 0x9DA7)
        self.damage_draws = 0
        self._hand: tuple[Card, ...] | None = None
        if combat and (
            any(row.fighter.combat is None for row in team)
            or any(row.hp and row.combat is None for row in enemies)
        ):
            raise DomainError("This combat scenario needs confirmed HP and supported unit data.")
        self.enemy_rounds = 0
        self.allies = []
        field_hp = (
            rules.health_bonus
            if any(row.fighter.catalog_id in rules.health_bonus_servants for row in team)
            else 0
        )
        for index, row in enumerate(team):
            hp = (
                row.fighter.combat.hp + (row.equipment.hp if row.equipment else 0) + field_hp
                if (combat and row.fighter.combat)
                else None
            )
            self.allies.append(AllyState(hp=hp if index < 3 else 0, max_hp=hp))
        self.opponents = [self._new_enemy(enemy) for enemy in enemies]
        if rules.soul_keystone:
            self._keystone_change(-20_000, "Criminal Appearance", [])
        for index in self.frontline:
            self._deploy(index, [])
        self._field_effects([])
        for index in self.living:
            for effect in rules.opening_effects:
                self.allies[index].add(effect)
            if rules.sacrifice and team[index].fighter.traits & rules.sacrifice.taunt_traits:
                self.allies[index].add(Effect("taunt", turns=3))
            for modifier in rules.opening_fields:
                if modifier.trait in team[index].fighter.traits:
                    self._apply(index, None, modifier.allies, modifier.name, [])
                    for state in self.opponents:
                        for effect in modifier.enemies:
                            state.add(effect)
        if rules.dead_hazard:
            self._hazard_wave_start([])
        if rules.kiyohime and self._women_on_frontline() >= 3:
            self.kiyohime_anger = True
            self._kiyohime_jealousy(5000, 2, [])
        if rules.centaur_bride and all(row.fighter.traits & {2, 2356} for row in self.team):
            for state in self.opponents:
                state.add(Effect("charm-resistance", -800, unremovable=True))
        if rules.contract_demands:
            self._contract_wave([])
        if rules.soul_dream:
            self._dream_absorb(initial=True, events=[])
        if rules.beach_medb and self.combat:
            self._medb_gaze(initial=True, events=[])
        if rules.hera:
            self._hera_next_labour()
        if rules.shining_crown and any(row.fighter.catalog_id == "300400" for row in team):
            for ally in self.allies:
                ally.add(Effect("death-immune", unremovable=True))
        if rules.deadly_fang and any(row.fighter.traits & {301300, 602400} for row in team):
            self.opponents[0].charge = 5
        if (
            rules.chimera_hunger
            and len(self.enemies) >= 3
            and self.enemies[0].form == "hunger-chimera"
        ):
            self._predation(1, [])
        if rules.steam_machine and combat:
            self._steam_vent(1, [], duration=3)

    def _deploy(self, index: int, events: list[Event]) -> None:
        row, ally = self.team[index], self.allies[index]
        ally.hp = ally.max_hp
        if self.rules.bored_spirits and index >= 3:
            for effect in self.rules.opening_effects:
                ally.add(effect)
        if self.rules.deadly_fang and row.fighter.traits & {301300, 602400}:
            ally.add(Effect("taunt", turns=3, unremovable=True))
            ally.add(Effect("regen-stars", 10, unremovable=True))
            ally.add(Effect("critical-damage", 500, unremovable=True))
        passive = row.fighter.passive
        if self.rules.town_rules:
            passive = tuple(replace(effect, unremovable=True) for effect in passive)
        self._apply(index, None, passive, "passive", events)
        if row.equipment:
            effects = row.equipment.effects
            if self.rules.town_rules:
                effects = tuple(replace(effect, unremovable=True) for effect in effects)
            self._apply(index, None, effects, row.equipment.name, events)
        if self.rules.town_rules and 304 not in row.fighter.traits:
            ally.add(Effect("buff-block", unremovable=True))
        if row.fighter.traits & self.rules.lancer_advantage_traits:
            ally.add(Effect("pierce"))
        if self.rules.dead_hazard and row.fighter.catalog_id in {"603500", "304400"}:
            ally.add(Effect("infection-immunity", uses=7, unremovable=True))
        if self.rules.little_king and row.fighter.traits & {600900, 603200}:
            ally.add(Effect("poison", unremovable=True))
        if self.rules.fionn_guardian and row.fighter.traits & {401300, 103400}:
            self._apply(
                index,
                None,
                (
                    Effect("charge", 5000),
                    Effect("attack", 200, turns=3, unremovable=True),
                    Effect("defense", 200, turns=3, unremovable=True),
                ),
                "It's physically impossible!",
                events,
            )
        if self.kiyohime_anger and self.player_turns and self._women_on_frontline() >= 3:
            self._kiyohime_jealousy(2000, 1, events)
        if self.rules.fergus_fields:
            self._fergus_apply_terrain(index)
        if self.rules.serpent_kings:
            if row.fighter.catalog_id == "504300":
                self.serpent_blessing = True
            elif row.fighter.catalog_id == "602900":
                ally.add(Effect("neutral-defense", unremovable=True))
                ally.add(Effect("regen-stars", 15, unremovable=True))
        if self.rules.tactical_teachings:
            ally.add(Effect("heal-rate", -500, unremovable=True))
        if self.rules.martial_might and not self.player_turns:
            ally.add(Effect("attack", -300, turns=3))
            ally.add(Effect("terror", 300, turns=3))

    def _reinforce_frontline(self, events: list[Event]) -> None:
        for position, index in enumerate(self.frontline):
            if self.allies[index].hp == 0 and self.waiting:
                incoming = self.waiting.popleft()
                self.frontline[position] = incoming
                events.append(
                    Event(
                        "ally-reinforcement", self.team[incoming].fighter.name, value=position + 1
                    )
                )
                self._deploy(incoming, events)

    @staticmethod
    def _new_enemy(enemy: Opponent) -> EnemyState:
        charge = enemy.combat.charges if enemy.starts_charged and enemy.combat else 0
        state = EnemyState(
            hp=enemy.hp, max_hp=enemy.hp, charge=charge, resistance_stacks=enemy.resistance_stacks
        )
        for effect in enemy.passive:
            state.add(effect)
        return state

    def fork(self) -> "Battle":
        """Copy mutable state while sharing the immutable battle definitions."""
        branch = copy(self)
        branch.enemies = self.enemies.copy()
        branch.frontline = self.frontline.copy()
        branch.waiting = self.waiting.copy()
        branch.reserve = self.reserve.copy()
        branch.pending_waves = self.pending_waves.copy()
        branch.allies = [
            replace(ally, effects=ally.effects.copy(), cooldowns=ally.cooldowns.copy())
            for ally in self.allies
        ]
        branch.opponents = [
            replace(enemy, effects=enemy.effects.copy()) for enemy in self.opponents
        ]
        branch.chain_progress = self.chain_progress.copy()
        branch.defeated_forms = self.defeated_forms.copy()
        branch.random = copy(self.random)
        if self.roll == "seeded":
            branch.damage_random = copy(self.damage_random)
        if self.deck is not None:
            branch.deck = copy(self.deck)
            branch.deck.random = copy(self.deck.random)
            branch.deck.remaining = self.deck.remaining.copy()
        return branch

    def _damage_constants(self) -> NPConstants:
        if self.roll != "seeded":
            return self.constants
        roll = self.damage_random.randrange(
            self.constants.random_min, self.constants.random_max_exclusive
        )
        self.damage_draws += 1
        return replace(self.constants, random_min=roll, random_max_exclusive=roll + 1)

    def _apply(
        self,
        actor: int,
        recipient: int | None,
        effects: tuple[Effect, ...],
        source: str,
        events: list[Event],
        *,
        enemy_target: int | None = None,
    ) -> None:
        for effect in effects:
            targets: tuple[int, ...]
            match effect.target:
                case "enemy" | "enemies":
                    if effect.target == "enemy" and enemy_target is None:
                        continue
                    affected = (
                        range(len(self.enemies)) if effect.target == "enemies" else (enemy_target,)
                    )
                    for index in affected:
                        if index is None or not (victim := self.opponents[index]).hp:
                            continue
                        if (
                            effect.target_traits
                            and not effect.target_traits & self.enemies[index].traits
                        ):
                            continue
                        enemy = self.enemies[index]
                        name = enemy.name
                        if effect.kind == "remove-avoidance":
                            self._dispel(
                                source,
                                enemy,
                                victim,
                                frozenset(("evade", "chance-evade", "invincible")),
                                events,
                            )
                            continue
                        if (
                            (victim.has("debuff-immune") and effect.kind != "enemy-charge")
                            or self._witch_shield(index)
                            or (self.rules.fionn_guardian and effect.kind == "poison")
                            or (effect.kind == "charm" and victim.has("mental-immunity"))
                            or (
                                effect.kind == "charm" and victim.magnitude("mental-resist") >= 1000
                            )
                        ):
                            events.append(Event("debuff-blocked", source, name, effect.kind))
                            continue
                        if effect.kind in {"charm", "stun"}:
                            resist = (
                                victim.magnitude("charm-resistance")
                                if effect.kind == "charm"
                                else 0
                            )
                            chance = effect.chance - resist
                            if chance < 1000 and self.random.randrange(1000) >= chance:
                                events.append(Event("debuff-blocked", source, name, effect.kind))
                                continue
                        if effect.kind in {"stun", "charm"} and victim.has("immobilization-immune"):
                            victim.consume("immobilization-immune")
                            events.append(Event("debuff-blocked", source, name, effect.kind))
                            continue
                        if effect.kind == "enemy-charge":
                            victim.charge = max(0, victim.charge + effect.value)
                            events.append(
                                Event(
                                    "enemy-charge",
                                    source,
                                    name,
                                    value=effect.value,
                                    remaining=victim.charge,
                                )
                            )
                        else:
                            victim.add(effect)
                            if (
                                effect.kind == "charm"
                                and self.rules.fionn_guardian
                                and 2 in self.team[actor].fighter.traits
                            ):
                                victim.add(Effect("guardian-charmed", turns=1))
                            events.append(
                                Event(
                                    "player-debuff",
                                    source,
                                    name,
                                    effect.kind,
                                    effect.value,
                                    effect.turns,
                                )
                            )
                    continue
                case "self":
                    targets = (actor,)
                case "party":
                    targets = tuple(range(len(self.team)))
                case "other-allies":
                    targets = tuple(index for index in self.living if index != actor)
                case "ally":
                    if recipient is None or not 0 <= recipient < len(self.team):
                        raise DomainError(f"Choose a target for {source}.")
                    targets = (recipient,)
            for target in targets:
                state = self.allies[target]
                if state.hp == 0:
                    if effect.target == "ally":
                        raise DomainError(f"{source} needs a living recipient.")
                    continue
                if (
                    effect.target_traits
                    and not effect.target_traits & self.team[target].fighter.traits
                ):
                    continue
                name = self.team[target].fighter.name
                if effect.kind == "charge":
                    state.gauge = min(self.team[target].fighter.cap, state.gauge + effect.value)
                    events.append(
                        Event("charge", source, name, value=effect.value, remaining=state.gauge)
                    )
                elif effect.kind == "redraw-own-cards" and self.deck is not None:
                    self.deck.remaining.clear()
                    self._hand = self._own_cards(target)
                    events.append(Event("card-redraw", source, name))
                elif effect.kind == "heal":
                    if state.hp is not None and state.max_hp is not None:
                        healing = effect.value * max(0, 1000 + state.magnitude("heal-rate")) // 1000
                        healed = min(healing, state.max_hp - state.hp)
                        state.hp += healed
                        events.append(Event("heal", source, name, value=healed, remaining=state.hp))
                elif effect.kind == "hp-loss" and state.hp is not None:
                    loss = min(effect.value, state.hp - 1)
                    state.hp -= loss
                    events.append(
                        Event("skill-hp-cost", source, name, value=loss, remaining=state.hp)
                    )
                elif effect.kind == "retire":
                    if self.combat:
                        state.hp = 0
                        self._ally_defeat(target, source, events)
                elif effect.kind == "remove-defense-buffs":
                    defensive = {
                        "defense",
                        "damage-cut",
                        "evade",
                        "invincible",
                        "special-invincible",
                    }
                    state.effects[:] = [
                        item
                        for item in state.effects
                        if item.unremovable or item.value < 0 or item.kind not in defensive
                    ]
                    events.append(Event("self-dispel-defense", source, name))
                elif (
                    (state.has("buff-block") or state.has("terrain-buff-block"))
                    and effect.positive
                    and effect.kind
                    not in {
                        "cleanse",
                        "cleanse-dot",
                        "cooldown",
                    }
                ):
                    events.append(Event("buff-blocked", source, name, effect.kind))
                    state.consume("buff-block")
                elif effect.kind == "max-hp" and state.hp is not None and state.max_hp is not None:
                    state.hp += effect.value
                    state.max_hp += effect.value
                    if effect.turns is not None:
                        state.add(effect)
                    events.append(
                        Event("buff", source, name, effect.kind, effect.value, effect.turns)
                    )
                elif effect.kind == "cooldown":
                    state.cooldowns = {
                        slot: steps - effect.value
                        for slot, steps in state.cooldowns.items()
                        if steps > effect.value
                    }
                    events.append(Event("cooldown", source, name, value=effect.value))
                elif effect.kind in {"cleanse", "cleanse-dot"}:
                    damage_over_time = {
                        "poison",
                        "curse",
                        "burn",
                        "pistol-poison",
                        "shell-poison",
                        "steam-burn",
                    }
                    removed = [
                        index
                        for index, item in enumerate(state.effects)
                        if not item.unremovable
                        and (
                            item.kind in damage_over_time
                            or (
                                effect.kind == "cleanse"
                                and (
                                    item.value < 0
                                    or item.kind
                                    in {
                                        "poison",
                                        "curse",
                                        "curse-amplify",
                                        "curse-on-defeat",
                                        "pistol-poison",
                                        "poison-amplify",
                                        "burn",
                                        "charm",
                                        "stun",
                                        "skill-seal",
                                        "np-seal",
                                        "steam-attack-down",
                                        "steam-np-down",
                                    }
                                )
                            )
                        )
                    ]
                    if effect.value:
                        removed = removed[-effect.value :]
                    for index in reversed(removed):
                        state.effects.pop(index)
                    if removed:
                        events.append(Event("cleanse", source, name, value=len(removed)))
                elif effect.kind == "guts" and state.has("guts"):
                    continue
                else:
                    state.add(effect)
                    events.append(
                        Event("buff", source, name, effect.kind, effect.value, effect.turns)
                    )

    @property
    def hp(self) -> tuple[int, ...]:
        return tuple(state.hp for state in self.opponents)

    @property
    def cleared(self) -> bool:
        if self.hera_finished:
            return True
        if self.rules.chains and self.rules.chains <= self.chain_progress:
            return True
        if self.rules.victory_slot is not None:
            return not self.opponents[self.rules.victory_slot - 1].hp
        if self.rules.victory_form is not None and self.rules.victory_form in self.defeated_forms:
            return True
        if self.rules.wolf_game:
            return self._evil_wolves() == 0
        if self.rules.storm_arrival is not None:
            return self.rules.storm_arrival.form in self.defeated_forms
        if self.rules.soul_gluttony and self.wave == 3 and not self.gluttony_called:
            return False
        return not any(self.hp) and not self.reserve and not self.pending_waves

    def _evil_wolves(self) -> int:
        return sum(
            bool(state.hp) and 6027 in enemy.traits
            for enemy, state in zip(self.enemies, self.opponents, strict=True)
        ) + sum(6027 in row.traits for row in self.reserve)

    def _wolf_expulsion(self, *, suspicion: bool, events: list[Event]) -> None:
        if not self.combat or self.cleared:
            return
        wolves = tuple(index for index, state in enumerate(self.opponents) if state.hp)
        hunter = next((slot for slot in wolves if self.enemies[slot].form == "wolf-hunter"), None)
        if suspicion and wolves:
            expelled = self.random.choice(wolves)
            self.opponents[expelled].hp = 0
            events.append(Event("wolf-expelled", self.enemies[expelled].name))
            if not any(self.enemies[slot].form == "wolf-madman" for slot in wolves):
                return
        if not suspicion and hunter is not None:
            if self.hunter_protected:
                self.opponents[hunter].hp = 0
                events.append(
                    Event("wolf-expelled", self.enemies[hunter].name, name="Poisonous Fang")
                )
            else:
                self.hunter_protected = True
                events.append(Event("wolf-protection", self.enemies[hunter].name))
            return
        if self.living:
            target = self.random.choice(self.living)
            self.allies[target].hp = 0
            source = "Evil Wolf Suspicion" if suspicion else "Evil Wolf's Poisonous Fang"
            events.append(Event("wolf-expelled", self.team[target].fighter.name, name=source))

    def _wolf_check(self, events: list[Event]) -> None:
        if self.combat and self._evil_wolves() - len(self.living) - len(self.waiting) >= 3:
            self.timed_out = True
            events.append(Event("wolf-takeover", "The village was seized by Evil Wolves"))

    def _field_effects(self, events: list[Event]) -> None:
        if self.wave != self.rules.field_wave or not any(
            self.team[index].fighter.catalog_id in self.rules.field_servants
            for index in self.living
        ):
            return
        for effect in self.rules.field_effects:
            for ally in self.allies:
                if ally.hp != 0:
                    ally.add(effect)
            for enemy in self.opponents:
                enemy.add(effect)
            if self.reserve:
                self.reserve = deque(
                    replace(row, passive=(*row.passive, effect)) for row in self.reserve
                )
        events.append(Event("field-effect", "Holy Virgin of a Nation", value=self.wave))

    def _advance_wave(self, events: list[Event]) -> None:
        if any(self.hp) or self.reserve or not self.pending_waves:
            return
        if self.rules.dead_hazard and self.wave == 3:
            self._hazard_treatment(1, "Search and Rescue", events)
        upcoming = self.pending_waves.popleft()
        active_slots = self.rules.wave_slots or len(self.enemies)
        self.enemies = list(upcoming[:active_slots])
        self.opponents = [self._new_enemy(row) for row in self.enemies]
        self.reserve = deque(upcoming[active_slots:])
        self.wave += 1
        self.wave_start_turn = self.player_turns
        self.training_burned = False
        events.append(Event("wave", "Next wave", value=self.wave))
        self._field_effects(events)
        if self.rules.dead_hazard:
            self._hazard_wave_start(events)
        if self.rules.contract_demands:
            self._contract_wave(events)
        if self.rules.town_rules:
            for slot, enemy in enumerate(self.enemies):
                if enemy.form == "town-father":
                    self._town_ritual(slot, events)
        if self.rules.forbidden_tome and self.wave == 2:
            for index in self.living:
                fighter = self.team[index].fighter
                if fighter.catalog_id in {"900100", "502000"}:
                    self.opponents[0].add(Effect("stun", turns=1))
                    events.append(Event("tome-interrupt", fighter.name, self.enemies[0].name))
                    break

    def _refill(self, timing: Literal["hit", "round", "summon"], events: list[Event]) -> None:
        refill = "round" if self.rules.forbidden_tome and self.wave == 2 else self.rules.refill
        if refill != timing or self.cleared:
            return
        if (
            self.rules.reinforcement_gate is not None
            and any(self.hp)
            and self.rules.reinforcement_gate not in self.defeated_forms
        ):
            return
        for slot, victim in enumerate(self.opponents):
            if victim.hp or not self.reserve:
                continue
            if self.rules.chicken_counter:
                if self.chicken_calls == 0:
                    break
                self.chicken_calls -= 1
            incoming = self.reserve.popleft()
            if self.rules.repeat_reinforcements:
                self.reserve.append(incoming)
            self.enemies[slot] = replace(incoming, slot=slot + 1)
            self.opponents[slot] = self._new_enemy(incoming)
            events.append(
                Event("reinforcement", incoming.name, value=incoming.hp, remaining=slot + 1)
            )
        if self.rules.chicken_counter:
            self.chicken_calls = 0

    @property
    def living(self) -> tuple[int, ...]:
        return tuple(index for index in self.frontline if self.allies[index].hp != 0)

    @property
    def able(self) -> tuple[int, ...]:
        return tuple(
            index
            for index in self.living
            if not self.allies[index].has("stun") and not self.allies[index].has("charm")
        )

    @property
    def locked_cards(self) -> tuple[int, ...]:
        return tuple(
            self.frontline[slot]
            for turn, slot in self.rules.card_locks
            if turn == self.player_turns + 1
            and slot < len(self.frontline)
            and self.frontline[slot] in self.living
        )

    @property
    def card_users(self) -> tuple[int, ...]:
        return tuple(index for index in self.able if index not in self.locked_cards)

    @property
    def np_users(self) -> tuple[int, ...]:
        return tuple(
            index
            for index in self.card_users
            if not self.allies[index].has("np-seal")
            and not self.allies[index].has("opening-np-seal")
            and not self.allies[index].has("terrain-np-seal")
        )

    def matchup(self, index: int, slot: int, *, incoming: bool = False) -> tuple[int, int]:
        fighter = self.team[index].fighter
        contract = self.allies[index].has("contract-assassin")
        class_override = (
            self.allies[index].has("caster-affinity") and self.enemies[slot].class_name == "caster"
        )
        if (
            self.enemies[slot].class_name == "lancer"
            and fighter.traits & self.rules.lancer_advantage_traits
        ):
            if incoming:
                assert fighter.combat is not None
                return 500, fighter.combat.incoming[slot][1]
            return 2000, fighter.affinities[slot][1]
        if key := self.enemies[slot].form:
            form = next((row for row in fighter.alternate_forms if row.key == key), None)
            if form is None:
                raise DomainError(
                    f"The class matchup against {self.enemies[slot].name} is unavailable."
                )
            affinity, attribute = form.incoming if incoming else form.outgoing
            if not incoming:
                if self.rules.deadly_fang and 101 in fighter.traits:
                    return 4000, attribute
                if self.rules.divine_wisdom and fighter.traits & {301200, 703800}:
                    return 2000, attribute
            if self.rules.highlights_forms:
                affinity = self._highlights_affinity(
                    fighter, self.enemies[slot], incoming, affinity
                )
            if contract:
                return (2000 if incoming else 500), attribute
            affinity = self._serpent_affinity(index, slot, incoming, affinity)
            return ((500 if incoming else 2000) if class_override else affinity, attribute)
        if incoming:
            assert fighter.combat is not None
            affinity, attribute = fighter.combat.incoming[slot]
        else:
            affinity, attribute = fighter.affinities[slot]
        if contract:
            return (2000 if incoming else 500), attribute
        affinity = self._serpent_affinity(index, slot, incoming, affinity)
        return ((500 if incoming else 2000) if class_override else affinity, attribute)

    def _serpent_affinity(self, actor: int, slot: int, incoming: bool, affinity: int) -> int:
        neutral = (
            (
                self.allies[actor].has("neutral-defense")
                if incoming
                else self._unburned(slot, "neutral-defender") > 0
            )
            if self.rules.serpent_kings
            else False
        )
        return min(1000, affinity) if neutral else affinity

    def _restore_guts(self, slot: int, events: list[Event], card: CardType | None = None) -> None:
        state = self.opponents[slot]
        if state.hp:
            return
        enemy = self.enemies[slot]
        if next_bar := enemy.break_to:
            self.enemies[slot] = replace(next_bar, slot=slot + 1)
            state.hp = state.max_hp = next_bar.hp
            state.breaking = True
            for passive in next_bar.passive:
                state.add(passive)
            events.append(Event("break-bar", enemy.name, next_bar.name, remaining=state.hp))
            if next_bar.form == "contract-devil":
                for index in self.living:
                    if 304 in self.team[index].fighter.traits:
                        self.allies[index].add(Effect("contract-good", unremovable=True))
                        events.append(
                            Event(
                                "enemy-debuff",
                                "Rotate",
                                self.team[index].fighter.name,
                                "Good alignment",
                            )
                        )
            return
        if state.has("salon-guts"):
            state.hp = state.max_hp
            events.append(Event("guts", enemy.name, name="Salon care", value=state.hp))
            return
        for effect in state.effects:
            if effect.kind == "guts":
                if effect.uses and effect.uses > 1:
                    state.effects[state.effects.index(effect)] = replace(
                        effect, uses=effect.uses - 1
                    )
                else:
                    state.effects.remove(effect)
                state.hp = effect.value
                enemy = self.enemies[slot]
                if enemy.guts_to:
                    self.enemies[slot] = replace(enemy.guts_to, slot=slot + 1)
                    state.hp = state.max_hp = enemy.guts_to.hp
                    if state.changed_turn is None:
                        state.changed_turn = self.player_turns
                    for passive in enemy.guts_to.passive:
                        state.add(passive)
                    events.append(
                        Event("transform", enemy.name, enemy.guts_to.name, value=state.hp)
                    )
                events.append(Event("guts", self.enemies[slot].name, value=state.hp))
                if self.rules.hera and card is not None:
                    self._hera_adapt(card, events)
                benefits = (
                    enemy.guts_buffs
                    if enemy.guts_buffs_turn_limit is None
                    or self.player_turns < enemy.guts_buffs_turn_limit
                    else ()
                )
                for benefit in benefits:
                    state.add(benefit)
                    events.append(
                        Event(
                            "enemy-buff",
                            self.enemies[slot].name,
                            name=benefit.kind,
                            value=benefit.value,
                            remaining=benefit.turns,
                        )
                    )
                if self.enemies[slot].withdraw_on_guts:
                    state.hp = 0
                    events.append(Event("enemy-withdraw", self.enemies[slot].name))
                break

    def hand(self, skills: tuple[SkillUse, ...] = ()) -> tuple[Card, ...]:
        for use in reversed(skills):
            if any(
                skill.slot == use.slot
                and any(effect.kind == "redraw-own-cards" for effect in skill.effects)
                for skill in self.team[use.actor].fighter.skills
            ):
                return self._own_cards(use.actor)
        if self._hand is None:
            self._hand = (
                self.deck.draw(
                    tuple(
                        (index, stats.deck)
                        for index in self.living
                        if (stats := self.team[index].fighter.combat) is not None
                    )
                )
                if self.deck
                else ()
            )
        return self._hand

    def _own_cards(self, index: int) -> tuple[Card, ...]:
        stats = self.team[index].fighter.combat
        return tuple(Card(index, color) for color in stats.deck) if stats is not None else ()

    def _attack(self, index: int, target: int, chain: int, events: list[Event]) -> None:
        row, state = self.team[index], self.allies[index]
        name, np, support = row.fighter.name, row.fighter.phantasm, row.fighter.support_np
        if (np is None and support is None) or state.gauge < 10_000:
            raise DomainError(f"{name} needs a supported NP and at least 100% gauge.")
        oc = min(5, state.gauge // 10_000 + chain) - 1
        state.gauge = 0
        if self.rules.tactical_teachings and not state.has("tactical-np-used"):
            state.add(Effect("tactical-np-used", unremovable=True))
            state.add(Effect("np-seal", turns=4, unremovable=True))
            events.append(Event("player-debuff", "On-site training", name, "np-seal", remaining=3))
        if np is None:
            assert support is not None
            events.append(Event("np", name, name=support.name, value=oc + 1))
            self._apply(index, None, support.effects[oc], support.name, events, enemy_target=target)
            return
        self._apply(index, None, np.before[oc], np.name, events, enemy_target=target)
        events.append(Event("np", name, name=np.name, value=oc + 1))
        slots = range(len(self.enemies)) if np.area else (target,)
        area_armor = (
            450
            * sum(
                victim.hp > 0 and enemy.form == "forest-vanguard"
                for enemy, victim in zip(self.enemies, self.opponents, strict=True)
            )
            if self.rules.forest_queen and np.area
            else 0
        )
        protected = next((slot for slot in slots if self._witch_shield(slot)), None)
        defeated = []
        for slot in slots:
            enemy, victim = self.enemies[slot], self.opponents[slot]
            if not victim.hp:
                continue
            if self._enemy_instant_death(state, slot, np.instant_before[oc], name, events):
                self._restore_guts(slot, events, np.card)
                if not victim.hp:
                    defeated.append(enemy)
                    continue
            if slot == protected:
                events.append(Event("evade", name, enemy.name, "Witch in a Diorama"))
                continue
            self._siege(slot, 2, events)
            self._dispel(name, enemy, victim, np.dispel_before, events)
            pierce = state.has("pierce")
            bypass = state.has("sure-hit") or pierce
            evasion = None if victim.breaking else self._enemy_guard(slot, bypass, pierce)
            if evasion is not None or victim.breaking:
                if evasion is not None:
                    events.append(Event("evade", name, enemy.name, np.name, remaining=evasion.uses))
                gauge = refund_per_hit(
                    np.actor.offensive_rate,
                    np.actor.card_refund,
                    enemy.combat.received_rate if enemy.combat else 1000,
                    state.magnitude(np.card),
                    state.magnitude("np-gain"),
                    overkill=self.constants.overkill if victim.breaking else 1000,
                ) * len(np.actor.hits)
                state.gauge = min(row.fighter.cap, state.gauge + gauge)
                self._dispel(name, enemy, victim, np.dispel_after, events)
                continue
            if bypass and victim.has("evade"):
                events.append(Event("pierce", name, enemy.name, np.name))
            affinity, attribute = self.matchup(index, slot)
            actor = replace(
                np.actor,
                atk=np.actor.atk + (row.equipment.atk if row.equipment else 0),
                multiplier=np.actor.multiplier + np.extra_multiplier[oc],
            )
            if np.bonus_trait is not None and np.bonus_trait in enemy.traits:
                actor = replace(actor, special_attack=np.bonus[oc])
            card_mod = state.magnitude(np.card) + self._fracture_modifier(slot, np.card)
            color_resist = victim.magnitude(_CARD_RESISTANCE[np.card])
            special_color_resist = self.rules.shining_crown or self.rules.book_stories
            medb_resist = self._medb_guard(slot) if self.rules.beach_medb else 0
            modifiers = Modifiers(
                card_mod - (0 if special_color_resist else color_resist),
                card_mod,
                state.magnitude("attack") - state.magnitude("steam-attack-down"),
                0
                if np.ignore_defense or state.has("ignore-defense")
                else victim.magnitude("defense")
                + self._outgoing_defense(index, slot)
                + victim.magnitude("salon-nails")
                + victim.magnitude("steam-vent"),
                state.magnitude("power", enemy.traits),
                (state.magnitude("np-damage") - state.magnitude("steam-np-down"))
                * (1000 + state.magnitude("np-damage-boost"))
                // 1000,
                state.magnitude("np-gain"),
                self._resistance(slot)
                + (victim.resistance_stacks * 200 if self.rules.deadly_fang else 0)
                + victim.magnitude("np-resist")
                + (color_resist if special_color_resist else 0)
                + area_armor
                + medb_resist
                + self._appetite_guard(index, slot),
                state.magnitude("flat") - self._damage_cut(slot, events),
                0,
            )
            outcome = np_range(
                Region.NA,
                actor,
                NPTarget(
                    victim.hp,
                    affinity,
                    attribute,
                    enemy.combat.received_rate if enemy.combat else 1000,
                ),
                modifiers,
                self._damage_constants(),
            )
            damage, refund = (
                (outcome.minimum_damage, outcome.minimum_refund_bp)
                if self.roll == "low"
                else (outcome.maximum_damage, outcome.maximum_refund_bp)
            )
            if (
                self.rules.beach_medb
                and enemy.form == "beach-fan"
                and damage >= victim.hp
                and not victim.has("guts")
            ):
                victim.add(Effect("guts", victim.max_hp // 4, turns=2, uses=1, unremovable=True))
            victim.hp = max(0, victim.hp - damage)
            if self.rules.doomsday_devices:
                victim.consume("np-resist")
            state.gauge = min(row.fighter.cap, state.gauge + refund)
            events.append(Event("damage", name, enemy.name, np.name, damage, victim.hp))
            if self.rules.highlights_forms and victim.hp:
                self._highlights_shift(slot, events)
            if self.rules.deadly_fang and victim.resistance_stacks:
                victim.resistance_stacks -= 1
                victim.add(Effect("critical-rate", 100, unremovable=True))
                events.append(
                    Event(
                        "enemy-response",
                        enemy.name,
                        name="Split Madness",
                        remaining=victim.resistance_stacks,
                    )
                )
            if self.rules.bored_spirits and victim.hp:
                self._spirit_offense(slot, events, np=True)
            if self.rules.dragon_salon:
                self._salon_hit(slot, events)
            if self.rules.cursed_mansion and damage and victim.has("invincible"):
                self._mansion_retaliation(index, enemy, events)
            self._dry_tears(slot, 2, events)
            if self.rules.training_cycle and self.player_turns % 4 == 3:
                self.exam_hit = True
            self._restore_guts(slot, events, np.card)
            if (
                victim.hp
                and not victim.breaking
                and self._enemy_instant_death(state, slot, np.instant_after[oc], name, events)
            ):
                self._restore_guts(slot, events, np.card)
            if not victim.hp:
                defeated.append(enemy)
            else:
                self._dispel(name, enemy, victim, np.dispel_after, events)
                if damage:
                    self._on_damage(index, slot, events)
        state.consume("np-damage")
        state.consume(np.card)
        if self.rules.training_cycle:
            self._training_card(index, np.card, events)
        self._apply(index, None, np.after[oc], np.name, events, enemy_target=target)
        for enemy in defeated:
            self._defeat(index, enemy, np.card, events)
        self._refill("hit", events)

    def _enemy_instant_death(
        self, actor: AllyState, slot: int, checks: DeathChecks, source: str, events: list[Event]
    ) -> bool:
        enemy, victim = self.enemies[slot], self.opponents[slot]
        if not checks or not enemy.death_rate or victim.has("death-immune") or victim.breaking:
            return False
        for chance, traits in checks:
            probability = chance * enemy.death_rate * (1000 + actor.magnitude("instant-death-rate"))
            if (not traits or traits & enemy.traits) and (
                probability >= 1_000_000_000 or self.random.randrange(1_000_000_000) < probability
            ):
                victim.hp = 0
                events.append(Event("instant-death", source, enemy.name))
                return True
        return False

    def _defeat(self, index: int, enemy: Opponent, color: CardType, events: list[Event]) -> None:
        actor = self.team[index].fighter.name
        if not enemy.withdraw_on_guts:
            events.append(Event("defeat", actor, enemy.name))
        if enemy.form:
            self.defeated_forms.add(enemy.form)
        if enemy.treatment:
            self._hazard_treatment(enemy.treatment, enemy.name, events)
        if enemy.defeat_ally_effects and not self.training_burned and index in self.living:
            self._apply(index, None, enemy.defeat_ally_effects, enemy.name, events)
        if self.rules.cursed_mansion:
            self._mansion_grudge(enemy, events)
        if self.rules.book_stories and enemy.form.startswith("story-book-"):
            storyteller = self.opponents[2]
            storyteller.hp = max(0, storyteller.hp - 100_000)
            events.append(
                Event(
                    "story-damage",
                    enemy.name,
                    "Kid Gilgamesh",
                    "Binge Read",
                    100_000,
                    storyteller.hp,
                )
            )
        if self.rules.dragon_salon and enemy.form.startswith("salon-guest-"):
            guest = self.opponents[enemy.slot - 1]
            if guest.has("salon-fangs") or guest.has("salon-nails"):
                self._apply(
                    index, None, (Effect("charge", 1000, target="party"),), "Satisfaction", events
                )
        if self.rules.soul_dream and enemy.form == "dream-ghost":
            lingering = self.random.choice(
                (
                    Effect("defense", -100, turns=3),
                    Effect("np-gain", -100, turns=3),
                    Effect("curse", 500, turns=3),
                )
            )
            for target in self.living:
                self.allies[target].add(lingering)
            events.append(
                Event(
                    "enemy-debuff",
                    enemy.name,
                    name=lingering.kind,
                    value=lingering.value,
                    remaining=lingering.turns,
                )
            )
        if self.rules.extra_two and enemy.form in {"extra-salieri", "extra-himiko"}:
            self._bb_support_loss(enemy, events)
        if enemy.form == "knight-virtuous":
            for row, state in zip(self.enemies, self.opponents, strict=True):
                if state.hp:
                    self._enemy_defeat_effect(
                        enemy, row, state, Effect("flat", 500, turns=3), events
                    )
                    state.hp = min(state.max_hp, state.hp + 10000)
        if self.rules.little_king and self.living and not self.allies[index].has("poison"):
            self._apply(
                self.living[0],
                None,
                (Effect("hp-loss", 5000, target="party"),),
                "King Will Not Approve Sterility",
                events,
            )
        for effect in enemy.defeat_frontline:
            for recipient in self.living:
                self.allies[recipient].add(replace(effect, turns=(effect.turns or 0) + 1))
                events.append(
                    Event(
                        "player-debuff",
                        enemy.name,
                        self.team[recipient].fighter.name,
                        effect.kind,
                        effect.value,
                        effect.turns,
                    )
                )
        if self.rules.doomsday_devices:
            self._device_defeat(index, enemy, color, events)
        if self.rules.soul_keystone and enemy.form in {"keystone-sage", "keystone-fool"}:
            delta = 40_000 if enemy.form == "keystone-sage" else -20_000
            self._keystone_change(delta, enemy.name, events)
        if self.rules.chicken_counter and enemy.defeat_ally_hp_loss:
            self._bird_defeat(enemy.name, enemy.defeat_ally_hp_loss, 1, events)
        if enemy.aura.hp:
            self._refresh_aura_hp(events)
        if enemy.remove_poison_on_defeat:
            effects = self.allies[index].effects
            for position in range(len(effects) - 1, -1, -1):
                if effects[position].kind in {"poison", "pistol-poison"}:
                    toxin = effects.pop(position)
                    events.append(Event("antibodies", enemy.name, actor, value=toxin.value))
                    break
        if enemy.defeat_effects:
            for other, victim in zip(self.enemies, self.opponents, strict=True):
                if victim.hp and (
                    enemy.defeat_recipient is None or other.form == enemy.defeat_recipient
                ):
                    for effect in enemy.defeat_effects:
                        self._enemy_defeat_effect(enemy, other, victim, effect, events)
            self.reserve = deque(
                replace(
                    row,
                    hp=row.hp
                    + sum(
                        effect.value for effect in enemy.defeat_effects if effect.kind == "max-hp"
                    ),
                    passive=(
                        *row.passive,
                        *(effect for effect in enemy.defeat_effects if effect.kind != "max-hp"),
                    ),
                )
                if enemy.defeat_recipient is None or row.form == enemy.defeat_recipient
                else row
                for row in self.reserve
            )
        if enemy.remove_stacks_on_defeat and self.rules.victory_slot is not None:
            slot = self.rules.victory_slot - 1
            boss = self.opponents[slot]
            if boss.hp:
                removed = min(boss.resistance_stacks, enemy.remove_stacks_on_defeat)
                boss.resistance_stacks -= removed
                boss.add(Effect("attack", 50, turns=3))
                events.append(
                    Event(
                        "remove-stacks",
                        enemy.name,
                        self.enemies[slot].name,
                        value=removed,
                        remaining=boss.resistance_stacks,
                    )
                )
        if enemy.defeat is not None and enemy.defeat.kind == "stun":
            for index in self.living:
                turns = enemy.defeat.turns
                assert turns is not None
                self.allies[index].add(replace(enemy.defeat, turns=turns + 1))
                events.append(
                    Event("defeat-stun", enemy.name, self.team[index].fighter.name, remaining=turns)
                )
        elif enemy.defeat is not None:
            for other, victim in zip(self.enemies, self.opponents, strict=True):
                if victim.hp:
                    victim.add(enemy.defeat)
                    events.append(
                        Event(
                            "defeat-buff",
                            enemy.name,
                            other.name,
                            enemy.defeat.kind,
                            enemy.defeat.value,
                            enemy.defeat.turns,
                        )
                    )

    @staticmethod
    def _enemy_defeat_effect(
        source: Opponent,
        target: Opponent,
        victim: EnemyState,
        effect: Effect,
        events: list[Event],
    ) -> None:
        if effect.kind == "max-hp":
            victim.max_hp += effect.value
            victim.hp += effect.value
        elif effect.kind == "enemy-charge" and target.combat:
            victim.charge = min(target.combat.charges, victim.charge + effect.value)
        elif effect.kind == "hp-loss":
            victim.hp = max(0, victim.hp - effect.value)
            if victim.hp == 0:
                events.append(Event("defeat", source.name, target.name))
        elif effect.kind == "guts" and victim.has("guts"):
            return
        else:
            victim.add(effect)
        events.append(
            Event("defeat-buff", source.name, target.name, effect.kind, effect.value, effect.turns)
        )

    def _face(
        self,
        index: int,
        target: int,
        color: CardType,
        position: int,
        bonuses: CardBonuses,
        events: list[Event],
    ) -> None:
        row, state = self.team[index], self.allies[index]
        enemy, victim = self.enemies[target], self.opponents[target]
        stats = row.fighter.combat
        assert stats is not None
        face = stats.face(color)
        damage_factor, gain_factor = CARD_FACTORS[color][position]
        card_buff = (
            state.magnitude(color) + self._fracture_modifier(target, color)
            if color != "extra"
            else 0
        )
        if color != "extra":
            state.consume(color)
        server = enemy.combat.received_rate if enemy.combat else 1000
        if victim.hp == 0 or victim.breaking:
            refund = refund_per_hit(
                face.rate,
                gain_factor,
                server,
                card_buff,
                state.magnitude("np-gain"),
                first_bonus=bonuses.first_refund,
                critical=bonuses.critical,
                overkill=self.constants.overkill,
            ) * len(face.hits)
            state.gauge = min(row.fighter.cap, state.gauge + refund)
            events.append(Event("overkill", row.fighter.name, enemy.name, color, refund))
            return
        if color != "extra":
            self._siege(target, 1, events)
        if self._witch_shield(target):
            events.append(Event("evade", row.fighter.name, enemy.name, "Witch in a Diorama"))
            return
        pierce = state.has("pierce")
        blocked = self._enemy_guard(target, state.has("sure-hit") or pierce, pierce)
        if blocked is not None:
            refund = refund_per_hit(
                face.rate,
                gain_factor,
                server,
                card_buff,
                state.magnitude("np-gain"),
                first_bonus=bonuses.first_refund,
                critical=bonuses.critical,
            ) * len(face.hits)
            state.gauge = min(row.fighter.cap, state.gauge + refund)
            events.append(
                Event("evade", row.fighter.name, enemy.name, color, remaining=blocked.uses)
            )
            return
        affinity, attribute = self.matchup(index, target)
        actor = NPActor(
            stats.atk + (row.equipment.atk if row.equipment else 0),
            1000,
            damage_factor,
            gain_factor,
            stats.class_rate,
            face.rate,
            face.hits,
        )
        color_resist = victim.magnitude(_CARD_RESISTANCE[color]) if color != "extra" else 0
        special_color_resist = self.rules.shining_crown or self.rules.book_stories
        modifiers = Modifiers(
            card_buff - (0 if special_color_resist else color_resist),
            card_buff,
            state.magnitude("attack") - state.magnitude("steam-attack-down"),
            0
            if state.has("ignore-defense")
            else victim.magnitude("defense")
            + self._outgoing_defense(index, target)
            + victim.magnitude("salon-nails")
            + victim.magnitude("steam-vent"),
            state.magnitude("power", enemy.traits)
            + (state.magnitude("critical-damage") if bonuses.critical else 0),
            0,
            state.magnitude("np-gain"),
            self._resistance(target)
            + (victim.magnitude("critical-resist") if bonuses.critical else 0)
            + (color_resist if special_color_resist else 0)
            + (self._oni_shell(target) if bonuses.critical else 0)
            + (self._medb_guard(target) if bonuses.critical and self.rules.beach_medb else 0)
            + (self._appetite_guard(index, target) if bonuses.critical else 0)
            - (victim.magnitude("guardian-face-exposure") if 2 in row.fighter.traits else 0),
            state.magnitude("flat") - self._damage_cut(target, events),
            0,
        )
        result = np_range(
            Region.NA,
            actor,
            NPTarget(victim.hp, affinity, attribute, server),
            modifiers,
            self._damage_constants(),
            bonuses=bonuses,
        )
        damage, refund = (
            (result.minimum_damage, result.minimum_refund_bp)
            if self.roll == "low"
            else (result.maximum_damage, result.maximum_refund_bp)
        )
        victim.hp = max(0, victim.hp - damage)
        state.gauge = min(row.fighter.cap, state.gauge + refund)
        events.append(Event("card", row.fighter.name, enemy.name, color, damage, victim.hp))
        if bonuses.critical:
            victim.consume("critical-resist")
        if self.rules.shining_crown:
            self._crown_reaction(color, events)
        if self.rules.bored_spirits and victim.hp:
            points = self.spirit_card(target, color)
            if points > 0:
                victim.add(Effect("spirit-interest", points, unremovable=True))
            elif points < 0:
                victim.add(Effect("spirit-annoyance", -points, unremovable=True))
        if self.rules.dragon_salon:
            self._salon_hit(target, events)
        if self.rules.cursed_mansion and damage and victim.has("invincible"):
            self._mansion_retaliation(index, enemy, events)
        if color != "extra":
            self._dry_tears(target, 1, events)
            self._training_card(index, color, events)
        self._restore_guts(target, events, color)
        if not victim.hp:
            self._defeat(index, enemy, color, events)
            self._refill("hit", events)
        elif damage:
            self._on_damage(index, target, events)

    def _on_damage(self, index: int, slot: int, events: list[Event]) -> None:
        self._fracture(slot, 1, events)
        enemy, state = self.enemies[slot], self.opponents[slot]
        if enemy.appetite:
            self._appetite_drain(index, slot, events)
        if (
            self.rules.book_stories
            and enemy.form == "story-book-ice"
            and self.player_turns - (state.changed_turn or 0) < 3
        ):
            state.add(Effect("defense", 50, turns=2))
        if self.rules.chivalry and enemy.class_name != self.knight_formation:
            self._knight_reaction(index, slot, events)
        if self.rules.little_king and enemy.combat and not self.allies[index].has("poison"):
            state.charge = min(enemy.combat.charges, state.charge + 1)
            events.append(
                Event(
                    "enemy-charge",
                    enemy.name,
                    name="King Will Not Approve Sterility",
                    value=1,
                    remaining=state.charge,
                )
            )
        if (
            enemy.form == "tome-bluebeard"
            and 2001 in self.team[index].fighter.traits
            and self.random.randrange(100) < 30
        ):
            state.add(Effect("stun", turns=1))
            events.append(Event("tome-charm", enemy.name))
        if poison := state.magnitude("poison-retaliation"):
            self._apply(index, None, (Effect("shell-poison", poison, turns=1),), enemy.name, events)
        if not enemy.summon_chance:
            return
        chance = enemy.summon_chance + enemy.summon_chance_growth * state.summon_attempts
        state.summon_attempts = min(enemy.summon_growth_limit, state.summon_attempts + 1)
        if self.random.randrange(1000) < chance and not state.summon_pending:
            state.summon_pending = True
            events.append(Event("summon-ready", enemy.name, value=min(1000, chance)))

    def _fracture_modifier(self, slot: int, color: Color) -> int:
        return 300 * self.opponents[slot].fractures if self.enemies[slot].fracture == color else 0

    def _device_defeat(
        self, actor: int, enemy: Opponent, color: CardType, events: list[Event]
    ) -> None:
        if enemy.form == "device-phantom":
            self._apply(actor, None, (Effect("charge", 5000, target="party"),), enemy.name, events)
        if enemy.form != "device-scout" or color == "extra":
            return
        resistance = Effect(_CARD_RESISTANCE[color], 150, unremovable=True)
        self.reserve = deque(
            replace(row, passive=(*row.passive, resistance)) if row.form == "device-final" else row
            for row in self.reserve
        )
        for row, state in zip(self.enemies, self.opponents, strict=True):
            if row.form == "device-final" and state.hp:
                state.add(resistance)
        events.append(Event("device-adaptation", enemy.name, name=color, value=150))

    def _device_drain(self, events: list[Event]) -> None:
        if self.player_turns not in (1, 3, 5):
            return
        requested = (self.player_turns + 1) * 500
        for index in self.living:
            ally = self.allies[index]
            loss = min(requested, ally.gauge)
            ally.gauge -= loss
            events.append(
                Event(
                    "np-drain",
                    "Doomsday Device",
                    self.team[index].fighter.name,
                    value=loss,
                    remaining=ally.gauge,
                )
            )
        for enemy, state in zip(self.enemies, self.opponents, strict=True):
            if state.hp and state.charge:
                state.charge -= 1
                events.append(
                    Event(
                        "enemy-charge",
                        "Doomsday Device",
                        enemy.name,
                        value=-1,
                        remaining=state.charge,
                    )
                )

    def _keystone_change(self, amount: int, source: str, events: list[Event]) -> None:
        slot = self.rules.victory_slot
        assert slot is not None
        stone = self.opponents[slot - 1]
        if stone.hp:
            before = stone.hp
            stone.hp = min(stone.max_hp, max(0, stone.hp + amount))
            events.append(
                Event(
                    "keystone-hp",
                    source,
                    self.enemies[slot - 1].name,
                    value=stone.hp - before,
                    remaining=stone.hp,
                )
            )

    def _keystone_round_end(self, events: list[Event]) -> None:
        stone_slot = self.rules.victory_slot
        assert stone_slot is not None
        stone = self.opponents[stone_slot - 1]
        if not stone.hp or not self.living:
            return
        sage, fool = self.rules.reinforcements
        empty = tuple(i for i, state in enumerate(self.opponents) if not state.hp)
        summoned: tuple[Opponent, ...] = ()
        if len(empty) == 2:
            threshold = (200100, 100200, 0)[self.soul_double_spawns]
            if stone.hp < threshold:
                summoned = (fool, fool)
                self.soul_double_spawns += 1
            elif self.random.randrange(2):
                summoned = (sage, fool)
            else:
                summoned = (fool, sage)
        elif len(empty) == 1 and self.random.randrange(2):
            other = next(
                row for i, row in enumerate(self.enemies) if i != empty[0] and i != stone_slot - 1
            )
            summoned = (sage if other.form == "keystone-fool" else fool,)
        for i, row in zip(empty, summoned, strict=False):
            self.enemies[i] = replace(row, slot=i + 1)
            self.opponents[i] = self._new_enemy(row)
            events.append(Event("reinforcement", row.name, value=row.hp, remaining=i + 1))
        if summoned:
            self._keystone_change(-20_000, "Criminal Appearance", events)
        for row, state in zip(self.enemies, self.opponents, strict=True):
            if state.hp and row.combat and row.form in {"keystone-sage", "keystone-fool"}:
                state.charge = row.combat.charges

    def _resistance(self, slot: int) -> int:
        state = self.opponents[slot]
        return (
            self.enemies[slot].resistance_per_stack * state.resistance_stacks
            + (state.magnitude("special-defense"))
            + (900 if self.rules.centaur_bride and not state.has("charm") else 0)
            + self._unburned(slot, "special-defense")
        )

    def _unburned(self, slot: int, kind: EffectKind) -> int:
        effects = self.enemies[slot].unburned
        if not effects or self.opponents[slot].has("burn"):
            return 0
        return sum(effect.value for effect in effects if effect.kind == kind)

    def _dry_tears(self, slot: int, count: int, events: list[Event]) -> None:
        if not self.rules.tear_rain_turns or self.player_turns + 1 in self.rules.tear_rain_turns:
            return
        state = self.opponents[slot]
        if state.hp and state.resistance_stacks:
            state.resistance_stacks = max(0, state.resistance_stacks - count)
            events.append(
                Event("magecraft-tears", self.enemies[slot].name, remaining=state.resistance_stacks)
            )

    def _eye_phase(self, events: list[Event]) -> None:
        if not self.rules.tear_rain_turns:
            return
        alone = sum(hp > 0 for hp in self.hp) == 1
        for enemy, state in zip(self.enemies, self.opponents, strict=True):
            if not state.hp:
                continue
            if alone and not state.last_enemy:
                state.add(Effect("attack", 100))
                state.last_enemy = True
                events.append(Event("mystic-eyes-rage", enemy.name))
            if not state.resistance_stacks and not state.dry:
                state.dry = True
                state.add(Effect("stun", turns=1))
                state.effects[:] = [
                    effect for effect in state.effects if effect.kind != "special-defense"
                ]
                events.append(Event("mystic-eyes-dry", enemy.name))

    def _bird_defeat(self, name: str, penalty: int, lives: int, events: list[Event]) -> None:
        slot = self.rules.victory_slot
        assert slot is not None
        hero = self.opponents[slot - 1]
        removed = 0
        for _ in range(lives):
            for effect in reversed(hero.effects):
                if effect.kind == "guts":
                    hero.effects.remove(effect)
                    removed += 1
                    break
            for index in self.living:
                ally = self.allies[index]
                if ally.hp is not None:
                    ally.hp = max(0, ally.hp - penalty)
                    events.append(
                        Event(
                            "chicken-hp-loss",
                            name,
                            self.team[index].fighter.name,
                            value=penalty,
                            remaining=ally.hp,
                        )
                    )
                    if ally.hp == 0:
                        self._ally_defeat(index, name, events)
        events.append(
            Event(
                "bird-counterattack",
                name,
                value=removed,
                remaining=sum(effect.kind == "guts" for effect in hero.effects),
            )
        )
        self.chicken_calls += 4

    def _training_card(self, actor: int, color: Color, events: list[Event]) -> None:
        period = self.player_turns % 4
        if (
            self.rules.training_cycle
            and period < 3
            and color == ("quick", "arts", "buster")[period]
        ):
            self._apply(
                actor,
                None,
                (Effect("charge", 2000), Effect("np-damage", 50, uses=5)),
                "Training Menu",
                events,
            )

    def _start_training_turn(self, events: list[Event]) -> None:
        if not self.rules.training_cycle:
            return
        turn_kind = self.player_turns % 4
        for enemy in self.opponents:
            if enemy.hp:
                if turn_kind == 3:
                    enemy.add(Effect("np-resist", -750, turns=1))
                else:
                    card: Color = (
                        "quick" if turn_kind == 0 else "arts" if turn_kind == 1 else "buster"
                    )
                    enemy.add(Effect(card, 50, turns=1))
        events.append(
            Event(
                "training-menu",
                "Captain Scáthach",
                name=("quick", "arts", "buster", "exam")[turn_kind],
            )
        )

    def _enemy_guard(self, slot: int, bypass: bool, pierce: bool) -> Active | None:
        enemy = self.opponents[slot]
        active = next((row for row in enemy.effects if row.kind == "chance-evade"), None)
        if active is not None and not bypass and self.random.randrange(1000) < active.value:
            return active
        return enemy.evade(bypass, pierce)

    def _women_on_frontline(self) -> int:
        return sum(2 in self.team[index].fighter.traits for index in self.living)

    def _kiyohime_jealousy(self, loss: int, gain: int, events: list[Event]) -> None:
        self._drain_np(self.living, loss, "Kiyohime", events)
        self.opponents[0].charge = min(5, self.opponents[0].charge + gain)
        events.append(
            Event("enemy-charge", "Kiyohime", value=gain, remaining=self.opponents[0].charge)
        )

    def _drain_np(
        self, indices: tuple[int, ...], amount: int, name: str, events: list[Event]
    ) -> None:
        for index in indices:
            ally = self.allies[index]
            loss = min(ally.gauge, amount)
            ally.gauge -= loss
            events.append(
                Event(
                    "np-drain",
                    name,
                    self.team[index].fighter.name,
                    value=loss,
                    remaining=ally.gauge,
                )
            )

    def _fionn_hunt(self, events: list[Event]) -> None:
        if any(self.allies[index].has("taunt") for index in self.living):
            return
        target = next(
            (
                index
                for index in self.living
                if 2 in self.team[index].fighter.traits
                and not self.allies[index].has("guardian-hunted")
            ),
            None,
        )
        if target is not None:
            self._drain_np((target,), 3000, "Girl Hunt", events)
            self._strip_ally(target, "Girl Hunt", events)
            self.allies[target].add(Effect("guardian-hunted", unremovable=True))

    def _strip_ally(
        self,
        index: int,
        source: str,
        events: list[Event],
        *,
        all_buffs: bool = False,
        kinds: frozenset[EffectKind] | None = None,
    ) -> None:
        effects = self.allies[index].effects
        for i in range(len(effects) - 1, -1, -1):
            effect = effects[i]
            if (
                not effect.unremovable
                and effect.value >= 0
                and effect.kind not in _NON_POSITIVE_EFFECTS
                and (kinds is None or effect.kind in kinds)
            ):
                effects.pop(i)
                ally = self.allies[index]
                if effect.kind == "max-hp" and ally.hp is not None and ally.max_hp is not None:
                    ally.max_hp -= effect.value
                    ally.hp = min(ally.hp, ally.max_hp)
                events.append(Event("dispel", source, self.team[index].fighter.name, effect.kind))
                if not all_buffs:
                    return

    def _knight_start(self, events: list[Event]) -> None:
        available = tuple(
            dict.fromkeys(
                enemy.class_name
                for enemy, state in zip(self.enemies, self.opponents, strict=True)
                if state.hp
            )
        )
        self.knight_formation = self.random.choice(available)
        names = {
            "saber": "Charge Formation",
            "lancer": "Swarm Formation",
            "archer": "Firing Formation",
        }
        name = names[self.knight_formation]
        events.append(Event("enemy-cycle", name))
        for enemy, state in zip(self.enemies, self.opponents, strict=True):
            if not state.hp:
                continue
            if self.knight_formation != enemy.class_name:
                state.add(Effect("special-defense", 800, turns=1, unremovable=True))
            elif enemy.combat:
                state.charge = enemy.combat.charges
                if enemy.class_name == "saber":
                    state.add(Effect("pierce", turns=1))
                elif enemy.class_name == "lancer":
                    state.add(Effect("attack", 500, turns=1))
        for index in self.living:
            if self.knight_formation == "saber":
                self.allies[index].add(Effect("defense", -200, turns=1))
            elif self.knight_formation == "lancer":
                self._strip_ally(index, name, events)
            else:
                self.allies[index].add(Effect("buff-block", turns=1))

    def _knight_reaction(self, actor: int, slot: int, events: list[Event]) -> None:
        if self.knight_formation == "lancer":
            self.allies[actor].add(Effect("np-gain", -100, turns=1))
        elif self.knight_formation in {"saber", "archer"}:
            bonus = (
                Effect("flat", 500, turns=1)
                if self.knight_formation == "saber"
                else Effect("defense", 100, turns=1)
            )
            for state in self.opponents:
                if state.hp:
                    state.add(bonus)
        events.append(Event("enemy-response", self.enemies[slot].name, name=self.knight_formation))

    def _witch_shield(self, slot: int) -> bool:
        return (
            self.rules.witch_summons
            and slot + 1 == self.rules.victory_slot
            and any(
                state.hp and enemy.form.startswith("diorama-soldier")
                for enemy, state in zip(self.enemies, self.opponents, strict=True)
            )
        )

    def _bb_support_loss(self, source: Opponent, events: list[Event]) -> None:
        bb = self.opponents[1]
        if bb.hp:
            for effect in (
                Effect("attack", 500, turns=5),
                Effect("defense", 250, turns=5),
                Effect("critical-rate", 250, turns=5),
            ):
                self._enemy_defeat_effect(source, self.enemies[1], bb, effect, events)
        if source.form == "extra-himiko":
            for enemy, state in zip(self.enemies, self.opponents, strict=True):
                if state.hp:
                    self._enemy_defeat_effect(
                        source, enemy, state, Effect("max-hp", state.max_hp // 2, turns=5), events
                    )

    def _bb_silence(self, events: list[Event]) -> bool:
        if self.player_turns - self.bb_silence_turn < 3 or self.random.randrange(4) != 0:
            return False
        self.bb_silence_turn = self.player_turns
        target = self.random.choice(self._targeted_allies())
        effect = self.random.choice(
            (
                Effect("stun", turns=1),
                Effect("np-seal", turns=3),
                Effect("skill-seal", turns=3),
            )
        )
        self.allies[target].add(replace(effect, turns=(effect.turns or 0) + 1))
        events.append(
            Event(
                "enemy-debuff",
                "Please behave♡",
                self.team[target].fighter.name,
                effect.kind,
                remaining=effect.turns,
            )
        )
        return True

    def _tactical_bomb(self, events: list[Event]) -> None:
        if self.player_turns - self.wave_start_turn != 3:
            return
        bombs = tuple(
            (enemy, state)
            for enemy, state in zip(self.enemies, self.opponents, strict=True)
            if enemy.form == "teaching-bomb" and state.hp
        )
        for enemy, state in bombs:
            if self.living:
                self._apply(
                    self.living[0],
                    None,
                    (Effect("hp-loss", 3000, target="party"),),
                    enemy.name,
                    events,
                )
            state.hp = 0
            events.append(Event("enemy-cycle", enemy.name, name="Time Bomb"))
        if bombs:
            self.training_burned = True
            for enemy, state in zip(self.enemies, self.opponents, strict=True):
                if enemy.form.startswith("teaching-book"):
                    state.hp = 0
            self.reserve = deque(
                row for row in self.reserve if not row.form.startswith("teaching-book")
            )
            self._refill("hit", events)
            events.append(Event("enemy-cycle", "The textbook turned to ash"))

    def _mansion_grudge(self, source: Opponent, events: list[Event]) -> None:
        for index in self.living:
            self.allies[index].add(Effect("curse", 300, turns=5))
        remaining = tuple(index for index, state in enumerate(self.opponents) if state.hp)
        if remaining:
            target = self.random.choice(remaining)
            self._enemy_defeat_effect(
                source,
                self.enemies[target],
                self.opponents[target],
                Effect("attack", 300, turns=5),
                events,
            )
        events.append(Event("enemy-cycle", source.name, name="Vengeful Curse Propagation"))

    def _dream_absorb(self, *, initial: bool, events: list[Event]) -> None:
        boss = self.opponents[1]
        if not boss.hp:
            return
        consumed = 0
        for index, state in enumerate(self.opponents):
            if index != 1 and state.hp:
                consumed += 1
                state.hp = 0
                events.append(
                    Event("soul-release", "Incomplete Homunculus", self.enemies[index].name)
                )
        if not initial:
            self.dream_souls += consumed
            if self.dream_souls < 2:
                return
            self.dream_souls -= 2
            boss.hp = min(boss.max_hp, boss.hp + 10000)
        for effect in (
            Effect("attack", 200, unremovable=True),
            Effect("special-defense", 200, unremovable=True),
            Effect("guts", 5000, turns=3, uses=2, unremovable=True),
        ):
            boss.add(effect)
        events.append(
            Event(
                "enemy-cycle",
                "Incomplete Homunculus",
                name="Assimilating Soul" if initial else "Soul Cannibalization",
            )
        )

    def _hera_next_labour(self) -> None:
        boss = self.opponents[0]
        turn = self.player_turns + 1
        names = (
            "Nemean Lion",
            "Lernaean Hydra",
            "Ceryneian Hind",
            "Erymanthian Boar",
            "Augean Stables",
            "Stymphalian Birds",
            "Cretan Bull",
            "Mares of Diomedes",
            "Belt of the Amazon Queen",
            "Geryon's Cattle",
            "Golden Apples of the Hesperides",
            "Cerberus",
        )
        if turn > len(names):
            return
        name = names[turn - 1]
        events = [Event("enemy-cycle", "Heracles", name=name)]
        boss_effects: dict[int, tuple[Effect, ...]] = {
            1: (
                Effect("defense", 500, turns=3, unremovable=True),
                Effect("ignore-defense", turns=3),
            ),
            3: (Effect("immobilization-immune", uses=4, unremovable=True),),
            6: (Effect("pierce", turns=3), Effect("critical-rate", 200, turns=3, unremovable=True)),
            7: (
                Effect("attack", 300, turns=3, unremovable=True),
                Effect("critical-damage", 400, turns=3),
            ),
            9: (
                Effect("enemy-charge", 1, turns=3, unremovable=True),
                Effect("np-damage", 300, turns=3),
            ),
            12: (
                Effect("critical-rate", 1000, turns=1, uses=1, unremovable=True),
                Effect("pierce", turns=1, uses=2, unremovable=True),
            ),
        }
        for effect in boss_effects.get(turn, ()):
            boss.add(effect)
        debuffs: dict[int, tuple[Effect, ...]] = {
            2: (Effect("poison", 1000, turns=3),),
            4: (Effect("attack", -200, turns=3), Effect("hera-boar-delay", turns=1)),
            5: (Effect("buff-block", turns=3, uses=2),),
            11: (Effect("np-seal", turns=1), Effect("skill-seal", turns=1)),
        }
        for index in self.living:
            if turn == 5:
                self._remove_defense(name, index, events, all_buffs=True)
            if not self.allies[index].has("debuff-immune"):
                for effect in debuffs.get(turn, ()):
                    self.allies[index].add(effect)
                    events.append(
                        Event(
                            "enemy-debuff",
                            name,
                            self.team[index].fighter.name,
                            effect.kind,
                            effect.value,
                            effect.turns,
                        )
                    )
        if turn == 4 and any(203000 in self.team[index].fighter.traits for index in self.living):
            boss.add(Effect("attack", -200, turns=3))
        if turn == 12:
            boss.charge = 5
        self.hera_opening = tuple(events)

    def _hera_adapt(self, card: CardType, events: list[Event]) -> None:
        self.hera_revives += 1
        boss = self.opponents[0]
        resists = tuple(_CARD_RESISTANCE.values()) if card == "extra" else (_CARD_RESISTANCE[card],)
        for kind in resists:
            boss.add(Effect(kind, 150 if card == "extra" else 300, turns=2))
        if self.hera_revives == 4:
            for index in self.living:
                self.allies[index].add(Effect("defense", -300, turns=5))
            boss.add(Effect("debuff-immune", uses=3))
            events.append(Event("enemy-cycle", "Heracles", name="Berserker's Roar"))
        if self.hera_revives >= 8:
            boss.add(Effect("buster", 300, turns=5))
            if self.hera_revives > 8:
                boss.charge = min(5, boss.charge + 2)

    def _dream_gather(self, events: list[Event]) -> None:
        openings = (index for index, state in enumerate(self.opponents) if not state.hp)
        count = 2 if self.player_turns >= 6 else 1
        for slot, _ in zip(openings, range(count), strict=False):
            ghost = replace(self.rules.reinforcements[0], slot=slot + 1)
            self.enemies[slot] = ghost
            self.opponents[slot] = self._new_enemy(ghost)
            events.append(Event("reinforcement", ghost.name, value=ghost.hp, remaining=ghost.slot))

    def _medb_guard(self, slot: int) -> int:
        if slot != 2:
            return 0
        return 450 * sum(state.hp > 0 for state in self.opponents[:2])

    def _appetite_guard(self, ally: int, slot: int) -> int:
        target = self.opponents[slot]
        appetite = self.enemies[slot].appetite
        if appetite and target.resistance_stacks and not self.allies[ally].has("regen"):
            target.resistance_stacks -= 1
            return appetite[1]
        return 0

    def _appetite_drain(self, ally: int, slot: int, events: list[Event]) -> None:
        source = self.enemies[slot]
        target = self.allies[ally]
        if not source.appetite or not target.hp or target.has("regen"):
            return
        loss = min(source.appetite[0], target.hp - 1)
        target.hp -= loss
        state = self.opponents[slot]
        state.hp = min(state.max_hp, state.hp + source.appetite[0])
        events.append(
            Event(
                "enemy-hit",
                source.name,
                self.team[ally].fighter.name,
                "HP absorption",
                loss,
                target.hp,
            )
        )

    def _gluttony_start(self, events: list[Event]) -> None:
        enemy = self.rules.soul_gluttony
        if enemy is None or self.wave != 3 or any(self.hp) or self.gluttony_called:
            return
        self.gluttony_called = True
        self.enemies = [enemy]
        self.opponents = [self._new_enemy(enemy)]
        events.append(Event("reinforcement", enemy.name, value=enemy.hp, remaining=1))
        for index in self.living:
            for _ in range(3):
                self._strip_ally(index, "Knife of Partition", events)

    def _medb_gaze(self, *, initial: bool, events: list[Event]) -> None:
        boss = self.opponents[2]
        if not boss.hp:
            return
        cu = tuple(
            index
            for index in self.living
            if self.team[index].fighter.traits & {300100, 502100, 300700, 702000}
        )
        if cu:
            if boss.charge >= 4:
                return
            for state in self.opponents:
                if state.hp and not state.has("pierce"):
                    state.add(Effect("pierce", turns=2, unremovable=True))
            target = self.random.choice(cu)
            if self.random.randrange(100) < 45:
                self.allies[target].add(Effect("stun", turns=1 if initial else 2))
                boss.add(Effect("charm", turns=1))
                boss.charge = 4
            events.append(Event("enemy-cycle", "Medb by the Sea", name="Numbing Hot Gaze"))
        else:
            for index in self.living:
                ally = self.allies[index]
                chance = 30 + (40 if ally.has("medb-charm-vulnerability") else 0)
                if self.random.randrange(100) < chance:
                    ally.consume("medb-charm-vulnerability")
                    ally.add(Effect("charm", turns=1 if initial else 2))
                    events.append(
                        Event(
                            "enemy-debuff",
                            "Medb by the Sea",
                            self.team[index].fighter.name,
                            "charm",
                        )
                    )
                ally.add(Effect("medb-charm-vulnerability", turns=3, uses=1))

    def _mansion_retaliation(self, index: int, source: Opponent, events: list[Event]) -> None:
        if (effect := source.ward_retaliation) is not None:
            self.allies[index].add(effect)
            for target in self.living:
                self.allies[target].add(Effect("curse", 2000, turns=5))
            events.append(
                Event(
                    "enemy-debuff",
                    source.name,
                    self.team[index].fighter.name,
                    effect.kind,
                    effect.value,
                    effect.turns,
                )
            )

    def _tactical_guard(self, events: list[Event]) -> None:
        open_color = self.random.choice(("quick", "arts", "buster"))
        for state in self.opponents:
            if state.hp:
                for color, kind in _CARD_RESISTANCE.items():
                    if color != open_color:
                        state.add(Effect(kind, 900, turns=1, unremovable=True))
        events.append(
            Event("enemy-cycle", "Drill Instructor", name=f"Open to {open_color.title()}")
        )

    def _fergus_apply_terrain(self, index: int) -> None:
        ally = self.allies[index]
        ally.effects[:] = [
            row for row in ally.effects if row.kind not in {"terrain-buff-block", "terrain-np-seal"}
        ]
        if self.fergus_terrain == 1:
            ally.add(Effect("terrain-buff-block", unremovable=True))
        elif self.fergus_terrain == 3:
            ally.add(Effect("terrain-np-seal", unremovable=True))

    def _contract_wave(self, events: list[Event]) -> None:
        evil = sum(
            304 in self.team[index].fighter.traits for index in (*self.living, *self.waiting)
        )
        if evil >= 3:
            enemy = self.rules.contract_demands[self.wave - 1]
            self.enemies[enemy.slot - 1] = enemy
            self.opponents[enemy.slot - 1] = self._new_enemy(enemy)
        events.append(Event("enemy-cycle", "Devil Worshipper", name="Eloim Essaim"))

    def _contract_round(self, events: list[Event]) -> None:
        if self.wave != 3:
            return
        worshipper, daemon = self.opponents
        if not daemon.hp:
            worshipper.effects[:] = [row for row in worshipper.effects if not row.unremovable]
            for index in self.living:
                ally = self.allies[index]
                ally.effects[:] = [
                    row
                    for row in ally.effects
                    if row.kind not in {"contract-assassin", "contract-debt"}
                ]
            return
        round_in_wave = self.player_turns - self.wave_start_turn
        if self.living and (round_in_wave == 1 or round_in_wave % 3 == 0):
            index = self.random.choice(self.living)
            self._apply(index, None, (Effect("charge", 3000),), "Unreasonable Contract", events)
            self.allies[index].add(Effect("contract-debt", turns=2, unremovable=True))
            self.allies[index].add(Effect("contract-assassin", turns=4, unremovable=True))
            events.append(
                Event(
                    "enemy-debuff",
                    "Unreasonable Contract",
                    self.team[index].fighter.name,
                    "Class changes to Assassin",
                    remaining=3,
                )
            )

    def _fergus_turn_end(self, cast_np: bool, events: list[Event]) -> None:
        boss = self.opponents[0]
        if self.fergus_terrain == 0:
            self._drain_np(self.living, 3000, "Decayed Earth", events)
        elif self.fergus_terrain == 2 and self.living:
            self._apply(
                self.living[0],
                None,
                (Effect("hp-loss", 1500, target="party"),),
                "Pyroclastic Bullets",
                events,
            )
        elif self.fergus_terrain == 3 and boss.hp:
            gain = min(100000, boss.max_hp - boss.hp)
            boss.hp += gain
            events.append(Event("heal", "Heavenly Gospel", "Fergus", value=gain, remaining=boss.hp))
        if cast_np:
            self.fergus_terrain = (self.fergus_terrain + 1) % 5
            terrains = (
                "Decayed Earth",
                "Bottom of the Sea",
                "Pyroclastic Bullets",
                "Heavenly Gospel",
                "Calm Earth",
            )
            events.append(Event("weather", terrains[self.fergus_terrain]))
            boss.effects[:] = [row for row in boss.effects if row.kind != "chance-evade"]
            if self.fergus_terrain == 1:
                boss.add(Effect("chance-evade", 300, unremovable=True))
            for index in self.living:
                self._fergus_apply_terrain(index)
        if self.enemies[0].break_to is not None and self.fergus_threshold < 3:
            barrier = (700, 500, 300)[self.fergus_threshold]
            if boss.hp * 1000 <= boss.max_hp * barrier:
                self.fergus_threshold += 1
                self._fergus_np_strength(add_if_ready=False, events=events)

    def _fergus_np_strength(self, *, add_if_ready: bool, events: list[Event]) -> None:
        boss = self.opponents[0]
        weakening = next(
            (row for row in boss.effects if row.kind == "np-damage" and row.value < 0), None
        )
        if weakening is not None:
            boss.effects.remove(weakening)
        elif add_if_ready and self.fergus_rotations < 5:
            self.fergus_rotations += 1
            boss.add(Effect("np-damage", 200, unremovable=True))
        else:
            return
        events.append(Event("enemy-cycle", "Fergus", name="Caladbolg's rotation intensifies"))

    def _fergus_break(self, events: list[Event]) -> None:
        boss = self.opponents[0]
        restricted = any(row.kind == "np-damage" and row.value < 0 for row in boss.effects)
        boss.effects[:] = [
            row
            for row in boss.effects
            if row.kind != "np-seal" and (row.kind != "np-damage" or row.value >= 0)
        ]
        boss.charge = 4
        boss.add(Effect("np-damage", 200, turns=1))
        if restricted:
            boss.add(Effect("pierce", turns=1))
            boss.add(Effect("damage-cut", 1000000, uses=7, unremovable=True))
        events.append(Event("enemy-cycle", "Fergus", name="Behold the true power of Caladbolg"))

    def _witch_action(self, slot: int, action: int, events: list[Event]) -> bool:
        witch = self.opponents[slot]
        empty = [index for index, state in enumerate(self.opponents) if not state.hp]
        if witch.charge >= 2 and empty:
            summons = self.rules.reinforcements
            pick = self.random.randrange(len(summons))
            for destination, offset in zip(empty, (0, 1), strict=False):
                enemy = replace(summons[(pick + offset) % len(summons)], slot=destination + 1)
                self.enemies[destination] = enemy
                self.opponents[destination] = self._new_enemy(enemy)
                events.append(
                    Event("reinforcement", enemy.name, value=enemy.hp, remaining=enemy.slot)
                )
            witch.charge -= 2
            events.append(Event("enemy-skill", self.enemies[slot].name, name="Sprout"))
            return True
        if action <= 1:
            return False
        for index in self.living:
            fighter = self.team[index].fighter
            target = self.allies[index]
            if 103800 in fighter.traits:
                target.add(Effect("taunt", turns=3))
                for enemy, state in zip(self.enemies, self.opponents, strict=True):
                    if state.hp and enemy.combat:
                        state.charge = enemy.combat.charges
                events.append(Event("enemy-debuff", "Medea", fighter.name, "taunt", remaining=2))
                return True
            if 100100 in fighter.traits and not target.has("diorama-white-dress"):
                target.add(Effect("diorama-white-dress", unremovable=True))
                target.add(Effect("defense", -200, unremovable=True))
                events.append(Event("enemy-debuff", "Medea", fighter.name, "White Dress", -200))
                return True
        drain_traits = {
            500100,
            100100,
            100200,
            200100,
            300100,
            400100,
            600100,
            600200,
            700100,
            200200,
        }
        drained = False
        for index in self.living:
            if self.team[index].fighter.traits & drain_traits:
                ally = self.allies[index]
                loss = min(ally.gauge, 1000)
                ally.gauge -= loss
                events.append(Event("np-drain", "Medea", self.team[index].fighter.name, value=loss))
                drained = True
        if drained:
            witch.charge = min(5, witch.charge + 3)
        return drained

    def _outgoing_defense(self, actor: int, slot: int) -> int:
        return (
            self._oni_shell(slot)
            + self._unburned(slot, "defense")
            - (200 if self.rules.little_king and self.allies[actor].has("poison") else 0)
        )

    def _oni_shell(self, slot: int) -> int:
        if not self.rules.oni_arms or slot + 1 != self.rules.victory_slot:
            return 0
        return sum(250 for index, state in enumerate(self.opponents) if state.hp and slot != index)

    def _oni_arm_action(self, slot: int, events: list[Event]) -> None:
        assert self.rules.victory_slot is not None
        leader_slot = self.rules.victory_slot - 1
        leader = self.opponents[leader_slot]
        name = self.enemies[slot].name
        missing = next(
            (row for row in self.rules.reinforcements if not self.opponents[row.slot - 1].hp),
            None,
        )
        if missing is not None:
            raised = self._new_enemy(missing)
            raised.add(Effect("stun", turns=1))
            self.opponents[missing.slot - 1] = raised
            events.append(
                Event("reinforcement", missing.name, value=raised.hp, remaining=missing.slot)
            )
            return
        groups = (
            ({"evade", "invincible", "special-invincible"}, Effect("invincible", turns=1)),
            ({"np-gain", "regen-np"}, Effect("enemy-charge", 1, turns=3)),
            ({"regen", "max-hp"}, Effect("regen", 50000, turns=3)),
            ({"guts"}, Effect("guts", leader.max_hp // 10, turns=3, uses=1)),
            (
                {
                    "attack",
                    "buster",
                    "arts",
                    "quick",
                    "np-damage",
                    "power",
                    "flat",
                    "critical-damage",
                },
                Effect("attack", 150, turns=3),
            ),
            ({"defense", "damage-cut"}, Effect("defense", 150, turns=3)),
        )
        eligible = tuple(
            (kinds, reward)
            for kinds, reward in groups
            if any(
                item.kind in kinds and item.value >= 0 and not item.unremovable
                for index in self.living
                for item in self.allies[index].effects
            )
        )
        if eligible:
            kinds, reward = self.random.choice(eligible)
            for index in self.living:
                state = self.allies[index]
                for item in tuple(state.effects):
                    if item.kind in kinds and item.value >= 0 and not item.unremovable:
                        state.effects.remove(item)
                        if (
                            item.kind == "max-hp"
                            and state.max_hp is not None
                            and state.hp is not None
                        ):
                            state.max_hp -= item.value
                            state.hp = min(state.max_hp, state.hp)
                        events.append(
                            Event("oni-plunder", name, self.team[index].fighter.name, item.kind)
                        )
            leader.add(reward)
            events.append(
                Event(
                    "enemy-buff",
                    name,
                    self.enemies[leader_slot].name,
                    reward.kind,
                    reward.value,
                    reward.turns,
                )
            )
            return
        target = self.random.choice(self._targeted_allies())
        state = self.allies[target]
        if self.enemies[slot].form == "oni-left":
            loss = min(5000, state.gauge)
            state.gauge -= loss
            leader.charge = min(5, leader.charge + 2)
            events.append(
                Event(
                    "np-drain",
                    name,
                    self.team[target].fighter.name,
                    value=loss,
                    remaining=state.gauge,
                )
            )
        else:
            assert state.hp is not None
            state.hp = max(0, state.hp - 2000)
            leader.hp = min(leader.max_hp, leader.hp + 20000)
            events.append(
                Event("oni-plunder", name, self.team[target].fighter.name, "HP", 2000, state.hp)
            )
            if not state.hp:
                self._ally_defeat(target, name, events)

    def _hazard_add(self, target: int, stacks: int, source: str, events: list[Event]) -> None:
        state = self.allies[target]
        if state.hp == 0:
            return
        name = self.team[target].fighter.name
        for _ in range(stacks):
            if state.has("infection-immunity"):
                state.consume("infection-immunity")
                events.append(Event("infection-blocked", source, name))
            else:
                state.add(Effect("infection", 300, unremovable=True))
                events.append(
                    Event("infection", source, name, remaining=state.magnitude("infection") // 300)
                )

    def _hazard_wave_start(self, events: list[Event]) -> None:
        if not self.living:
            return
        if self.wave in {1, 4}:
            target = self.random.choice(self.living)
            self._hazard_add(target, 2 if self.wave == 4 else 1, "Outbreak", events)
        if self.wave in {3, 5}:
            for target in self.living:
                self._hazard_add(target, 1, "Outbreak", events)
        if self.wave in {4, 6}:
            for state in self.opponents:
                state.add(
                    Effect("defense", 200, turns=3) if self.wave == 4 else Effect("defense", 100)
                )
                if self.wave == 6:
                    state.add(Effect("attack", 100))

    def _hazard_treatment(self, amount: int, source: str, events: list[Event]) -> None:
        for target in self.living:
            state = self.allies[target]
            removed = 0
            for index in range(len(state.effects) - 1, -1, -1):
                if state.effects[index].kind == "infection":
                    del state.effects[index]
                    removed += 1
                    if removed == amount:
                        break
            if removed:
                events.append(
                    Event(
                        "infection-treatment",
                        source,
                        self.team[target].fighter.name,
                        value=removed,
                        remaining=state.magnitude("infection") // 300,
                    )
                )

    def _town_buff(
        self, state: State, target: str, source: str, effect: Effect, events: list[Event]
    ) -> None:
        if state.has("buff-block"):
            events.append(Event("buff-blocked", source, target, effect.kind))
        else:
            state.add(effect)
            events.append(Event("buff", source, target, effect.kind, effect.value, effect.turns))

    def _town_ritual(self, source: int, events: list[Event]) -> None:
        label = "Instant Mana☆Burst EX"
        for kind in ("attack", "defense"):
            for index in self.living:
                name = self.team[index].fighter.name
                self._town_buff(self.allies[index], name, label, Effect(kind, 200, turns=3), events)
            for index, state in enumerate(self.opponents):
                if index != source and state.hp:
                    name = self.enemies[index].name
                    self._town_buff(state, name, label, Effect(kind, 1000, turns=3), events)

    @staticmethod
    def _remove_town_buffs(state: State, name: str, source: str, events: list[Event]) -> bool:
        removed = [
            item
            for item in state.effects
            if item.value >= 0 and item.kind not in _NON_POSITIVE_EFFECTS and not item.unremovable
        ]
        if removed:
            state.effects[:] = [item for item in state.effects if item not in removed]
            hp_bonus = sum(item.value for item in removed if item.kind == "max-hp")
            if hp_bonus and isinstance(state, AllyState) and state.max_hp and state.hp is not None:
                state.max_hp -= hp_bonus
                state.hp = min(state.hp, state.max_hp)
            events.append(Event("town-dispel", source, name, value=len(removed)))
        return bool(removed)

    def _town_round_end(self, events: list[Event]) -> None:
        elapsed = self.player_turns - self.wave_start_turn
        for enemy, state in zip(self.enemies, self.opponents, strict=True):
            if not state.hp:
                continue
            if poison := state.magnitude("poison"):
                state.hp = max(0, state.hp - poison)
                events.append(
                    Event("poison", enemy.name, enemy.name, value=poison, remaining=state.hp)
                )
            if state.hp and elapsed == 3 and (enemy.form or "").startswith("town-ruffian"):
                self._remove_town_buffs(state, enemy.name, "Counterattack", events)
                state.add(Effect("attack", -500))
                state.add(Effect("poison", 5000))
                events.append(Event("town-demerit", enemy.name, name="Counterattack"))
        if elapsed < 2 or elapsed % 2 or not any(self.hp):
            return
        events.append(Event("town-siren", "The siren draws near…"))
        for affected, name in (
            *((self.allies[i], self.team[i].fighter.name) for i in self.living),
            *(
                (state, enemy.name)
                for enemy, state in zip(self.enemies, self.opponents, strict=True)
                if state.hp
            ),
        ):
            if self._remove_town_buffs(affected, name, "Rulebreakers caught!", events):
                affected.add(Effect("attack", -500, turns=2, unremovable=True))
                affected.add(Effect("stun", turns=1, unremovable=True))
                events.append(Event("town-penalty", "Rulebreakers caught!", name))

    def _finish_training_turn(self, events: list[Event]) -> None:
        if not self.rules.training_cycle:
            return
        if self.player_turns % 4 == 0 and not self.exam_hit:
            self.additional_training = 3
            events.append(Event("additional-training", "Captain Scáthach"))
        elif self.additional_training:
            self.additional_training -= 1
            for index in self.living:
                ally = self.allies[index]
                name = self.team[index].fighter.name
                if ally.hp is not None:
                    ally.hp = max(0, ally.hp - 500)
                    events.append(
                        Event(
                            "training-hp-loss",
                            "Captain Scáthach",
                            name,
                            value=500,
                            remaining=ally.hp,
                        )
                    )
                    if ally.hp == 0:
                        self._ally_defeat(index, "Captain Scáthach", events)
                if self.additional_training == 0 and ally.hp != 0:
                    multiplier = 2 if 6021 in self.team[index].fighter.traits else 1
                    self._apply(
                        index,
                        None,
                        (
                            Effect("charge", 5000 * multiplier),
                            Effect("np-damage", 200 * multiplier, uses=5),
                        ),
                        "Fruits of Training",
                        events,
                    )
        self.exam_hit = False

    def _damage_cut(self, slot: int, events: list[Event]) -> int:
        state = self.opponents[slot]
        amount = state.damage_cut()
        if amount:
            uses = sum(item.uses or 0 for item in state.effects if item.kind == "damage-cut")
            events.append(
                Event("fortification", self.enemies[slot].name, value=amount, remaining=uses)
            )
        return amount

    def _siege(self, slot: int, amount: int, events: list[Event]) -> None:
        if self.enemies[slot].siege_threshold:
            victim = self.opponents[slot]
            victim.siege += amount
            events.append(
                Event("siege", self.enemies[slot].name, value=amount, remaining=victim.siege)
            )

    def _fracture(self, slot: int, count: int, events: list[Event]) -> None:
        enemy, victim = self.enemies[slot], self.opponents[slot]
        if enemy.fracture is None:
            return
        updated = min(10, victim.fractures + count)
        if updated != victim.fractures:
            events.append(
                Event(
                    "fracture",
                    enemy.name,
                    name=enemy.fracture,
                    value=updated - victim.fractures,
                    remaining=updated,
                )
            )
            victim.fractures = updated

    def _reborn(self, slot: int, events: list[Event]) -> None:
        state, enemy = self.opponents[slot], self.enemies[slot]
        state.fractures -= 2
        events.append(Event("reborn", enemy.name, remaining=state.fractures))
        for index, victim in enumerate(self.opponents):
            if index != slot and victim.hp:
                self._fracture(index, 2, events)

    def _color(self, command: Command) -> Color:
        if command.card != "np":
            return command.card
        fighter = self.team[command.actor].fighter
        np = fighter.phantasm or fighter.support_np
        if np is None:
            raise DomainError("This Servant has no modeled NP.")
        return np.card

    def _commands(
        self,
        commands: tuple[Command, ...],
        target: int,
        events: list[Event],
    ) -> None:
        if len(commands) > 3 or any(row.actor not in self.card_users for row in commands):
            raise DomainError("Choose up to three commands from living Servants who can act.")
        faces = Counter(Card(row.actor, row.card) for row in commands if row.card != "np")
        if faces - Counter(self.hand()):
            raise DomainError("A normal card is unavailable in this scenario's hand.")
        nps = [row.actor for row in commands if row.card == "np"]
        if len(nps) != len(set(nps)) or any(
            index not in self.np_users or self.allies[index].gauge < 10_000 for index in nps
        ):
            raise DomainError(
                "All selected NPs must be distinct, available and charged before the chain."
            )
        colors = tuple(self._color(row) for row in commands)
        if not colors:
            return
        mighty = len(set(colors)) == 3
        color_chain = len(colors) == 3 and colors.count(colors[0]) == 3
        arts_chain = color_chain and colors[0] == "arts"
        buster_chain = color_chain and colors[0] == "buster"
        first_damage = 500 if mighty or colors[0] == "buster" else 0
        first_refund = 1000 if mighty or colors[0] == "arts" else 0
        brave = len(commands) == 3 and len({row.actor for row in commands}) == 1
        if arts_chain:
            for index in dict.fromkeys(row.actor for row in commands):
                self._apply(index, None, (Effect("charge", 2000),), "Arts chain", events)
        chain = 0
        previous: int | None = None
        sequence: list[tuple[int, CardType | Literal["np"], bool]] = [
            (row.actor, row.card, row.critical) for row in commands
        ]
        if brave:
            sequence.append((commands[-1].actor, "extra", False))
        for position, (index, card, critical) in enumerate(sequence):
            if self.cleared or not any(self.hp):
                break
            if index not in self.able:
                continue
            if not self.opponents[target].hp and (index != previous or card == "np"):
                target = self._retarget()
            if card == "np":
                self._attack(index, target, chain, events)
                chain += 1
            else:
                chain = 0
                self._face(
                    index,
                    target,
                    card,
                    min(position, 2),
                    CardBonuses(
                        first_damage,
                        first_refund,
                        critical,
                        (3500 if color_chain else 2000) if card == "extra" else 1000,
                        200 if buster_chain and card == "buster" else 0,
                    ),
                    events,
                )
            previous = index
        if color_chain and colors[0] in self.rules.chains and colors[0] not in self.chain_progress:
            color = colors[0]
            self.chain_progress.add(color)
            for enemy in self.opponents:
                enemy.effects[:] = [
                    item
                    for item in enemy.effects
                    if not (item.kind == color and item.turns is None and item.value == 50)
                ]
            events.append(
                Event(
                    "chain-objective",
                    self.enemies[0].name,
                    name=color,
                    remaining=len(self.rules.chains - self.chain_progress),
                )
            )
            if self.cleared and any(self.hp):
                events.append(Event("withdraw", self.enemies[0].name))

    def _retarget(self) -> int:
        return self.target_slot(
            max(slot for slot, victim in enumerate(self.opponents) if victim.hp)
        )

    def target_slot(self, index: int) -> int:
        guards = tuple(
            slot for slot, state in enumerate(self.opponents) if state.hp and state.has("taunt")
        )
        return guards[0] if guards and index not in guards else index

    def _enemy_hit(
        self,
        slot: int,
        target: int,
        move: EnemyAttack,
        use_np: bool,
        sure_hit: bool,
        critical: bool,
        events: list[Event],
    ) -> None:
        enemy, state = self.enemies[slot], self.opponents[slot]
        row, victim = self.team[target], self.allies[target]
        stats = row.fighter.combat
        assert stats is not None and victim.hp is not None
        np = move.np_name if use_np else f"{move.normal}{' critical' if critical else ''}"
        color: CardType = (
            ("extra" if enemy.np_is_extra else move.np_card) if use_np else move.normal
        )
        hits = move.np_hits if use_np else move.hits
        pierce = state.has("pierce")
        blocked = victim.evade(sure_hit or state.has("sure-hit") or pierce, pierce)
        if blocked is None:
            affinity, attribute = self.matchup(target, slot, incoming=True)
            multiplier = move.np_value if use_np else 1000
            trait = move.np_poison_multiplier if use_np and victim.has("poison") else 1000
            if use_np and (bonus := enemy.np_bonus_trait) and bonus[0] in row.fighter.traits:
                trait = bonus[1]
            actor = NPActor(
                move.atk,
                multiplier,
                CARD_FACTORS[color][0][0],
                0,
                move.class_rate,
                0,
                hits,
                trait,
            )
            result = np_range(
                Region.NA,
                actor,
                NPTarget(victim.hp, affinity, attribute, 1000),
                Modifiers(
                    0
                    if color == "extra"
                    else state.magnitude(color) - victim.magnitude(_CARD_RESISTANCE[color]),
                    0,
                    state.magnitude("attack")
                    + state.magnitude("salon-fangs")
                    + (state.magnitude("wisdom-power") if state.has("invincible") else 0)
                    + self._active_aura().attack
                    + self._unburned(slot, "attack")
                    - 400 * self._witch_shield(slot)
                    + (300 if self.rules.fergus_fields and self.fergus_terrain == 0 else 0)
                    + (300 if self.rules.martial_might and use_np else 0)
                    + (
                        500
                        if self.rules.beach_medb
                        and enemy.form == "beach-fan"
                        and self.opponents[2].hp
                        else 0
                    ),
                    0
                    if state.has("ignore-defense") or (use_np and enemy.np_ignore_defense)
                    else victim.magnitude("defense"),
                    (
                        state.magnitude("critical-damage")
                        + state.magnitude("salon-hair")
                        + self._active_aura().critical
                        + self._unburned(slot, "critical-damage")
                        if critical
                        else 0
                    )
                    + state.magnitude(
                        "power",
                        (row.fighter.traits - {304}) | {303}
                        if victim.has("contract-good")
                        else row.fighter.traits,
                    )
                    + (2000 if enemy.form == "device-phantom" else 0),
                    state.magnitude("np-damage") if use_np else 0,
                    0,
                    0,
                    state.magnitude("flat"),
                    -victim.damage_cut(),
                ),
                self._damage_constants(),
                bonuses=CardBonuses(critical=critical),
            )
            damage = result.maximum_damage if self.roll == "low" else result.minimum_damage
            victim.consume("defense")
            victim.hp = max(0, victim.hp - damage)
            events.append(
                Event(
                    "enemy-np" if use_np else "enemy-hit",
                    enemy.name,
                    row.fighter.name,
                    np,
                    damage,
                    victim.hp,
                )
            )
            if damage and victim.hp and (healing := victim.magnitude("heal-when-hit")):
                victim.consume("heal-when-hit")
                self._apply(target, None, (Effect("heal", healing),), "Heal when hit", events)
            if use_np and move.np_defense_down and victim.hp:
                victim.add(Effect("defense", -move.np_defense_down, turns=move.np_debuff_turns))
            if use_np and move.np_gain_down and victim.hp:
                victim.add(Effect("np-gain", -move.np_gain_down, turns=move.np_debuff_turns))
            if use_np and enemy.np_charge_loss and victim.hp:
                loss = min(victim.gauge, enemy.np_charge_loss)
                victim.gauge -= loss
                events.append(
                    Event(
                        "np-drain", enemy.name, row.fighter.name, value=loss, remaining=victim.gauge
                    )
                )
            if use_np and victim.hp:
                for effect in enemy.np_debuffs:
                    if effect.kind == "pistol-poison" and victim.has("pistol-poison"):
                        continue
                    victim.add(replace(effect, turns=(effect.turns or 0) + 1))
                    events.append(
                        Event(
                            "enemy-debuff",
                            enemy.name,
                            row.fighter.name,
                            effect.kind,
                            effect.value,
                            effect.turns,
                        )
                    )
        else:
            events.append(
                Event("blocked", enemy.name, row.fighter.name, blocked.kind, remaining=blocked.uses)
            )
        if not use_np and victim.hp:
            if self.rules.book_stories and self.player_turns - (state.changed_turn or 0) < 3:
                if enemy.form == "story-book-fire":
                    victim.add(Effect("burn", 200, turns=4))
                elif enemy.form == "story-book-wind" and not victim.has("debuff-immune"):
                    victim.add(Effect("critical-damage", -200, turns=4))
            if enemy.normal_max_hp_loss and victim.max_hp is not None:
                victim.max_hp = max(1, victim.max_hp - enemy.normal_max_hp_loss)
                victim.hp = min(victim.hp, victim.max_hp)
                events.append(
                    Event(
                        "max-hp-loss",
                        enemy.name,
                        row.fighter.name,
                        value=enemy.normal_max_hp_loss,
                        remaining=victim.max_hp,
                    )
                )
            if state.has("wisdom-drain"):
                victim.hp = max(1, victim.hp - 3000)
                state.hp = min(state.max_hp, state.hp + 3000)
                events.append(
                    Event("enemy-hit", enemy.name, row.fighter.name, "HP drain", 3000, victim.hp)
                )
            for effect in enemy.normal_debuffs:
                victim.add(effect)
                events.append(
                    Event(
                        "enemy-debuff",
                        enemy.name,
                        row.fighter.name,
                        effect.kind,
                        effect.value,
                        effect.turns,
                    )
                )
            for trigger, applied in (("on-hit-atk-down", "attack"), ("on-hit-def-down", "defense")):
                value = sum(effect.value for effect in state.effects if effect.kind == trigger)
                if value:
                    kind: EffectKind = "attack" if applied == "attack" else "defense"
                    victim.add(Effect(kind, -value, turns=4))
                    events.append(
                        Event("enemy-debuff", enemy.name, row.fighter.name, kind, -value, 3)
                    )
        if (
            use_np
            and move.np_death
            and self.combat
            and victim.hp
            and not victim.has("death-immune")
        ):
            if self.rules.shining_crown:
                candidates = (500, 800) if 2000 in row.fighter.traits else (500,)
                died = any(
                    self.random.randrange(1_000_000) < rate * row.fighter.death_rate
                    for rate in candidates
                )
            else:
                died = self.combat.targeting == "focus"
            if died:
                victim.hp = 0
                events.append(Event("instant-death", enemy.name, row.fighter.name, np))
        if enemy.infection_party:
            for recipient in self.living:
                self._hazard_add(recipient, 1, enemy.name, events)
        elif enemy.infection:
            self._hazard_add(target, enemy.infection, enemy.name, events)
        if use_np and enemy.np_dispel_all:
            victim.effects[:] = [
                effect
                for effect in victim.effects
                if effect.unremovable or effect.value < 0 or effect.kind in _NON_POSITIVE_EFFECTS
            ]
            events.append(
                Event(
                    "dispel" if self.rules.witch_summons else "oni-plunder",
                    enemy.name,
                    row.fighter.name,
                    "buffs",
                )
            )
        if self.rules.little_king and victim.hp and not victim.has("debuff-immune"):
            victim.add(Effect("poison", 500, turns=2))
            events.append(Event("enemy-debuff", enemy.name, row.fighter.name, "poison", 500, 1))
        if self.rules.kiyohime and use_np and victim.hp and self.random.randrange(2):
            victim.add(Effect("stun", turns=2))
            events.append(Event("enemy-debuff", enemy.name, row.fighter.name, "stun", remaining=1))
        if self.rules.fergus_fields and self.fergus_terrain == 2 and victim.hp:
            victim.add(Effect("burn", 500, turns=6))
        if self.rules.beach_medb and slot == 2 and use_np and victim.hp:
            shots = 1 + sum(self.random.randrange(100) < 60 for _ in range(4))
            victim.add(Effect("defense", -100 * shots, turns=4))
            events.append(
                Event("enemy-debuff", enemy.name, row.fighter.name, "Nice Shot", value=shots)
            )
        if (
            self.rules.chivalry
            and self.knight_formation == "archer"
            and enemy.class_name == "archer"
            and not use_np
        ):
            self._strip_ally(target, enemy.name, events, all_buffs=True)
        if enemy.form == "forest-middle" and not use_np:
            self._strip_ally(target, enemy.name, events)
        if enemy.appetite:
            self._appetite_drain(target, slot, events)
        if self.rules.hera and victim.hp and critical and self.player_turns >= 2:
            victim.add(Effect("poison", 1000, turns=4))
            victim.add(Effect("hera-hydra-delay", turns=4))
        if self.rules.hera and victim.hp and 8 <= self.player_turns <= 10:
            victim.hp = max(1, victim.hp - 500)
            state.hp = min(state.max_hp, state.hp + 500)
            for position in reversed(range(len(state.effects))):
                status = state.effects[position]
                if not status.unremovable and (
                    status.value < 0 or status.kind in _NON_POSITIVE_EFFECTS
                ):
                    state.effects.pop(position)
                    break
        if victim.hp:
            gain = refund_per_hit(
                stats.defense_np,
                1000,
                move.dealt_rate,
                0,
                victim.magnitude("np-gain"),
            ) * len(hits)
            victim.gauge = min(row.fighter.cap, victim.gauge + gain)
        else:
            self._ally_defeat(target, enemy.name, events)
            if self.rules.centaur_bride and not victim.hp and 2 in row.fighter.traits:
                state.charge = move.charges
                events.append(
                    Event("enemy-charge", enemy.name, name="Love Hunter", remaining=state.charge)
                )

    def _ally_defeat(self, index: int, source: str, events: list[Event]) -> None:
        ally = self.allies[index]
        name = self.team[index].fighter.name
        for effect in ally.effects:
            if effect.kind == "guts":
                ally.effects.remove(effect)
                if self.rules.wolf_game:
                    events.append(Event("wolf-expelled", name, name="Absolute Death and Expulsion"))
                    break
                ally.hp = effect.value
                events.append(Event("guts", name, value=effect.value))
                return
        events.append(Event("ally-defeat", source, name))
        if ally.has("curse-on-defeat"):
            for recipient in self.living:
                self.allies[recipient].add(Effect("defense", -200, turns=4))
                self.allies[recipient].add(Effect("curse", 1000, turns=4))
                self.allies[recipient].add(Effect("curse-amplify", 1000, turns=4))
                events.append(Event("curse-spread", name, self.team[recipient].fighter.name))

    def _incoming(
        self,
        responses: dict[int, tuple[Effect, ...]],
        events: list[Event],
    ) -> None:
        assert self.combat is not None
        if self.rules.army_attack_on_charge:
            self._darius_round(responses, events)
            return
        sacrifice_actor = self._sacrifice_enemy(events)
        acting = [
            slot
            for slot, state in enumerate(self.opponents)
            if state.hp and not state.has("stun") and not state.has("charm")
        ]
        if not acting:
            return
        if self.rules.town_rules:
            acting.sort(key=lambda slot: self.enemies[slot].class_name != "assassin")
        if (
            self.rules.oni_arms
            and len(acting) == 1
            and sum(bool(state.hp) for state in self.opponents) == 1
        ):
            lone = self.opponents[acting[0]]
            if not lone.last_enemy:
                lone.last_enemy = True
                lone.add(Effect("critical-rate", 300, unremovable=True))
                events.append(
                    Event("enemy-cycle", self.enemies[acting[0]].name, name="Wicked Monster")
                )
        counts: Counter[int] = Counter()
        fired = set()
        critical_used = False
        for cycle_slot in acting:
            self._enemy_cycles(cycle_slot, after_actions=False, events=events)
        for reaction_slot in acting:
            enemy = self.enemies[reaction_slot]
            move = enemy.combat
            assert move is not None
            if (
                enemy.charge_reaction
                and move.charges > 0
                and self.opponents[reaction_slot].charge >= move.charges
                and self.living
            ):
                target = min(self.living, key=lambda index: self.allies[index].hp or 0)
                self._enemy_hit(reaction_slot, target, move, True, False, False, events)
                self.opponents[reaction_slot].charge = 0
                fired.add(reaction_slot)
        if sacrifice_actor is not None:
            counts[sacrifice_actor] += 1
        disruptor = next((slot for slot in acting if self.enemies[slot].disrupt_hp), None)
        actions = (
            5 if self.rules.hera and 10 <= self.player_turns <= 12 else self.rules.enemy_actions
        )
        if self.rules.shining_crown:
            actions += self.opponents[0].magnitude("extra-enemy-action")
        for action in range(actions - (sacrifice_actor is not None) - (disruptor is not None)):
            if not self.living or self.cleared:
                break
            slot = next(
                (
                    index
                    for index in acting[action % len(acting) :] + acting[: action % len(acting)]
                    if (spec := self.enemies[index].combat) is not None
                    and self.opponents[index].hp
                    and not self.opponents[index].has("stun")
                    and not self.opponents[index].has("charm")
                    and counts[index]
                    < spec.max_actions + self.opponents[index].magnitude("extra-enemy-action")
                ),
                None,
            )
            if slot is None:
                break
            counts[slot] += 1
            enemy, state = self.enemies[slot], self.opponents[slot]
            move = enemy.combat
            assert move is not None
            if slot in responses and counts[slot] == 1:
                continue
            if state.fractures >= 4 and counts[slot] == 1 and self.policy == "early":
                self._reborn(slot, events)
                continue
            if (
                enemy.seal
                and self.combat.targeting == "focus"
                and counts[slot] == 1
                and not state.has("attack")
            ):
                for opponent in acting:
                    for effect in enemy.seal:
                        self.opponents[opponent].add(effect)
                events.append(Event("enemy-seal", enemy.name))
                continue
            if (
                move.opening_sabotage
                and self.combat.targeting == "focus"
                and self.enemy_rounds == 1
                and counts[slot] == 1
            ):
                for target in self.living:
                    self.allies[target].add(Effect("poison", 500, turns=5))
                    self.allies[target].add(Effect("attack", -90, turns=3))
                events.append(Event("enemy-sabotage", enemy.name, name="Sabotage A"))
                continue
            use_np = state.charge == move.charges and move.charges > 0 and not state.has("np-seal")
            if (
                self.rules.extra_two
                and slot == 1
                and not use_np
                and not state.has("skill-seal")
                and self._bb_silence(events)
            ):
                continue
            if (
                self.rules.fionn_guardian
                and not use_np
                and counts[slot] == 1
                and (self.enemy_rounds == 1 or self.enemy_rounds % 3 == 0)
                and not state.has("skill-seal")
                and self.random.randrange(100) >= 70
            ):
                state.add(Effect("chance-evade", 600, turns=2))
                state.add(Effect("guardian-face-exposure", 300, turns=3))
                events.append(Event("enemy-skill", enemy.name, name="Trouble with Women"))
                continue
            if (
                self.rules.witch_summons
                and slot + 1 == self.rules.victory_slot
                and not use_np
                and not state.has("skill-seal")
                and self._witch_action(slot, counts[slot], events)
            ):
                continue
            if (
                not use_np
                and enemy.form in {"oni-left", "oni-right"}
                and not state.has("skill-seal")
            ):
                self._oni_arm_action(slot, events)
                continue
            if (
                not use_np
                and enemy.form == "town-father"
                and counts[slot] == 1
                and len(self.living) >= 2
                and self.random.randrange(100) < 30
            ):
                self._town_ritual(slot, events)
                continue
            if use_np:
                state.charge = 0
                fired.add(slot)
                if self.rules.fergus_fields:
                    self.fergus_cast = True
                if enemy.transform is not None:
                    self._transform(slot, events)
                    continue
                for effect in enemy.np_before:
                    state.add(effect)
                if enemy.np_buffs or enemy.heal_party:
                    self._enemy_party_effects(slot, enemy.np_buffs, enemy.heal_party, events)
                    if move.np_value == 0:
                        events.append(Event("enemy-support-np", enemy.name, name=move.np_name))
                        continue
            elif enemy.normal_buffs:
                self._enemy_party_effects(slot, enemy.normal_buffs, 0, events)
                continue
            elif (
                self.combat.targeting == "focus"
                and counts[slot] == 1
                and enemy.stances
                and (len(acting) > 1 or not enemy.stance_requires_ally)
            ):
                stance = next(
                    (effect for effect in enemy.stances if not state.has(effect.kind)), None
                )
                if stance is not None:
                    self._enemy_party_effects(slot, (stance,), 0, events)
                    continue
            if use_np and move.np_area:
                targets = self.living
            else:
                eligible = self._targeted_allies()
                filtered = tuple(
                    index
                    for index in eligible
                    if self.team[index].fighter.catalog_id not in enemy.avoids_targets
                )
                if filtered:
                    eligible = filtered
                if enemy.priority_matchup:
                    best = max(self.matchup(index, slot, incoming=True)[0] for index in eligible)
                    eligible = tuple(
                        index
                        for index in eligible
                        if self.matchup(index, slot, incoming=True)[0] == best
                    )
                if enemy.prefers_poisoned and self.combat.targeting == "focus":
                    eligible = (
                        tuple(
                            index
                            for index in eligible
                            if any(
                                effect.kind in {"poison", "shell-poison", "pistol-poison"}
                                for effect in self.allies[index].effects
                            )
                        )
                        or eligible
                    )
                if self.combat.targeting == "focus":
                    targets = (min(eligible, key=lambda index: self.allies[index].hp or 0),)
                else:
                    targets = (eligible[(action + self.enemy_rounds - 1) % len(eligible)],)
            sure_hit = any(effect.kind == "sure-hit" for effect in responses.get(slot, ()))
            critical = bool(
                not use_np
                and not critical_used
                and self.combat.targeting == "focus"
                and move.critical_rate
                + state.magnitude("critical-rate")
                + self._unburned(slot, "critical-rate")
                + self._active_aura().critical
                > 0
            )
            if self.rules.hera:
                critical = not use_np and self.random.randrange(1000) < (
                    move.critical_rate + state.magnitude("critical-rate")
                )
            if self.rules.town_rules:
                critical = not use_np and self.random.randrange(1000) < (
                    move.critical_rate + state.magnitude("critical-rate")
                )
                if critical:
                    state.consume("critical-rate")
                if use_np and enemy.form == "town-father":
                    sure_hit = True
            critical_used |= critical
            for target in targets:
                if (
                    use_np
                    and enemy.np_dispel_defense
                    and (not self.rules.martial_might or 2000 in self.team[target].fighter.traits)
                ):
                    self._remove_defense(enemy.name, target, events)
                self._enemy_hit(slot, target, move, use_np, sure_hit, critical, events)
                if self.rules.hera and 3 <= self.player_turns <= 7:
                    self._remove_defense(enemy.name, target, events)
                if (
                    use_np
                    and (enemy.form or "").startswith("town-ruffian")
                    and self.random.randrange(100) < 60
                ):
                    self._remove_town_buffs(
                        self.allies[target], self.team[target].fighter.name, move.np_name, events
                    )
            if use_np and enemy.form in {"keystone-sage", "keystone-fool"}:
                change = -20_000 if enemy.form == "keystone-sage" else 20_000
                self._keystone_change(change, enemy.name, events)
                state.hp = 0
                events.append(Event("soul-release", enemy.name, name=move.np_name))
            if self.rules.hera:
                state.consume("pierce")
                if critical:
                    state.consume("critical-rate")
            if self.player_turns in self.rules.tear_rain_turns and not state.dry:
                state.resistance_stacks += 1
                events.append(
                    Event("magecraft-tears", enemy.name, remaining=state.resistance_stacks)
                )
            if use_np:
                self._enemy_party_effects(slot, enemy.np_after, 0, events)
                if enemy.np_self_hp_loss:
                    state.hp = max(1, state.hp - enemy.np_self_hp_loss)
            elif self.rules.dragon_salon:
                if enemy.form in {"salon-kijyo", "salon-guest-basilisk"}:
                    state.add(Effect("salon-nails", 50, unremovable=True))
                elif enemy.form == "salon-koyo":
                    state.add(Effect("salon-hair", 100, unremovable=True))
            elif critical and self.rules.storm_arrival is not None and enemy.form == "storm-lion":
                for index in self.living:
                    ally = self.allies[index]
                    if not ally.has("debuff-immune"):
                        ally.add(Effect("defense", -100, turns=4))
            if enemy.attack_aura is not None:
                for other in acting:
                    if other != slot:
                        self.opponents[other].add(enemy.attack_aura)
                        events.append(
                            Event(
                                "enemy-buff",
                                enemy.name,
                                self.enemies[other].name,
                                enemy.attack_aura.kind,
                                enemy.attack_aura.value,
                                enemy.attack_aura.turns,
                            )
                        )
            if use_np and move.np_heal:
                healed = min(move.np_heal, state.max_hp - state.hp)
                state.hp += healed
                events.append(Event("heal", enemy.name, enemy.name, move.np_name, healed, state.hp))
        if disruptor is not None and self.living:
            enemy = self.enemies[disruptor]
            self.opponents[disruptor].add(Effect("invincible", turns=2, uses=1))
            events.append(Event("enemy-buff", enemy.name, enemy.name, "invincible", 0, 1))
            for target in self.living:
                ally = self.allies[target]
                if ally.hp is not None:
                    ally.hp = max(1, ally.hp - enemy.disrupt_hp)
                    events.append(
                        Event(
                            "disruption",
                            enemy.name,
                            self.team[target].fighter.name,
                            value=enemy.disrupt_hp,
                            remaining=ally.hp,
                        )
                    )
        for slot in acting:
            move = self.enemies[slot].combat
            assert move is not None
            if self.opponents[slot].hp and slot not in fired:
                self.opponents[slot].charge = min(
                    move.charges,
                    self.opponents[slot].charge
                    + 1
                    + self._active_aura().charge
                    + self.opponents[slot].magnitude("enemy-charge"),
                )
                if self.rules.beach_medb and slot != 2 and self.opponents[2].hp:
                    self.opponents[slot].charge = min(move.charges, self.opponents[slot].charge + 1)
            if self.enemies[slot].form == "tome-manuscript":
                self.opponents[slot].charge = move.charges
            if self.opponents[slot].last_enemy:
                self.opponents[slot].charge = move.charges
            self._enemy_cycles(slot, after_actions=True, events=events)

    def _enemy_cycles(self, slot: int, *, after_actions: bool, events: list[Event]) -> None:
        if not self.living or self.opponents[slot].has("stun") or self.opponents[slot].dry:
            return
        for cycle in self.enemies[slot].cycles:
            if cycle.after_actions != after_actions or not (
                (cycle.first_turn and self.player_turns == 1)
                or self.player_turns % cycle.period == cycle.offset
            ):
                continue
            events.append(Event("enemy-cycle", self.enemies[slot].name, name=cycle.name))
            eligible = self._targeted_allies()
            target = (
                self.random.choice(eligible)
                if self.combat and self.combat.targeting == "spread"
                else min(eligible, key=lambda index: self.allies[index].hp or 0)
            )
            for effect in cycle.allies:
                recipients = self.living if effect.target == "party" else (target,)
                for ally in recipients:
                    remaining = (effect.turns or 0) + 1
                    self.allies[ally].add(replace(effect, turns=remaining))
                    events.append(
                        Event(
                            "enemy-debuff",
                            self.enemies[slot].name,
                            self.team[ally].fighter.name,
                            effect.kind,
                            effect.value,
                            effect.turns,
                        )
                    )
            self._enemy_party_effects(slot, cycle.enemies, 0, events)

    def _active_aura(self) -> EnemyAura:
        auras = tuple(
            enemy.aura
            for enemy, state in zip(self.enemies, self.opponents, strict=True)
            if state.hp
        )
        return EnemyAura(
            sum(row.hp for row in auras),
            sum(row.attack for row in auras),
            sum(row.critical for row in auras),
            sum(row.charge for row in auras),
        )

    def _refresh_aura_hp(self, events: list[Event]) -> None:
        bonus = self._active_aura().hp
        for enemy, state in zip(self.enemies, self.opponents, strict=True):
            change = bonus - state.aura_hp
            if state.hp and change:
                state.aura_hp = bonus
                state.max_hp += change
                state.hp = min(state.max_hp, state.hp + max(0, change))
                events.append(Event("aura-hp", enemy.name, value=change, remaining=state.hp))

    def _timed_arrivals(self, events: list[Event]) -> None:
        for rule in self.rules.arrivals:
            if rule.turn != self.player_turns or not self.opponents[rule.source - 1].hp:
                continue
            enemy = rule.opponent
            if rule.alternate and any(
                self.team[index].fighter.traits & rule.alternate_if for index in self.living
            ):
                enemy = rule.alternate
            slot = enemy.slot - 1
            if self.opponents[slot].hp:
                continue
            source = self.opponents[rule.source - 1]
            source.effects[:] = [
                effect for effect in source.effects if effect.kind not in rule.remove_from_source
            ]
            self.enemies[slot] = enemy
            self.opponents[slot] = self._new_enemy(enemy)
            events.append(Event("reinforcement", enemy.name, value=enemy.hp, remaining=enemy.slot))
            self._refresh_aura_hp(events)

    def _darius_round(self, responses: dict[int, tuple[Effect, ...]], events: list[Event]) -> None:
        assert self.combat and self.rules.victory_slot is not None
        slot = self.rules.victory_slot - 1
        boss, leader = self.enemies[slot], self.opponents[slot]
        move = boss.combat
        assert move is not None
        if not leader.hp or leader.has("stun"):
            return
        if leader.charge == move.charges and leader.has("np-seal"):
            events.append(Event("army-order", boss.name))
            troops = [
                index
                for index, (enemy, state) in enumerate(
                    zip(self.enemies, self.opponents, strict=True)
                )
                if enemy.remove_stacks_on_defeat
                and state.hp
                and not state.has("stun")
                and not state.has("np-seal")
            ]
            for action, index in enumerate(troops[: self.rules.enemy_actions - 1]):
                troop_move = self.enemies[index].combat
                assert troop_move is not None
                if not self.living:
                    break
                self._enemy_hit(
                    index,
                    self._darius_target(action, everyone=True),
                    troop_move,
                    False,
                    False,
                    False,
                    events,
                )
            return

        fired = False
        for action in range(self.rules.enemy_actions):
            if not self.living:
                break
            if leader.charge == move.charges and not leader.has("np-seal"):
                for target in self.living:
                    self._enemy_hit(slot, target, move, True, False, False, events)
                leader.charge = 0
                fired = True
            elif action == 0 and slot in responses:
                continue
            elif (
                action == 0
                and not leader.has("skill-seal")
                and leader.hp * 1000 < leader.max_hp * 999
                and self.random.randrange(100) < (30 if leader.responded else 15)
            ):
                leader.effects[:] = [
                    effect for effect in leader.effects if effect.value >= 0 or effect.unremovable
                ]
                leader.hp = min(leader.max_hp, leader.hp + 1600)
                events.append(Event("enemy-cycle", boss.name, name="Disengage A"))
            elif action == 2 and not leader.has("skill-seal") and self.random.randrange(2):
                leader.charge = min(move.charges, leader.charge + 1)
                events.append(
                    Event(
                        "enemy-charge", "Golden Rule B", boss.name, value=1, remaining=leader.charge
                    )
                )
            else:
                target = self._darius_target(action)
                critical = self.combat.targeting == "focus" and action == 0
                self._enemy_hit(slot, target, move, False, False, critical, events)
        if not fired:
            leader.charge = min(move.charges, leader.charge + 1)

    def _darius_target(self, action: int, *, everyone: bool = False) -> int:
        assert self.combat
        eligible = self.living if everyone else self._targeted_allies()
        if self.combat.targeting == "focus":
            return min(eligible, key=lambda index: self.allies[index].hp or 0)
        return eligible[(action + self.enemy_rounds - 1) % len(eligible)]

    def _targeted_allies(self) -> tuple[int, ...]:
        return (
            tuple(index for index in self.living if self.allies[index].has("taunt")) or self.living
        )

    def _remove_defense(
        self, source: str, target: int, events: list[Event], *, all_buffs: bool = False
    ) -> None:
        effects = self.allies[target].effects
        for position in reversed(range(len(effects))):
            effect = effects[position]
            if (
                effect.kind in {"invincible", "evade", "special-invincible", "defense"}
                and effect.value >= 0
            ):
                del effects[position]
                events.append(Event("dispel", source, self.team[target].fighter.name, effect.kind))
                if not all_buffs:
                    break

    def _sacrifice_enemy(self, events: list[Event]) -> int | None:
        rule = self.rules.sacrifice
        if rule is None:
            return None
        leader = rule.leader_slot - 1
        if not self.opponents[leader].hp or self.opponents[leader].has("stun"):
            return None
        tributes = tuple(
            slot
            for slot, enemy in enumerate(self.enemies)
            if slot != leader and self.opponents[slot].hp and enemy.traits & rule.tribute_traits
        )
        if not tributes or not self.living:
            return None
        slot = self.random.choice(tributes)
        enemy = self.enemies[slot]
        self.opponents[slot].hp = 0
        target = self.random.choice(self._targeted_allies())
        effect = self.random.choice(rule.effects)
        self.allies[target].add(replace(effect, turns=(effect.turns or 0) + 1))
        events.append(Event("enemy-sacrifice", self.enemies[leader].name, enemy.name, effect.kind))
        events.append(
            Event(
                "enemy-debuff",
                self.enemies[leader].name,
                self.team[target].fighter.name,
                effect.kind,
                remaining=effect.turns,
            )
        )
        if rule.charge_trait in enemy.traits:
            self._enemy_party_effects(
                leader, (Effect("enemy-charge", rule.charge, target="party"),), 0, events
            )
        return leader

    def _enemy_party_effects(
        self,
        slot: int,
        effects: tuple[Effect, ...],
        healing: int,
        events: list[Event],
    ) -> None:
        source = self.enemies[slot].name
        for index, (enemy, victim) in enumerate(zip(self.enemies, self.opponents, strict=True)):
            if not victim.hp:
                continue
            if healing:
                healed = min(healing, victim.max_hp - victim.hp)
                victim.hp += healed
                events.append(Event("heal", source, enemy.name, value=healed, remaining=victim.hp))
            for effect in effects:
                if effect.target == "party" or index == slot:
                    if effect.kind == "enemy-charge" and enemy.combat:
                        victim.charge = min(enemy.combat.charges, victim.charge + effect.value)
                        events.append(
                            Event(
                                "enemy-charge",
                                source,
                                enemy.name,
                                value=effect.value,
                                remaining=victim.charge,
                            )
                        )
                        continue
                    if effect.kind == "max-hp":
                        victim.max_hp += effect.value
                        victim.hp += effect.value
                    remaining = effect.turns
                    if remaining is not None and effect.kind in {
                        "defense",
                        "max-hp",
                        "stun",
                        "flat",
                    }:
                        remaining += 1
                    victim.add(replace(effect, turns=remaining))
                    events.append(
                        Event(
                            "enemy-buff",
                            source,
                            enemy.name,
                            effect.kind,
                            effect.value,
                            effect.turns,
                        )
                    )

    def _transform(self, slot: int, events: list[Event]) -> None:
        enemy = self.enemies[slot]
        transition = enemy.transform
        assert transition is not None
        self.enemies[slot] = transition.destination
        self.opponents[slot].hp = transition.destination.hp
        self.opponents[slot].max_hp = transition.destination.hp
        self.opponents[slot].charge = 0
        for effect in transition.effects:
            self.opponents[slot].add(effect)
        events.append(
            Event(
                "transform",
                enemy.name,
                transition.destination.name,
                value=transition.destination.hp,
            )
        )

    def _fang_round(self, events: list[Event]) -> None:
        enemy, state = self.enemies[0], self.opponents[0]
        if state.breaking and enemy.form == "fang-final":
            state.charge = 5
            events.append(Event("enemy-response", enemy.name, name="Craving Victory", value=5))
        if not self.living or state.has("skill-seal"):
            return
        if not state.resistance_stacks and not state.responded:
            state.responded = True
            state.charge = min(5, state.charge + 3)
            state.add(Effect("attack", 300, turns=1))
            state.effects[:] = [
                effect
                for effect in state.effects
                if effect.unremovable
                or (effect.value >= 0 and effect.kind not in _NON_POSITIVE_EFFECTS)
            ]
            events.append(
                Event(
                    "enemy-response",
                    enemy.name,
                    name="Sophisticated Killing Intent",
                    remaining=state.charge,
                )
            )
        if self.player_turns % 2:
            target = self.random.choice(self.living)
            ally = self.allies[target]
            assert ally.hp is not None
            ally.hp = max(1, ally.hp - 5000)
            if not ally.has("debuff-immune"):
                ally.add(Effect("defense", -100, turns=3))
            state.hp = min(state.max_hp, max(1, state.hp - 10000) + 10000)
            events.append(
                Event(
                    "enemy-hit",
                    "Spear of Extermination",
                    self.team[target].fighter.name,
                    value=5000,
                    remaining=ally.hp,
                )
            )
        else:
            state.add(Effect("np-damage", 300, turns=3))
            offense: frozenset[EffectKind] = frozenset(
                (
                    "attack",
                    "buster",
                    "arts",
                    "quick",
                    "critical-damage",
                    "np-damage",
                    "power",
                    "flat",
                    "sure-hit",
                    "pierce",
                    "ignore-defense",
                    "np-damage-boost",
                )
            )
            for index in self.living:
                self._strip_ally(index, "Tornado Calling Roar", events, kinds=offense)
            events.append(Event("enemy-response", enemy.name, name="Tornado Calling Roar"))

    def _crown_resistance(self, events: list[Event]) -> None:
        state = self.opponents[0]
        # The initial color and damage category select one of six rotations.
        phases: tuple[tuple[Color, EffectKind], ...] = (
            ("quick", "critical-resist"),
            ("arts", "np-resist"),
            ("buster", "critical-resist"),
            ("quick", "np-resist"),
            ("arts", "critical-resist"),
            ("buster", "np-resist"),
        )
        starting_phase = Random((self.combat.seed if self.combat else 0) ^ 0xA12).randrange(6)
        color, damage = phases[(starting_phase + self.player_turns) % 6]
        for effect in (_CARD_RESISTANCE[color], damage):
            state.add(Effect(effect, 750, turns=1, unremovable=True))
            events.append(
                Event("enemy-buff", "Hero of the Endowed", name=effect, value=750, remaining=1)
            )

    def _crown_reaction(self, color: CardType, events: list[Event]) -> None:
        state = self.opponents[0]
        if color == "arts":
            if state.changed_turn == self.player_turns:
                return
            state.changed_turn = self.player_turns
            state.charge = min(3, state.charge + 1)
            events.append(Event("enemy-charge", "Shining Crown", "Arjuna", remaining=state.charge))
            return
        kind: EffectKind
        kind, value = (
            ("critical-rate", 100)
            if color == "quick"
            else ("attack", 200)
            if color == "buster"
            else ("extra-enemy-action", 1)
        )
        state.add(Effect(kind, value, turns=1))
        events.append(Event("enemy-buff", "Shining Crown", "Arjuna", kind, value, 1))

    def _crown_round(self, events: list[Event]) -> None:
        state = self.opponents[0]
        if any(row.kind == "crown-mantra" and row.turns == 1 for row in state.effects):
            for index in self.living:
                self._strip_ally(index, "Dark Mantra", events, all_buffs=True)

    def _wisdom_guard(self) -> None:
        state = self.opponents[0]
        if state.has("invincible") or state.has("stun") or state.has("skill-seal"):
            return
        for _ in range(4):
            state.add(Effect("invincible", uses=1, unremovable=True))
        state.add(Effect("wisdom-power", 500, turns=3, unremovable=True))
        state.add(Effect("mental-resist", 1000, turns=3, unremovable=True))

    def _wisdom_reaction(self, events: list[Event]) -> None:
        state = self.opponents[0]
        if state.has("stun") or state.has("skill-seal"):
            return
        buffs = {effect.kind for index in self.living for effect in self.allies[index].effects}
        if "pierce" in buffs:
            stacks = sum(effect.kind == "invincible" for effect in state.effects)
            response = Effect("damage-cut", 10000 + 50000 * min(stacks, 20), turns=1)
        elif buffs & {"defense", "damage-cut"}:
            response = Effect("wisdom-drain", turns=1)
        elif "evade" in buffs:
            response = Effect("sure-hit", turns=1)
        elif "invincible" in buffs:
            response = Effect("pierce", turns=1)
        else:
            return
        state.add(response)
        events.append(
            Event("enemy-response", "God's Wisdom", "Sigurd", response.kind, response.value, 1)
        )

    def _wisdom_break(self, events: list[Event]) -> None:
        state = self.opponents[0]
        if not state.breaking or self.enemies[0].form != "wisdom-final":
            return
        stronger = state.has("invincible")
        duration = 5 if stronger else 3
        for _ in range(6 if stronger else 4):
            state.add(Effect("invincible", uses=1, unremovable=True))
        if stronger:
            state.add(Effect("attack", 500, unremovable=True))
            state.add(Effect("defense", 500, unremovable=True))
        penalties = (
            Effect("attack", -500, turns=duration + 1),
            Effect("np-damage", -800, turns=duration + 1),
        )
        for index in self.living:
            if not self.allies[index].has("debuff-immune"):
                for penalty in penalties:
                    self.allies[index].add(penalty)
        events.append(
            Event(
                "enemy-response",
                "Sigurd",
                name="Ultimate power and wisdom" if stronger else "Even more wisdom",
            )
        )

    def _storm_entry(self, lion: Opponent, events: list[Event]) -> None:
        for row, state in zip(self.enemies, self.opponents, strict=True):
            if state.hp:
                state.hp = 0
                events.append(Event("enemy-withdraw", row.name, name="Signs of a Storm"))
        self.reserve.clear()
        self.enemies[0] = lion
        self.opponents[0] = self._new_enemy(lion)
        events.append(
            Event(
                "reinforcement", lion.name, name="Along Comes the Storm", value=lion.hp, remaining=1
            )
        )

    def spirit_card(self, slot: int, color: CardType) -> int:
        if color == "extra":
            return 1
        if self.enemies[slot].form == "spirit-bored":
            return {"quick": 3, "arts": 1, "buster": -1}[color]
        return {"quick": -3, "arts": 3, "buster": 1}[color]

    def _spirit_offense(self, slot: int, events: list[Event], *, np: bool = False) -> None:
        state, enemy = self.opponents[slot], self.enemies[slot]
        if state.has("spirit-cooldown"):
            return
        state.add(Effect("defense", 500, turns=3, unremovable=True))
        state.add(Effect("spirit-cooldown", turns=3, unremovable=True))
        if np and enemy.combat:
            state.charge = enemy.combat.charges
            state.add(Effect("attack", 1000, turns=3, unremovable=True))
        else:
            state.effects[:] = [
                effect
                for effect in state.effects
                if effect.kind not in {"spirit-interest", "spirit-annoyance"}
            ]
        events.append(
            Event(
                "enemy-response",
                enemy.name,
                name="Unforgivable" if np else "Why are you doing something like this",
            )
        )

    def _spirits_round(self, events: list[Event]) -> None:
        for slot, state in enumerate(self.opponents):
            if not state.hp:
                continue
            enemy = self.enemies[slot]
            if state.magnitude("spirit-interest") >= 9:
                boredom = state.magnitude("spirit-boredom") - 1
                state.effects[:] = [
                    effect
                    for effect in state.effects
                    if effect.kind not in {"spirit-boredom", "spirit-interest", "spirit-annoyance"}
                ]
                events.append(Event("critical-stars", enemy.name, value=10))
                if not boredom:
                    state.hp = 0
                    events.append(Event("enemy-withdraw", enemy.name, name="I enjoyed myself"))
                else:
                    state.add(Effect("spirit-boredom", boredom, unremovable=True))
                    events.append(
                        Event(
                            "enemy-response",
                            enemy.name,
                            name="This is entertaining",
                            remaining=boredom,
                        )
                    )
            elif state.magnitude("spirit-annoyance") >= (4 if enemy.form == "spirit-bored" else 3):
                self._spirit_offense(slot, events)

    def _predation(self, prey_slot: int, events: list[Event]) -> None:
        prey, victim = self.enemies[prey_slot], self.opponents[prey_slot]
        chimera = self.opponents[0]
        if prey.defeat and prey.defeat.kind == "heal":
            chimera.hp = min(chimera.max_hp, chimera.hp + prey.defeat.value)
        elif prey.defeat:
            self._enemy_party_effects(0, (prey.defeat,), 0, events)
        victim.hp = 0
        chimera.resistance_stacks = max(0, chimera.resistance_stacks - 1)
        events.append(
            Event("predation", self.enemies[0].name, prey.name, remaining=chimera.resistance_stacks)
        )

    def _chimera_round(self, forms: tuple[Opponent, Opponent], events: list[Event]) -> None:
        state = self.opponents[0]
        if not state.hp:
            return
        prey = tuple(index for index, row in enumerate(self.opponents) if index > 0 and row.hp)
        unable: tuple[EffectKind, ...] = ("stun", "charm", "skill-seal")
        if prey and not any(state.has(kind) for kind in unable):
            self._predation(self.random.choice(prey), events)
        stacks, creature = state.resistance_stacks, self.enemies[0]
        if (stacks <= 7 and creature.form == "hunger-chimera") or (
            stacks == 0 and creature.form == "hunger-white"
        ):
            evolved = forms[0] if creature.form == "hunger-chimera" else forms[1]
            self.enemies[0] = evolved
            state.effects[:] = [
                effect
                for effect in state.effects
                if effect.unremovable
                or (effect.value >= 0 and effect.kind not in _NON_POSITIVE_EFFECTS)
            ]
            for effect in evolved.passive:
                state.add(effect)
                if effect.kind == "max-hp":
                    state.max_hp += effect.value
                    state.hp += effect.value
            events.append(Event("transform", creature.name, evolved.name, remaining=state.hp))

    def _book_entry(self, slot: int, events: list[Event]) -> None:
        enemy = self.enemies[slot]
        effects: tuple[Effect, ...]
        if enemy.form == "story-book-fire":
            effects = (Effect("burn", 500, turns=4), Effect("burn-amplify", 1000, turns=4))
        elif enemy.form == "story-book-ice":
            self.opponents[slot].add(Effect("enemy-charge", 1, turns=3))
            effects = (Effect("np-seal", turns=2),)
        else:
            effects = (Effect("skill-seal", turns=4),)
        for index in self.living:
            ally = self.allies[index]
            if not ally.has("debuff-immune"):
                for effect in effects:
                    ally.add(effect)
                events.append(
                    Event(
                        "enemy-response", enemy.name, self.team[index].fighter.name, effects[0].kind
                    )
                )

    def _book_summon(self, events: list[Event]) -> None:
        slot = next((i for i in range(2) if not self.opponents[i].hp), None)
        if slot is None:
            return
        book = self.random.choice(self.rules.reinforcements)
        self.enemies[slot] = replace(book, slot=slot + 1)
        self.opponents[slot] = self._new_enemy(book)
        self.opponents[slot].changed_turn = self.player_turns
        events.append(Event("reinforcement", book.name, value=book.hp, remaining=slot + 1))
        self._book_entry(slot, events)

    def _books_round(self, events: list[Event]) -> None:
        if self.player_turns == 1 and self.opponents[0].hp:
            self._book_entry(0, events)
        self._book_summon(events)
        books = self.rules.reinforcements
        for slot in range(2):
            state = self.opponents[slot]
            if not state.hp or self.player_turns - (state.changed_turn or 0) < 4:
                continue
            current = self.enemies[slot]
            alternatives = tuple(book for book in books if book.form != current.form)
            replacement = self.random.choice(alternatives)
            self.enemies[slot] = replace(replacement, slot=slot + 1)
            state.hp = state.max_hp = replacement.hp
            state.changed_turn = self.player_turns
            state.effects = self._new_enemy(replacement).effects
            events.append(
                Event(
                    "transform",
                    current.name,
                    replacement.name,
                    name="Book Change",
                    remaining=state.hp,
                )
            )
            self._book_entry(slot, events)
        storyteller = self.opponents[2]
        alive = tuple(slot for slot in range(2) if self.opponents[slot].hp)
        if storyteller.hp <= 171600 and not storyteller.responded:
            storyteller.responded = True
            self._enemy_party_effects(
                2,
                (
                    Effect("invincible", uses=3, turns=3, target="party"),
                    Effect("attack", 500, uses=1, turns=3, target="party"),
                    Effect("enemy-charge", 3, target="party"),
                ),
                0,
                events,
            )
        if not alive:
            return
        if len(alive) == 2 and self.enemies[0].form == self.enemies[1].form:
            for slot in alive:
                self.opponents[slot].add(Effect("flat", 1500, turns=3, uses=3))
        target = self.random.choice(alive)
        roll = self.random.randrange(10)
        buffs: tuple[Effect, ...]
        if roll < 4:
            buffs = (
                Effect("attack", 300, turns=1),
                Effect("np-damage", 200, uses=1),
                Effect("critical-damage", 200, uses=1),
            )
        elif roll < 8:
            buffs = (Effect("max-hp", 50000, turns=1),)
            state = self.opponents[target]
            state.effects[:] = [
                effect
                for effect in state.effects
                if effect.unremovable
                or (effect.value >= 0 and effect.kind not in _NON_POSITIVE_EFFECTS)
            ]
        else:
            buffs = (
                Effect("enemy-charge", 5),
                Effect("attack", 150, turns=1),
                Effect("critical-rate", 300, turns=1),
            )
        self._enemy_party_effects(target, buffs, 0, events)

    def _salon_hit(self, slot: int, events: list[Event]) -> None:
        victim = self.opponents[slot]
        form = self.enemies[slot].form
        if form in {"salon-kijyo", "salon-guest-wyvern"}:
            victim.add(Effect("salon-fangs", 50 if slot == 0 else 100, unremovable=True))
        elif form == "salon-koyo" and victim.hp:
            healed = min(victim.max_hp - victim.hp, 10000)
            victim.hp += healed
            if healed:
                events.append(
                    Event("heal", "Beauty Skin Care", "VIP Koyo", value=healed, remaining=victim.hp)
                )
            for position in reversed(range(len(victim.effects))):
                effect = victim.effects[position]
                if not effect.unremovable and (
                    effect.value < 0 or effect.kind in _NON_POSITIVE_EFFECTS
                ):
                    del victim.effects[position]
                    break

    def _salon_round(self, events: list[Event]) -> None:
        boss, state = self.enemies[0], self.opponents[0]
        care = sum(
            effect.kind in {"salon-nails", "salon-fangs", "salon-hair"} for effect in state.effects
        )
        if not state.hp:
            return
        if state.breaking:
            name = (
                "It feels like I've been reborn"
                if care >= 25
                else "It's okay. Continue"
                if care >= 15
                else "You hardly cared for it"
            )
            if care < 15:
                state.add(Effect("attack", 500, unremovable=True))
                state.max_hp += 500000
                state.hp += 500000
            if care < 25:
                state.add(Effect("salon-guts", unremovable=True))
            else:
                for ally in self.allies:
                    for effect in (
                        Effect("quick", 500, unremovable=True),
                        Effect("arts", 500, unremovable=True),
                        Effect("buster", 500, unremovable=True),
                    ):
                        ally.add(effect)
            state.effects[:] = [
                effect
                for effect in state.effects
                if effect.kind not in {"salon-nails", "salon-fangs"}
            ]
            state.care_reward = 0
            events.append(Event("enemy-response", boss.name, name=name, value=care))
            return
        first = boss.form == "salon-kijyo"
        thresholds = (5, 15, 25) if first else (10, 15, 30)
        while state.care_reward < len(thresholds) and care >= thresholds[state.care_reward]:
            reached = thresholds[state.care_reward]
            state.care_reward += 1
            if first or reached < 30:
                for index in self.living:
                    maximum = self.allies[index].max_hp
                    if maximum:
                        self._apply(
                            index, None, (Effect("heal", maximum // 10),), "Salon care", events
                        )
            if not first and reached == 15:
                state.effects[:] = [
                    effect for effect in state.effects if effect.kind != "salon-guts"
                ]
                events.append(
                    Event("enemy-response", boss.name, name="That feels good", value=care)
                )
            if not first and reached == 30:
                state.charge = 5
                state.effects[:] = [
                    effect for effect in state.effects if effect.kind != "salon-hair"
                ]
                events.append(
                    Event("enemy-response", boss.name, name="When is it going to end", value=care)
                )

    def _steam_vent(self, boss_slot: int, events: list[Event], *, duration: int) -> None:
        boss = self.opponents[boss_slot]
        boss.add(Effect("steam-vent", 600, turns=duration, unremovable=True))
        for index in self.living:
            ally = self.allies[index]
            if not ally.has("debuff-immune"):
                ally.add(Effect("steam-burn", 1000, turns=duration))
                ally.add(Effect("steam-attack-down", 500, turns=duration))
                ally.add(Effect("steam-np-down", 800, turns=duration))
        events.append(Event("enemy-response", "Boiler Hand", name="Steam Venting", remaining=3))

    def _steam_round(self, events: list[Event]) -> None:
        boss = self.opponents[1]
        if not boss.hp:
            return
        boiler, cooler = self.rules.reinforcements
        if self.opponents[0].hp:
            boss.effects[:] = [effect for effect in boss.effects if effect.kind != "steam-vent"]
            for index in self.living:
                ally = self.allies[index]
                ally.effects[:] = [
                    effect
                    for effect in ally.effects
                    if effect.kind not in {"steam-burn", "steam-attack-down", "steam-np-down"}
                ]
            loss = min(150000, boss.hp - 1)
            boss.hp -= loss
            self.steam_activations += 1
            boss.add(Effect("steam-analysis", turns=3, unremovable=True))
            boss.add(Effect("enemy-charge", 1, turns=3, unremovable=True))
            events.append(
                Event(
                    "enemy-response",
                    cooler.name,
                    self.enemies[1].name,
                    "Steam Cooling",
                    loss,
                    boss.hp,
                )
            )
        if self.opponents[2].hp and not boss.has("steam-vent"):
            self._steam_vent(1, events, duration=4)
        if not self.opponents[2].hp:
            self._steam_summon(2, boiler, events)
        if self.steam_activations >= 2 and self.enemies[1].form == "steam-first":
            next_form = self.rules.steam_machine
            assert next_form is not None
            self.enemies[1] = next_form
            boss.hp = min(boss.max_hp, boss.hp + boss.max_hp // 4)
            events.append(
                Event("transform", next_form.name, name="Analysis confirmed", value=boss.hp)
            )
        if not self.opponents[0].hp:
            self._steam_summon(0, cooler, events)

    def _steam_summon(self, slot: int, hand: Opponent, events: list[Event]) -> None:
        self.enemies[slot] = replace(hand, slot=slot + 1)
        self.opponents[slot] = self._new_enemy(hand)
        events.append(Event("reinforcement", hand.name, value=hand.hp, remaining=slot + 1))

    def _steam_engine(self, events: list[Event]) -> None:
        boss = self.opponents[1]
        if not boss.hp or not boss.has("steam-analysis") or self.steam_complete:
            return
        self.steam_turns += 1
        roll = self.random.randrange(100)
        if roll < 35:
            boss.add(Effect("attack", 150, unremovable=True))
        elif roll < 65:
            boss.add(Effect("critical-rate", 150, unremovable=True))
        elif roll < 80:
            boss.hp = min(boss.max_hp, boss.hp + boss.max_hp // 10)
        else:
            boss.add(Effect("invincible", uses=2, turns=2))
        events.append(
            Event(
                "enemy-response",
                self.enemies[1].name,
                name="Analysis Engine",
                value=self.steam_turns,
            )
        )
        if self.steam_turns >= 9 and self.enemies[1].form == "steam-final":
            self.steam_complete = True
            boss.hp = boss.max_hp
            boss.add(Effect("pierce", unremovable=True))
            boss.add(Effect("enemy-charge", 1, unremovable=True))
            events.append(
                Event(
                    "enemy-response", self.enemies[1].name, name="Analysis complete", value=boss.hp
                )
            )

    @staticmethod
    def _highlights_affinity(fighter: Fighter, enemy: Opponent, incoming: bool, base: int) -> int:
        kind = enemy.class_name
        if 107 in fighter.traits:
            return base
        if kind == "berserker":
            return (333 if 117 in fighter.traits else 2250) if incoming else 6000
        if kind == "ruler" and not incoming:
            return 6000 if 110 in fighter.traits else 167
        if base == 2000:
            return 3000 if incoming else 6000
        if base == 500:
            return 333 if incoming else 167
        if base == 1500:
            return 2250 if incoming else 1500
        return base

    def _highlights_shift(self, slot: int, events: list[Event]) -> None:
        previous = self.enemies[slot]
        if previous.class_name == "moonCancer":
            return
        order = self.rules.highlights_forms[slot]
        position = next(i for i, row in enumerate(order) if row.form == previous.form)
        shifted = order[(position + 1) % len(order)]
        state = self.opponents[slot]
        state.resistance_stacks = max(0, state.resistance_stacks - 1)
        state.changed_turn = self.player_turns
        self.enemies[slot] = shifted
        if shifted.combat is not None:
            state.charge = min(state.charge, shifted.combat.charges)
        if shifted.class_name == "ruler":
            value = shifted.hp // 2
            state.add(Effect("max-hp", value, turns=5, unremovable=True))
            state.hp += value
            state.max_hp += value
        elif shifted.class_name == "avenger":
            state.add(Effect("evade", uses=3, turns=3, unremovable=True))
        events.append(
            Event(
                "transform",
                previous.name,
                shifted.name,
                name="BB Firewall",
                remaining=state.resistance_stacks,
            )
        )

    def _highlights_round(self, events: list[Event]) -> None:
        for slot, enemy in enumerate(self.enemies):
            state = self.opponents[slot]
            if not state.hp:
                continue
            kind = enemy.class_name
            aura: tuple[Effect, ...] = ()
            if kind == "saber":
                aura = (Effect("attack", 300, turns=1, target="party"),)
            elif kind == "lancer":
                aura = (Effect("critical-rate", 200, turns=1, target="party"),)
            elif kind == "archer":
                aura = (Effect("critical-damage", 300, turns=1, target="party"),)
            elif kind == "rider":
                aura = (Effect("defense", 250, turns=2, target="party"),)
            elif kind == "caster":
                aura = (Effect("ignore-defense", turns=1, target="party"),)
            elif kind == "alterEgo":
                aura = (Effect("enemy-charge", 1, target="party"),)
            elif kind == "avenger":
                aura = (Effect("evade", uses=1, turns=2, target="party"),)
            elif kind == "moonCancer" and not state.responded:
                state.responded = True
                aura = (
                    Effect("attack", 500, turns=5, target="party"),
                    Effect("defense", 300, turns=5, target="party"),
                    Effect("critical-rate", 300, turns=5, target="party"),
                )
            if aura:
                self._enemy_party_effects(slot, aura, 0, events)
            chance = 500 if kind == "pretender" else 300 if kind in {"assassin", "berserker"} else 0
            if chance:
                effect = Effect("skill-seal" if kind == "pretender" else "stun", turns=2)
                for index in self.living:
                    if (
                        not self.allies[index].has("debuff-immune")
                        and self.random.randrange(1000) < chance
                    ):
                        self.allies[index].add(effect)
                        events.append(
                            Event(
                                "enemy-debuff",
                                enemy.name,
                                self.team[index].fighter.name,
                                effect.kind,
                                remaining=1,
                            )
                        )
            if kind == "moonCancer" and state.changed_turn is not None and self.living:
                elapsed = self.player_turns - state.changed_turn
                if elapsed > 0 and elapsed % 3 == 0:
                    target = self.random.choice(self.living)
                    if not self.allies[target].has("debuff-immune"):
                        self.allies[target].add(Effect("stun", turns=2))
                        events.append(
                            Event(
                                "enemy-debuff",
                                "Pigify",
                                self.team[target].fighter.name,
                                "stun",
                                remaining=1,
                            )
                        )

    def _enemy_round(self, events: list[Event]) -> None:
        if self.rules.deadly_fang and self.combat:
            self._fang_round(events)
        if self.rules.shining_crown:
            self._crown_round(events)
        if self.rules.divine_wisdom:
            self._wisdom_break(events)
        if self.rules.bored_spirits:
            self._spirits_round(events)
        if self.rules.chimera_hunger and self.combat:
            self._chimera_round(self.rules.chimera_hunger, events)
        if self.rules.book_stories and self.combat:
            self._books_round(events)
        if self.rules.dragon_salon:
            self._salon_round(events)
        if self.rules.steam_machine and self.combat:
            self._steam_round(events)
        if self.rules.highlights_forms and self.combat:
            self._highlights_round(events)
        if self.rules.soul_gluttony and self.gluttony_called and not self.opponents[0].responded:
            self.opponents[0].responded = True
            for index in self.living:
                ally = self.allies[index]
                if not ally.has("debuff-immune"):
                    ally.add(Effect("buff-block", uses=3))
                    events.append(
                        Event(
                            "enemy-debuff",
                            "Fork of Oppression",
                            self.team[index].fighter.name,
                            "buff-block",
                            remaining=3,
                        )
                    )
        if self.rules.soul_dream:
            self._dream_absorb(initial=False, events=events)
        if self.rules.beach_medb and self.combat:
            self._medb_gaze(initial=False, events=events)
        if self.rules.martial_might and self.opponents[0].breaking:
            boss = self.opponents[0]
            boss.effects[:] = [effect for effect in boss.effects if effect.kind != "damage-cut"]
            for index in self.living:
                self._strip_ally(index, "Perish along with me", events, all_buffs=True)
                self.allies[index].add(Effect("burn", 500))
            events.append(Event("enemy-cycle", "Demon King Nobunaga", name="Perish along with me"))
        if self.rules.extra_two and self.opponents[1].breaking:
            self._drain_np(self.living, 10000, "The real battle begins now♡", events)
            for index in self.living:
                self._strip_ally(index, "The real battle begins now♡", events, all_buffs=True)
        if self.rules.fergus_fields:
            self.fergus_cast = False
            if self.opponents[0].breaking:
                self._fergus_break(events)
        if self.rules.fionn_guardian:
            self._fionn_hunt(events)
        if self.rules.contract_demands:
            self._contract_round(events)
        if self.rules.chivalry and sum(bool(state.hp) for state in self.opponents) <= 3:
            for state in self.opponents:
                if state.hp and not state.has("np-damage"):
                    state.add(Effect("np-damage", 300, unremovable=True))
                    events.append(Event("enemy-buff", "Knightly Duty", name="np-damage", value=300))
        if self.rules.dead_hazard and self.wave >= 3:
            for state in self.opponents:
                if state.hp:
                    state.add(Effect("attack", 50, turns=3))
                    state.add(Effect("defense", 50, turns=3))
            events.append(Event("hazard-enemy-field", "The zombies are getting restless"))
        self.enemy_rounds += 1
        self._eye_phase(events)
        responses = {}
        for slot, (enemy, victim) in enumerate(zip(self.enemies, self.opponents, strict=True)):
            if victim.hp and enemy.siege_threshold and victim.siege >= enemy.siege_threshold:
                victim.siege = 0
                victim.charge = max(0, victim.charge - 1)
                events.append(Event("breakthrough", enemy.name, remaining=victim.charge))
            if (
                enemy.transform
                and enemy.combat
                and victim.hp
                and not victim.primed
                and victim.hp * 1000 < enemy.hp * enemy.transform.threshold
            ):
                victim.primed = True
                victim.charge = enemy.combat.charges
                victim.effects[:] = [
                    item
                    for item in victim.effects
                    if item.value >= 0 and item.kind not in {"stun", "poison"}
                ]
                events.append(Event("rewrite", enemy.name, value=victim.charge))
            if (
                self.policy == "early"
                and victim.hp
                and 2 * victim.hp < enemy.hp
                and enemy.response
                and not victim.responded
            ):
                victim.responded = True
                responses[slot] = enemy.response
                for effect in enemy.response:
                    events.append(
                        Event(
                            "enemy-response",
                            enemy.name,
                            name=effect.kind,
                            value=effect.uses if effect.uses else effect.value,
                            remaining=effect.turns,
                        )
                    )
        if self.combat:
            self._incoming(responses, events)
        else:
            events.append(Event("enemy-round", "Enemy attacks and allied survival are unresolved"))
            for slot, (enemy, victim) in enumerate(zip(self.enemies, self.opponents, strict=True)):
                if enemy.transform and enemy.combat and victim.hp:
                    if victim.charge >= enemy.combat.charges:
                        self._transform(slot, events)
                    else:
                        victim.charge += 1
        for slot, victim in enumerate(self.opponents):
            if (
                self.rules.laboratory
                and victim.hp
                and victim.changed_turn is not None
                and self.player_turns - victim.changed_turn >= 3
            ):
                victim.hp = 0
                events.append(
                    Event("enemy-withdraw", self.enemies[slot].name, name="The Price of Power")
                )
                continue
            if self.rules.fionn_guardian and victim.has("guardian-charmed"):
                for index, recovery_effect in enumerate(victim.effects):
                    if recovery_effect.kind == "regen":
                        victim.effects.pop(index)
                        events.append(Event("dispel", "Fionn", name="HP Recovery Per Turn"))
                        break
            if victim.hp and self.enemies[slot].form == "hazard-victim":
                victim.hp = max(1, victim.hp - 300)
            if victim.hp and (
                recovery := victim.magnitude("regen") + self._unburned(slot, "regen")
            ):
                victim.hp = min(victim.max_hp, victim.hp + recovery)
            if self.rules.serpent_kings and victim.hp:
                if self.player_turns - self.wave_start_turn <= 3 and self._unburned(
                    slot, "serpent-venom"
                ):
                    for index in self.living:
                        self.allies[index].add(Effect("poison", 500, turns=4))
                    events.append(
                        Event("enemy-cycle", self.enemies[slot].name, name="Serpent's Venom")
                    )
                if burn := victim.magnitude("burn"):
                    victim.hp = max(0, victim.hp - burn)
                    events.append(
                        Event("burn", self.enemies[slot].name, value=burn, remaining=victim.hp)
                    )
            if expired_hp := sum(
                effect.value
                for effect in victim.effects
                if effect.kind == "max-hp" and effect.turns == 1
            ):
                victim.max_hp -= expired_hp
                victim.hp = min(victim.hp, victim.max_hp)
            victim.tick()
            for effect in responses.get(slot, ()):
                remaining = effect.turns
                if effect.progresses_on_enemy_action and remaining is not None:
                    remaining -= 1
                if remaining != 0:
                    victim.add(replace(effect, turns=remaining))
        if self.rules.contract_demands and self.wave == 3:
            worshipper, daemon = self.opponents
            if self.player_turns - self.wave_start_turn == 3 and worshipper.hp and daemon.hp:
                worshipper.hp = 0
                daemon.add(Effect("attack", 300, unremovable=True))
                daemon.add(Effect("special-defense", 500, unremovable=True))
                daemon.add(Effect("critical-rate", 500, turns=3, unremovable=True))
                daemon.add(Effect("pierce", unremovable=True))
                events.append(
                    Event("enemy-cycle", "Contract Devil", name="Fulfillment of the Contract")
                )
        self._timed_arrivals(events)
        self._end_allied_turn(events)
        if (
            self.rules.hera
            and self.combat
            and self.player_turns == 12
            and (self.living or self.waiting)
        ):
            self.hera_finished = True
            events.append(Event("withdraw", "Heracles", name="The Twelve Labors are complete"))
        if self.rules.forest_queen and self.combat and self.reserve and self.living:
            target = self.random.choice(self.living)
            ally = self.allies[target]
            assert ally.hp is not None
            damage = self.random.randrange(4000, 5001)
            ally.hp = max(0, ally.hp - damage)
            events.append(
                Event(
                    "enemy-hit",
                    "Forest Queen's Protection",
                    self.team[target].fighter.name,
                    value=damage,
                    remaining=ally.hp,
                )
            )
            if not ally.hp:
                self._ally_defeat(target, "Forest Queen's Protection", events)
        if self.rules.tactical_teachings:
            self._tactical_bomb(events)
        if self.rules.soul_dream:
            self._dream_gather(events)
        if self.rules.steam_machine and self.combat:
            self._steam_engine(events)
        if self.rules.fergus_fields:
            self._fergus_turn_end(self.fergus_cast, events)
            if self.fergus_cast:
                self._fergus_np_strength(add_if_ready=True, events=events)
        if self.rules.witch_summons and self.rules.victory_slot is not None:
            witch = self.opponents[self.rules.victory_slot - 1]
            if witch.magnitude("arts-resist") > -1000:
                witch.add(Effect("arts-resist", -100, unremovable=True))
        if self.rules.little_king and self.living:
            self._apply(
                self.living[0],
                None,
                (Effect("hp-loss", 2000, target="party"),),
                "Forest Miasma",
                events,
            )
        if self.rules.soul_keystone:
            self._keystone_round_end(events)
        if not self.rules.wolf_game:
            self._refill("round", events)
        if self.rules.chimera_hunger and self.opponents[0].resistance_stacks and self.reserve:
            empty_slot = next(
                (i for i, row in enumerate(self.opponents) if i > 0 and not row.hp), None
            )
            if empty_slot is not None:
                incoming = self.random.choice(tuple(self.reserve))
                self.enemies[empty_slot] = replace(incoming, slot=empty_slot + 1)
                self.opponents[empty_slot] = self._new_enemy(incoming)
                events.append(
                    Event(
                        "reinforcement", incoming.name, value=incoming.hp, remaining=empty_slot + 1
                    )
                )
        if (
            self.rules.refill == "summon"
            and any(state.hp and state.summon_pending for state in self.opponents)
            and not all(self.hp)
        ):
            for state in self.opponents:
                state.summon_pending = False
            self._refill("summon", events)

    def _end_allied_turn(self, events: list[Event]) -> None:
        for index in self.living:
            if amount := self.allies[index].magnitude("absorb-ally-np"):
                targets = tuple(ally for ally in self.living if ally != index)
                absorbed = sum(min(self.allies[ally].gauge, amount) for ally in targets)
                self._drain_np(targets, amount, "Shroud of Valentinus", events)
                self._apply(
                    index, None, (Effect("charge", absorbed),), "Shroud of Valentinus", events
                )
        for index, ally in enumerate(self.allies):
            if ally.hp and ally.max_hp and (recovery := ally.magnitude("regen")):
                self._apply(index, None, (Effect("heal", recovery),), "HP regeneration", events)
            if ally.hp != 0 and (charge := ally.magnitude("regen-np")):
                self._apply(index, None, (Effect("charge", charge),), "NP regeneration", events)
            if ally.hp and self.serpent_blessing:
                self._apply(index, None, (Effect("charge", 1000),), "Ophiuchus' Benefit", events)
            if ally.hp and (stars := ally.magnitude("regen-stars")):
                events.append(Event("critical-stars", self.team[index].fighter.name, value=stars))
            if (
                ally.hp
                and (terror := ally.magnitude("terror"))
                and self.random.randrange(1000) < terror
            ):
                ally.effects[:] = [row for row in ally.effects if row.kind != "terror"]
                ally.add(Effect("stun", turns=2))
                events.append(
                    Event(
                        "enemy-debuff", "Terror", self.team[index].fighter.name, "stun", remaining=1
                    )
                )
            if ally.hp and (drain := ally.magnitude("end-turn-drain")):
                self._drain_np((index,), drain, "Morning Lark", events)
            if ally.hp and any(
                row.kind == "contract-debt" and row.turns == 1 for row in ally.effects
            ):
                self._drain_np((index,), 5000, "Unreasonable Contract", events)
                ally.add(Effect("np-damage", -500, turns=4, unremovable=True))
            if ally.hp and ally.has("hera-boar-delay"):
                ally.add(Effect("defense", -400, turns=4))
            if ally.hp and ally.has("hera-hydra-delay"):
                self._strip_ally(index, "Lernaean Hydra", events)
                ally.add(Effect("attack", -100, turns=4))
            if ally.hp and ally.has("retire-after-turn"):
                ally.hp = 0
                self._ally_defeat(index, "Protector of Brides", events)
            if ally.hp and ally.has("dream-end"):
                ally.effects[:] = [item for item in ally.effects if item.kind != "dream-end"]
                self._strip_ally(index, "Ending of Dreams", events, all_buffs=True)
                ally.add(Effect("stun", unremovable=True))
                ally.add(Effect("taunt", turns=4, unremovable=True))
                events.append(
                    Event("buff", "Ending of Dreams", self.team[index].fighter.name, "stun")
                )
            infection = (
                ally.magnitude("infection") * (1000 + ally.magnitude("infection-amplify")) // 1000
            )
            if ally.hp and infection:
                ally.hp = max(1, ally.hp - infection)
                events.append(
                    Event(
                        "infection-damage",
                        self.team[index].fighter.name,
                        value=infection,
                        remaining=ally.hp,
                    )
                )
            for kind in ("poison", "burn", "curse"):
                amount = ally.magnitude(kind)
                if kind == "poison":
                    amount += ally.magnitude("shell-poison") + ally.magnitude("pistol-poison")
                    amount = amount * (1000 + ally.magnitude("poison-amplify")) // 1000
                elif kind == "curse":
                    amount = amount * (1000 + ally.magnitude("curse-amplify")) // 1000
                elif kind == "burn":
                    amount += ally.magnitude("steam-burn")
                    amount = amount * (1000 + ally.magnitude("burn-amplify")) // 1000
                if amount and ally.hp:
                    lethal = self.rules.lethal_dot or (
                        kind == "poison" and self.rules.lethal_poison
                    )
                    floor = 0 if lethal else 1
                    ally.hp = max(floor, ally.hp - amount)
                    events.append(
                        Event(kind, self.team[index].fighter.name, value=amount, remaining=ally.hp)
                    )
                    if ally.hp == 0:
                        self._ally_defeat(index, kind.title(), events)
            if (
                ally.hp is not None
                and ally.max_hp is not None
                and (
                    expiring := sum(
                        item.value
                        for item in ally.effects
                        if item.kind == "max-hp" and item.turns == 1
                    )
                )
            ):
                ally.max_hp -= expiring
                ally.hp = min(ally.hp, ally.max_hp)
            ally.tick()
            ally.cooldowns = {
                slot: cooldown - 1 for slot, cooldown in ally.cooldowns.items() if cooldown > 1
            }
            if self.rules.hera and 200100 in self.team[index].fighter.traits:
                ally.cooldowns = {
                    slot: value - 1 for slot, value in ally.cooldowns.items() if value > 1
                }

    @staticmethod
    def _dispel(
        actor: str,
        enemy: Opponent,
        victim: EnemyState,
        kinds: frozenset[EffectKind],
        events: list[Event],
    ) -> None:
        if kinds:
            for effect in victim.effects:
                if effect.kind in kinds and not effect.unremovable and effect.value >= 0:
                    events.append(Event("dispel", actor, enemy.name, effect.kind))
            victim.effects[:] = [
                effect
                for effect in victim.effects
                if effect.unremovable or effect.kind not in kinds or effect.value < 0
            ]

    def turn(self, actions: Turn) -> TurnResult:
        if self.cleared or not self.living or self.timed_out:
            raise DomainError("The encounter has already ended.")
        if (
            not 1 <= actions.target <= len(self.enemies)
            or not self.opponents[actions.target - 1].hp
        ):
            raise DomainError("Choose a living enemy at the start of the turn.")
        if len(actions.nps) > 3 or len(set(actions.nps)) != len(actions.nps):
            raise DomainError("A turn supports at most three NPs, one per Servant.")
        if actions.commands and (not self.combat or actions.nps):
            raise DomainError("Use one command chain per combat turn.")
        self.hand()
        indices = (
            *actions.nps,
            *actions.spells,
            *actions.healing_spells,
            *(skill.actor for skill in actions.skills),
        )
        if any(index not in self.living for index in indices):
            raise DomainError("Action references a fallen or empty frontline position.")
        if len(actions.spells) + len(actions.healing_spells) > self.spells:
            raise DomainError("There are not enough Command Spells in this scenario.")
        if actions.healing_spells and not self.combat:
            raise DomainError("Command Spell healing requires a combat scenario with HP.")
        events: list[Event] = []
        if self.rules.hera:
            events.extend(self.hera_opening)
        if self.rules.shining_crown:
            self._crown_resistance(events)
        if self.rules.divine_wisdom:
            self._wisdom_guard()
        if self.rules.chivalry and self.combat:
            self._knight_start(events)
        if self.rules.tactical_teachings and self.wave == 3:
            self._tactical_guard(events)
        if self.rules.cursed_mansion and sum(bool(state.hp) for state in self.opponents) > 1:
            slot = self.random.choice(
                tuple(i for i, state in enumerate(self.opponents) if state.hp)
            )
            self.opponents[slot].add(Effect("invincible", turns=1, unremovable=True))
            events.append(
                Event(
                    "enemy-buff",
                    "Float up and vanish",
                    self.enemies[slot].name,
                    "invincible",
                    remaining=1,
                )
            )
        self._start_training_turn(events)
        if self.rules.wolf_game and any(
            state.hp and enemy.form == "wolf-seer"
            for enemy, state in zip(self.enemies, self.opponents, strict=True)
        ):
            known = self.random.choice(
                tuple(
                    enemy
                    for enemy, state in zip(self.enemies, self.opponents, strict=True)
                    if state.hp
                )
            )
            events.append(
                Event(
                    "wolf-reveal",
                    known.name,
                    name="Evil Wolf" if 6027 in known.traits else "Good Wolf",
                )
            )
        if self.rules.tear_rain_turns and (
            not self.player_turns
            or (
                (self.player_turns + 1 in self.rules.tear_rain_turns)
                != (self.player_turns in self.rules.tear_rain_turns)
            )
        ):
            weather = (
                "Waterside" if self.player_turns + 1 in self.rules.tear_rain_turns else "Sunlight"
            )
            events.append(Event("weather", weather))
        locked = self.locked_cards
        for index in locked:
            events.append(Event("card-lock", self.team[index].fighter.name))
        target = self.target_slot(actions.target - 1)
        for use in actions.skills:
            member, state = self.team[use.actor], self.allies[use.actor]
            skill = next((row for row in member.fighter.skills if row.slot == use.slot), None)
            if (
                skill is None
                or state.cooldowns.get(use.slot, 0)
                or use.actor not in self.able
                or state.has("skill-seal")
            ):
                raise DomainError(f"{member.fighter.name} skill {use.slot} is unavailable.")
            events.append(Event("skill", member.fighter.name, name=skill.name, value=skill.slot))
            self._apply(
                use.actor, use.recipient, skill.effects, skill.name, events, enemy_target=target
            )
            state.cooldowns[use.slot] = skill.cooldown
        hand = self.hand()
        for index in actions.spells:
            self._apply(index, None, (Effect("charge", 10_000),), "Command Spell", events)
            self.spells -= 1
        for index in actions.healing_spells:
            ally = self.allies[index]
            assert ally.max_hp is not None
            self._apply(index, None, (Effect("heal", ally.max_hp),), "Command Spell", events)
            self.spells -= 1
        if (
            self.rules.kiyohime
            and not self.opponents[0].responded
            and any(self.allies[index].has("pierce") for index in self.living)
        ):
            self.opponents[0].responded = True
            self.opponents[0].add(Effect("defense", 500, turns=3))
            events.append(
                Event("enemy-response", "Kiyohime", name="DEF Up", value=500, remaining=3)
            )
        if any(self.allies[index].gauge < 10_000 for index in actions.nps):
            raise DomainError("All selected NPs must be charged before the attack chain.")
        if self.rules.divine_wisdom:
            self._wisdom_reaction(events)
        if target != actions.target - 1:
            events.append(Event("enemy-target-focus", self.enemies[target].name))
        target_name = self.enemies[target].name
        wave = self.wave
        if actions.commands:
            self._commands(actions.commands, target, events)
        else:
            for chain, index in enumerate(actions.nps):
                if self.cleared or not any(self.hp):
                    break
                if not self.opponents[target].hp:
                    target = self._retarget()
                if index in self.np_users:
                    self._attack(index, target, chain, events)
        self.player_turns += 1
        if self.rules.dead_hazard and self.combat and not self.cleared:
            for index in self.living:
                if self.allies[index].magnitude("infection") >= 2100:
                    self.allies[index].hp = 0
                    events.append(Event("infection-retreat", self.team[index].fighter.name))
            if self.waiting:
                self._reinforce_frontline(events)
        if self.rules.forbidden_tome and self.wave == 2 and not any(self.hp):
            self._refill("round", events)
        if self.rules.wolf_game:
            self._wolf_expulsion(suspicion=True, events=events)
            self._wolf_check(events)
        if self.rules.forest_queen:
            self._refill("round", events)
        if self.rules.soul_gluttony:
            self._gluttony_start(events)
        if not self.cleared and not self.timed_out and any(self.hp):
            self._enemy_round(events)
            if self.rules.serpent_kings or self.rules.tactical_teachings:
                self._advance_wave(events)
            self._finish_training_turn(events)
            if self.rules.town_rules and self.living:
                self._town_round_end(events)
                self._advance_wave(events)
            if self.rules.chicken_counter and self.player_turns == 3:
                for slot, enemy in enumerate(self.enemies):
                    if enemy.form == "nameless-chicken" and self.opponents[slot].hp:
                        self.opponents[slot].hp = 0
                        events.append(Event("chicken-sacrifice", enemy.name))
                        self._bird_defeat(enemy.name, 1000, 5, events)
                        self._refill("hit", events)
                        break
        elif not self.cleared:
            self._end_allied_turn(events)
            if not self.rules.wolf_game:
                self._refill("round", events)
            self._advance_wave(events)
        if self.rules.wolf_game and not self.timed_out:
            self._wolf_expulsion(suspicion=False, events=events)
            self._wolf_check(events)
            if not self.timed_out:
                self._refill("round", events)
        if (
            not self.cleared
            and self.rules.turn_limit is not None
            and self.player_turns >= self.rules.turn_limit
        ):
            self.timed_out = True
            events.append(Event("turn-limit", self.enemies[0].name, value=self.rules.turn_limit))
        if self.rules.doomsday_devices and not self.cleared and self.living:
            self._device_drain(events)
        if (
            self.rules.dead_hazard
            and not self.cleared
            and (self.player_turns - self.wave_start_turn + 1) % 3 == 0
            and any(
                member.fighter.catalog_id in {"504300", "701400", "203900", "601200", "501000"}
                for member in self.team
            )
        ):
            self._hazard_treatment(1, "Chaldea Medical Team Treatment", events)
        for opponent in self.opponents:
            opponent.breaking = False
        if not self.cleared and not self.timed_out and self.waiting:
            self._reinforce_frontline(events)
        if self.rules.hera and not self.cleared and self.living:
            self._hera_next_labour()
        if self.rules.storm_arrival is not None and self.player_turns == 3:
            self._storm_entry(self.rules.storm_arrival, events)
        self._hand = None
        return TurnResult(
            actions,
            tuple(events),
            self.hp,
            tuple(row.gauge for row in self.allies),
            tuple(dict(row.cooldowns) for row in self.allies),
            tuple(tuple(row.effects) for row in self.allies),
            tuple(tuple(row.effects) for row in self.opponents),
            tuple(row.hp for row in self.allies),
            tuple(row.charge for row in self.opponents),
            hand,
            tuple(row.fractures for row in self.opponents),
            tuple(row.name for row in self.enemies),
            None if self.rules.repeat_reinforcements else len(self.reserve),
            tuple(row.resistance_stacks for row in self.opponents),
            target_name,
            tuple(sorted(self.chain_progress)),
            locked,
            wave,
            tuple(self.waiting),
        )

    def result(self, log: tuple[TurnResult, ...]) -> ReplayResult:
        reserve_hp = (
            sum(row.hp for row in self.reserve) if not self.rules.repeat_reinforcements else 0
        )
        reserve_hp += sum(unit.hp for wave in self.pending_waves for unit in wave)
        return ReplayResult(
            log,
            self.hp,
            self.cleared,
            self.enemy_rounds,
            not self.living,
            self.combat,
            reserve_hp,
            self.timed_out,
        )
