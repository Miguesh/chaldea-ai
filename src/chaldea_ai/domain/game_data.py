from dataclasses import dataclass

from chaldea_ai.domain.battle import UnsupportedMechanic
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.mechanics import NPConstants


@dataclass(frozen=True, slots=True)
class SourceEvidence:
    family: str
    url: str
    sha256: str
    revision: str


@dataclass(frozen=True, slots=True)
class CardFactors:
    damage: int
    refund: int


@dataclass(frozen=True, slots=True)
class RegionalRules:
    region: Region
    snapshot_id: str
    constants: NPConstants
    class_attack: dict[str, int]
    class_affinity: dict[str, dict[str, int]]
    attribute_affinity: dict[str, dict[str, int]]
    np_cards: dict[int, CardFactors]
    evidence: tuple[SourceEvidence, ...]

    def target_factors(
        self,
        attacker_class: str,
        target_class: str,
        attacker_attribute: str,
        target_attribute: str,
    ) -> tuple[int, int]:
        try:
            return (
                self.class_affinity[attacker_class][target_class],
                self.attribute_affinity[attacker_attribute][target_attribute],
            )
        except KeyError as exc:
            raise UnsupportedMechanic(f"No pinned regional affinity for {exc.args[0]}.") from exc


@dataclass(frozen=True, slots=True)
class SkillVariant:
    id: int
    slot: int
    strengthening: int
    unlock_quest: int | None
    unlock_phase: int | None
    cooldowns: tuple[int, ...]
    effects: tuple[str, ...]
    self_charge_bp: tuple[int | None, ...] = ()


@dataclass(frozen=True, slots=True)
class NPVariant:
    id: int
    card: int | None
    strengthening: int
    unlock_quest: int | None
    unlock_phase: int | None
    hit_weights: tuple[int, ...]
    offensive_rates: tuple[int, ...]
    damage_multipliers: tuple[int | None, ...]
    effects: tuple[str, ...]
    has_release_conditions: bool | None
    damage_target: str | None = None
    effects_outside_model: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ServantFacts:
    id: str
    class_name: str
    attribute: str
    cost: int
    active: tuple[SkillVariant, ...]
    passive: tuple[SkillVariant, ...]
    append: tuple[SkillVariant, ...]
    nps: tuple[NPVariant, ...]
    evidence: SourceEvidence
    playable: bool | None = None


@dataclass(frozen=True, slots=True)
class EssenceFacts:
    id: str
    cost: int
    attack_by_level: tuple[int, ...]
    has_skills: bool
    evidence: SourceEvidence
    level_caps: dict[int, int]
    standard_equipment: bool


@dataclass(frozen=True, slots=True)
class EnemyFacts:
    id: int
    class_name: str
    attribute: str
    hp: int
    hp_adjustment: int | None
    server_refund: int | None
    has_script: bool | None


@dataclass(frozen=True, slots=True)
class QuestWave:
    number: int
    enemies: tuple[EnemyFacts, ...]
    has_script: bool | None


@dataclass(frozen=True, slots=True)
class QuestFacts:
    id: int
    phase: int
    enemy_hash: str | None
    alternative_enemy_hashes: tuple[str, ...]
    consume_type: str
    cost: int
    opens_at: int | None
    closes_at: int | None
    has_release_conditions: bool | None
    has_restrictions: bool | None
    has_phase_scripts: bool | None
    waves: tuple[QuestWave, ...]
    evidence: SourceEvidence


@dataclass(frozen=True, slots=True)
class MaterialFacts:
    id: int
    name: str
    kind: str
    opens_at: int | None
    closes_at: int | None
