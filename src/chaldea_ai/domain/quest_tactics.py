"""Rules for comparing scoped quest tactics independently of a player's roster."""

from dataclasses import dataclass
from itertools import permutations
from typing import Literal

from chaldea_ai.domain.game_data import SourceEvidence

DefeatEffect = Literal[
    "attack", "critical-rate", "critical-damage", "defense", "ignore-defense", "stun"
]


@dataclass(frozen=True, slots=True)
class QuestEntry:
    id: int
    name: str
    phases: tuple[int, ...]
    ap: int
    recommended_level: str
    no_support: bool
    no_continue: bool


@dataclass(frozen=True, slots=True)
class QuestBuff:
    effect: DefeatEffect
    permille: int
    turns: int


@dataclass(frozen=True, slots=True)
class TacticalEnemy:
    slot: int
    name: str
    class_name: str
    hp: int
    on_defeat: QuestBuff | None
    changes_to: str | None = None


@dataclass(frozen=True, slots=True)
class DefeatStep:
    defeated: int
    recipients: tuple[int, ...]
    buff: QuestBuff
    targets_frontline: bool = False


@dataclass(frozen=True, slots=True)
class ClassMatchup:
    enemy: int
    outgoing_permille: int | None
    incoming_permille: int | None
    alternate_outgoing_permille: int | None = None
    alternate_incoming_permille: int | None = None


@dataclass(frozen=True, slots=True)
class ReviewedQuestPhase:
    enemies: tuple[TacticalEnemy, ...]
    base_affinities: dict[tuple[str, str], int]
    outgoing_overrides: dict[tuple[str, str], int]
    incoming_overrides: dict[tuple[str, str], int]
    evidence: tuple[SourceEvidence, ...]
    unlock_label: str

    def affinity(self, ally: str, enemy: str) -> tuple[int | None, int | None]:
        outgoing, incoming = (ally, enemy), (enemy, ally)
        neutral = 1000 if ally == "shielder" and enemy else None
        return (
            self.outgoing_overrides.get(outgoing, self.base_affinities.get(outgoing, neutral)),
            self.incoming_overrides.get(incoming, self.base_affinities.get(incoming, neutral)),
        )

    def matchups(self, ally_class: str | None) -> tuple[ClassMatchup, ...]:
        ally = ally_class or ""
        return tuple(
            ClassMatchup(
                enemy.slot,
                *self.affinity(ally, enemy.class_name),
                *self.affinity(ally, enemy.changes_to or ""),
            )
            for enemy in self.enemies
        )

    def defeat_orders(self) -> tuple[tuple[DefeatStep, ...], ...]:
        if any(enemy.on_defeat is None for enemy in self.enemies):
            return ()
        return tuple(
            tuple(
                DefeatStep(
                    enemy.slot,
                    ()
                    if enemy.on_defeat.effect == "stun"
                    else tuple(row.slot for row in order[index + 1 :]),
                    enemy.on_defeat,
                    enemy.on_defeat.effect == "stun",
                )
                for index, enemy in enumerate(order)
                if enemy.on_defeat is not None
            )
            for order in permutations(self.enemies)
        )
