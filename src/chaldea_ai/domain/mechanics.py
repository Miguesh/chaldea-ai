from dataclasses import dataclass
from math import floor
from struct import Struct

from chaldea_ai.domain.battle import UnsupportedMechanic
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import DomainError

MECHANICS_VERSION = "na-np-v1"
MECHANICS_SOURCES = (
    "https://apps.atlasacademy.io/fgo-docs/deeper/battle/damage.html",
    "https://apps.atlasacademy.io/fgo-docs/deeper/battle/np.html",
    "https://apps.atlasacademy.io/fgo-docs/deeper/battle/32-bit-float.html",
    "https://apps.atlasacademy.io/fgo-docs/#range-of-randommodifier-in-the-damage-formula",
    "https://atlasacademy.io/fgo-glossary/",
)
_FLOAT32 = Struct("<f")


def _f32(value: int | float) -> float:
    return float(_FLOAT32.unpack(_FLOAT32.pack(value))[0])


def _ratio(permille: int) -> float:
    return _f32(_f32(permille) / 1000.0)


def _bonus(permille: int) -> float:
    return _f32(1.0 + _ratio(permille))


def _product(first: int | float, *values: float) -> float:
    result = _f32(first)
    for value in values:
        result = _f32(result * value)
    return result


@dataclass(frozen=True, slots=True)
class Modifiers:
    """Resolved effective modifiers. Each percentage is in parts per thousand."""

    card_damage: int
    card_refund: int
    attack: int
    defense: int
    power: int
    np_damage: int
    refund: int
    special_defense: int
    flat_damage: int
    target_flat_damage: int

    def __post_init__(self) -> None:
        ratios = (
            self.card_damage,
            self.card_refund,
            self.attack,
            self.defense,
            self.power,
            self.np_damage,
            self.refund,
            self.special_defense,
        )
        if any(abs(value) > 100_000 for value in ratios) or self.refund < -1000:
            raise DomainError("Resolved modifiers are outside the supported numeric domain.")
        if any(abs(value) > 100_000_000 for value in (self.flat_damage, self.target_flat_damage)):
            raise DomainError("Flat damage operands are outside the supported numeric domain.")


@dataclass(frozen=True, slots=True)
class NPActor:
    atk: int
    multiplier: int
    card_damage: int
    card_refund: int
    class_attack: int
    offensive_rate: int
    hits: tuple[int, ...]
    special_attack: int = 1000

    def __post_init__(self) -> None:
        if not 1 <= self.atk <= 1_000_000 or not 1 <= self.multiplier <= 100_000:
            raise DomainError("ATK and NP multiplier must be positive supported inputs.")
        if any(
            not 0 <= value <= 100_000
            for value in (
                self.card_damage,
                self.card_refund,
                self.class_attack,
                self.offensive_rate,
                self.special_attack,
            )
        ):
            raise DomainError("NP card, class and offensive NP factors are out of range.")
        if (
            not 1 <= len(self.hits) <= 30
            or any(not 0 <= hit <= 100 for hit in self.hits)
            or sum(self.hits) == 0
        ):
            raise DomainError("A supported NP needs a nonzero distribution of up to 30 hits.")


@dataclass(frozen=True, slots=True)
class NPTarget:
    hp: int
    class_affinity: int
    attribute_affinity: int
    server_refund: int

    def __post_init__(self) -> None:
        if self.hp < 1 or any(
            not 0 <= value <= 10_000
            for value in (
                self.class_affinity,
                self.attribute_affinity,
                self.server_refund,
            )
        ):
            raise DomainError("Invalid target HP, affinities or enemy refund modifier.")


@dataclass(frozen=True, slots=True)
class NPConstants:
    random_min: int
    random_max_exclusive: int
    overkill: int

    def __post_init__(self) -> None:
        if (
            not 0 < self.random_min < self.random_max_exclusive <= 10_000
            or not 1000 <= self.overkill <= 10_000
        ):
            raise DomainError("Invalid bounds or overkill factor for NP calculation.")


@dataclass(frozen=True, slots=True)
class NPRange:
    minimum_damage: int
    maximum_damage: int
    minimum_refund_bp: int
    maximum_refund_bp: int
    guaranteed_defeat: bool


def distribute_hits(total: int, distribution: tuple[int, ...]) -> tuple[int, ...]:
    if total < 0 or not distribution or min(distribution) < 0 or sum(distribution) == 0:
        raise DomainError("Invalid damage or hit distribution.")
    weights = sum(distribution)
    first = tuple(total * weight // weights for weight in distribution[:-1])
    return (*first, total - sum(first))


def refund_per_hit(
    offensive: int,
    card: int,
    server: int,
    card_bonus: int,
    gain_bonus: int,
    *,
    first_bonus: int = 0,
    critical: bool = False,
    overkill: int = 1000,
) -> int:
    """Result is in 0.01% of the NP gauge. NP replay supplies no chain or critical bonus."""
    card_term = _f32(_ratio(first_bonus) + _product(_ratio(card), max(_bonus(card_bonus), 0.0)))
    base = floor(
        _product(
            offensive,
            card_term,
            _ratio(server),
            _bonus(gain_bonus),
            2.0 if critical else 1.0,
        )
    )
    return floor(_product(base, _ratio(overkill)))


@dataclass(frozen=True, slots=True)
class CardBonuses:
    first_damage: int = 0
    first_refund: int = 0
    critical: bool = False
    extra: int = 1000
    buster_chain: int = 0


def _damage(
    actor: NPActor,
    target: NPTarget,
    m: Modifiers,
    roll: int,
    bonuses: CardBonuses,
) -> int:
    base = _product(
        actor.atk,
        _ratio(actor.multiplier),
        _f32(
            _ratio(bonuses.first_damage)
            + _product(_ratio(actor.card_damage), max(_bonus(m.card_damage), 0.0))
        ),
        _ratio(actor.class_attack),
        _ratio(target.class_affinity),
        _ratio(target.attribute_affinity),
        _ratio(roll),
        _f32(0.23),
        max(_bonus(m.attack - m.defense), 0.0),
        2.0 if bonuses.critical else 1.0,
        _ratio(bonuses.extra),
        max(_bonus(-m.special_defense), 0.0),
        max(_bonus(m.power + m.np_damage), _f32(0.001)),
        _ratio(actor.special_attack),
    )
    flat = _f32(_f32(base + _f32(m.flat_damage)) + _f32(m.target_flat_damage))
    return floor(max(_f32(flat + _product(actor.atk, _ratio(bonuses.buster_chain))), 0.0))


def _overkill_hits(hits: tuple[int, ...], hp: int, *, include_killing_hit: bool) -> int:
    total = count = 0
    for hit in hits:
        before = total
        total += hit
        if (total if include_killing_hit else before) >= hp:
            count += 1
    return count


def np_range(
    region: Region,
    actor: NPActor,
    target: NPTarget,
    modifiers: Modifiers,
    constants: NPConstants,
    *,
    unsupported: tuple[str, ...] = (),
    bonuses: CardBonuses = CardBonuses(),
) -> NPRange:
    if region != Region.NA or unsupported:
        raise UnsupportedMechanic(
            "Unsupported NP calculation: "
            + (", ".join(unsupported) if unsupported else str(region))
        )
    minimum = _damage(actor, target, modifiers, constants.random_min, bonuses)
    maximum = _damage(actor, target, modifiers, constants.random_max_exclusive - 1, bonuses)
    base = refund_per_hit(
        actor.offensive_rate,
        actor.card_refund,
        target.server_refund,
        modifiers.card_refund,
        modifiers.refund,
        first_bonus=bonuses.first_refund,
        critical=bonuses.critical,
    )
    boosted = floor(_product(base, _ratio(constants.overkill)))
    lower_hits = _overkill_hits(
        distribute_hits(minimum, actor.hits), target.hp, include_killing_hit=False
    )
    upper_hits = _overkill_hits(
        distribute_hits(maximum, actor.hits), target.hp, include_killing_hit=True
    )
    total_base = base * len(actor.hits)
    return NPRange(
        minimum,
        maximum,
        total_base + (boosted - base) * lower_hits,
        total_base + (boosted - base) * upper_hits,
        minimum >= target.hp,
    )
