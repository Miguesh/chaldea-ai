"""Formation data, known command-card factors and reproducible hand scenarios."""

from dataclasses import dataclass
from random import Random
from typing import Literal

type Color = Literal["arts", "buster", "quick"]
type CardType = Literal["arts", "buster", "quick", "extra"]
type EnemyTargeting = Literal["spread", "focus"]

# Atlas NA NiceCard and NiceConstant, revision 2992b9.
CARD_FACTORS: dict[CardType, tuple[tuple[int, int], ...]] = {
    "arts": ((1000, 3000), (1200, 4500), (1400, 6000)),
    "buster": ((1500, 0), (1800, 0), (2100, 0)),
    "quick": ((800, 1000), (960, 1500), (1120, 2000)),
    "extra": ((1000, 1000),) * 3,
}


@dataclass(frozen=True, slots=True)
class Card:
    actor: int
    color: Color


@dataclass(frozen=True, slots=True)
class Command:
    actor: int
    card: Color | Literal["np"]
    critical: bool = False


@dataclass(frozen=True, slots=True)
class Face:
    card: CardType
    rate: int
    hits: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Combatant:
    hp: int
    atk: int
    class_rate: int
    deck: tuple[Color, ...]
    faces: tuple[Face, ...]
    defense_np: int
    incoming: tuple[tuple[int, int], ...]

    def face(self, color: CardType) -> Face:
        return next(entry for entry in self.faces if entry.card == color)


@dataclass(frozen=True, slots=True)
class EnemyAttack:
    atk: int
    class_rate: int
    normal: Color
    hits: tuple[int, ...]
    charges: int
    np_name: str
    np_card: Color
    np_value: int
    np_hits: tuple[int, ...]
    np_area: bool = False
    np_heal: int = 0
    np_poison_multiplier: int = 1000
    np_defense_down: int = 0
    max_actions: int = 3
    dealt_rate: int = 1000
    received_rate: int = 1000
    np_death: bool = False
    opening_sabotage: bool = False
    np_gain_down: int = 0
    np_debuff_turns: int = 3
    critical_rate: int = 0


@dataclass(frozen=True, slots=True)
class CombatScenario:
    seed: int
    targeting: EnemyTargeting = "spread"


class Deck:
    def __init__(self, seed: int) -> None:
        self.random = Random(seed)
        self.remaining: list[Card] = []
        self.lineup: tuple[int, ...] = ()

    def draw(self, lineup: tuple[tuple[int, tuple[Color, ...]], ...]) -> tuple[Card, ...]:
        positions = tuple(actor for actor, _ in lineup)
        if not self.remaining or positions != self.lineup:
            self.lineup = positions
            self.remaining = [Card(actor, color) for actor, cards in lineup for color in cards]
            self.random.shuffle(self.remaining)
        hand = tuple(self.remaining[:5])
        del self.remaining[:5]
        return hand
