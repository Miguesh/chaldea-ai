from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from chaldea_ai.application.accounts import AccountService
from chaldea_ai.application.contracts import ApplicationError, MissingEvidence, NotFound
from chaldea_ai.application.planning import (
    InputScope,
    PlanningData,
    PlanningService,
    RankingObjective,
    StrategyReport,
)
from chaldea_ai.domain.account import Account, OwnedServant
from chaldea_ai.domain.battle import Build, NPOutcome, Scenario, UnsupportedMechanic, Wave
from chaldea_ai.domain.catalog import CatalogSnapshot, Region
from chaldea_ai.domain.evidence import DomainError, Evidence, EvidenceStatus
from chaldea_ai.domain.game_data import (
    EssenceFacts,
    NPVariant,
    QuestFacts,
    RegionalRules,
    ServantFacts,
    SkillVariant,
    SourceEvidence,
)
from chaldea_ai.domain.mechanics import Modifiers, NPActor, NPTarget, np_range


@dataclass(frozen=True, slots=True)
class StrategyConditions:
    quest_access_confirmed: bool
    effects_reviewed: bool
    external_support: str | None = None
    mystic_code: str | None = None
    unsupported: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class VerifiedBuild:
    servant_id: UUID
    np_variant_id: int
    starting_charge: int
    modifiers: tuple[tuple[Modifiers, ...], ...]
    charge_skill_id: int | None = None
    essence_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class VerifiedScenario:
    version: int
    region: Region
    snapshot_id: str
    quest_id: int
    phase: int
    team_size: int
    source: str
    conditions: StrategyConditions
    builds: tuple[VerifiedBuild, ...]

    def __post_init__(self) -> None:
        if self.version != 1 or not self.snapshot_id.strip() or not self.source.strip():
            raise DomainError(
                "Verified scenario needs version 1, snapshot, and condition provenance."
            )
        if not 1 <= self.team_size <= 3 or self.quest_id < 1 or self.phase < 1 or not self.builds:
            raise DomainError(
                "Provide a quest phase, candidate builds and a team size of one to three."
            )
        if len({build.servant_id for build in self.builds}) != len(self.builds):
            raise DomainError("Use one verified build per owned Servant copy.")
        if any(build.starting_charge < 0 for build in self.builds):
            raise DomainError("Starting charge must be nonnegative.")


@dataclass(frozen=True, slots=True)
class CompiledScenario:
    data: PlanningData
    evidence: tuple[SourceEvidence, ...]
    conditions: StrategyConditions
    phase: int
    enemy_hash: str | None


class MechanicsProvider(Protocol):
    def rules(self, snapshot: CatalogSnapshot, *, offline: bool = False) -> RegionalRules: ...

    def quest_facts(
        self,
        snapshot: CatalogSnapshot,
        quest_id: int,
        phase: int,
        *,
        offline: bool = False,
    ) -> QuestFacts: ...

    def servant_facts(
        self,
        snapshot: CatalogSnapshot,
        catalog_id: str,
        *,
        offline: bool = False,
    ) -> ServantFacts: ...

    def essence_facts(
        self,
        snapshot: CatalogSnapshot,
        catalog_id: str,
        *,
        offline: bool = False,
    ) -> EssenceFacts: ...


@dataclass(frozen=True, slots=True)
class VerifiedAssessment:
    outcome: str
    detail: str | None = None
    report: StrategyReport | None = None
    atlas_evidence: tuple[SourceEvidence, ...] = ()
    evaluated_builds: tuple[Build, ...] = ()
    phase: int | None = None
    enemy_hash: str | None = None


class VerifiedPlanningService:
    def __init__(
        self, accounts: AccountService, planning: PlanningService, provider: MechanicsProvider
    ) -> None:
        self._accounts = accounts
        self._planning = planning
        self._provider = provider

    def analyze(
        self,
        account_id: UUID,
        request: VerifiedScenario,
        *,
        offline: bool = True,
        top: int = 5,
        objective: RankingObjective = RankingObjective.MINIMUM_ACTIONS,
    ) -> VerifiedAssessment:
        try:
            if request.region != Region.NA:
                raise UnsupportedMechanic(
                    "Formula-backed battle planning currently requires NA evidence."
                )
            account = self._accounts.get(account_id)
            snapshot = self._accounts.catalog_snapshot(request.region, request.snapshot_id)
            owned_ids = {build.servant_id for build in request.builds}
            equipment_ids = {build.essence_id for build in request.builds} - {None}
            owned_servants = {item.id: item.reference for item in account.servants}
            owned_essences = {item.id: item.reference for item in account.craft_essences}
            if not owned_ids.issubset(owned_servants) or not equipment_ids.issubset(owned_essences):
                raise NotFound("The scenario references an unowned Servant or Craft Essence UUID.")
            servant_catalog = {
                ref.catalog_id for owned_id, ref in owned_servants.items() if owned_id in owned_ids
            }
            essence_catalog = {
                ref.catalog_id
                for owned_id, ref in owned_essences.items()
                if owned_id in equipment_ids
            }
            compiled = compile_scenario(
                request,
                account,
                self._provider.rules(snapshot, offline=offline),
                self._provider.quest_facts(
                    snapshot, request.quest_id, request.phase, offline=offline
                ),
                {
                    id_: self._provider.servant_facts(snapshot, id_, offline=offline)
                    for id_ in sorted(servant_catalog)
                },
                {
                    id_: self._provider.essence_facts(snapshot, id_, offline=offline)
                    for id_ in sorted(essence_catalog)
                },
            )
            report = self._planning.rank_snapshot(
                account, compiled.data, str(request.quest_id), top=top, objective=objective
            )
        except UnsupportedMechanic as exc:
            return VerifiedAssessment("unsupported-mechanics", detail=str(exc))
        except (MissingEvidence, NotFound) as exc:
            return VerifiedAssessment("missing-data", detail=str(exc))
        return VerifiedAssessment(
            report.outcome,
            report=report,
            atlas_evidence=compiled.evidence,
            evaluated_builds=compiled.data.scenarios[0].builds,
            phase=compiled.phase,
            enemy_hash=compiled.enemy_hash,
        )


def _confirmed(value: Evidence[int], label: str) -> int:
    if value.status != EvidenceStatus.CONFIRMED or value.value is None:
        raise MissingEvidence(f"Confirmed {label} is required for formula-backed planning.")
    return value.value


def _strengthening(owned: OwnedServant, quest: int | None, phase: int | None) -> None:
    if quest is None:
        return
    key = f"quest:{quest}" if phase is None else f"quest:{quest}:{phase}"
    record = next((item for item in owned.strengthening if item.strengthening_id == key), None)
    if (
        record is None
        or record.completed.status != EvidenceStatus.CONFIRMED
        or record.completed.value is not True
    ):
        raise MissingEvidence(f"Confirm strengthened variant condition {key} for {owned.id}.")


def _variant(
    owned: OwnedServant, facts: ServantFacts, np_id: int, level: int
) -> tuple[NPVariant, int, int]:
    variant = next((item for item in facts.nps if item.id == np_id), None)
    if variant is None:
        raise NotFound(f"NP variant {np_id} is absent from the pinned Servant definition.")
    _strengthening(owned, variant.unlock_quest, variant.unlock_phase)
    if (
        variant.effects != ("damageNp", *variant.effects_outside_model)
        or variant.has_release_conditions is not False
        or (variant.strengthening > 1 and variant.unlock_quest is None)
    ):
        raise UnsupportedMechanic(
            "NP effects or availability conditions require a broader replay model."
        )
    if not 1 <= level <= min(len(variant.offensive_rates), len(variant.damage_multipliers)):
        raise ApplicationError("The pinned NP level has no supported damage and refund operands.")
    multiplier = variant.damage_multipliers[level - 1]
    if multiplier is None:
        raise UnsupportedMechanic("NP multiplier is conditional or unavailable.")
    return variant, multiplier, variant.offensive_rates[level - 1]


def _charge(owned: OwnedServant, fact: SkillVariant) -> tuple[int, int]:
    _strengthening(owned, fact.unlock_quest, fact.unlock_phase)
    if fact.strengthening > 1 and fact.unlock_quest is None:
        raise UnsupportedMechanic("Self-charge variant has unresolved availability conditions.")
    active = next((item for item in owned.active_skills if item.skill_id == str(fact.slot)), None)
    if active is None:
        raise MissingEvidence(f"Confirm active skill slot {fact.slot} for {owned.id}.")
    level = _confirmed(active.level, f"active skill slot {fact.slot} level")
    if not 1 <= level <= min(len(fact.cooldowns), len(fact.self_charge_bp)):
        raise UnsupportedMechanic("Skill has no supported charge and cooldown at this level.")
    amount = fact.self_charge_bp[level - 1]
    cooldown = fact.cooldowns[level - 1]
    if amount is None or amount <= 0 or amount % 100 or cooldown < 1:
        raise UnsupportedMechanic(
            "Only unconditional, positive whole-percent self-charge is supported."
        )
    return amount // 100, cooldown


def compile_scenario(
    request: VerifiedScenario,
    account: Account,
    rules: RegionalRules,
    quest: QuestFacts,
    servants: Mapping[str, ServantFacts],
    essences: Mapping[str, EssenceFacts],
) -> CompiledScenario:
    if request.region != Region.NA:
        raise UnsupportedMechanic("Formula-backed battle planning currently requires NA evidence.")
    if (
        (rules.region, rules.snapshot_id) != (request.region, request.snapshot_id)
        or account.profile.region != request.region
        or (quest.id, quest.phase) != (request.quest_id, request.phase)
    ):
        raise ApplicationError("The selected account, quest, rules and snapshot do not match.")
    conditions = request.conditions
    if not conditions.quest_access_confirmed or not conditions.effects_reviewed:
        raise MissingEvidence(
            "Confirm quest accessibility and review effective scenario modifiers."
        )
    unsupported = list(conditions.unsupported)
    if conditions.external_support:
        unsupported.append(f"external support ({conditions.external_support})")
    if conditions.mystic_code:
        unsupported.append(f"Mystic Code ({conditions.mystic_code})")
    if quest.has_phase_scripts is not False or quest.has_restrictions is not False:
        unsupported.append("quest scripts or entrance restrictions need review")
    if any(
        wave.has_script is not False or any(enemy.has_script is not False for enemy in wave.enemies)
        for wave in quest.waves
    ):
        unsupported.append("enemy or wave scripts are present or unknown")
    if len(set(quest.alternative_enemy_hashes)) > 1:
        unsupported.append("multiple enemy configurations need a selected, reviewed variant")
    if unsupported:
        raise UnsupportedMechanic(", ".join(unsupported))
    if not 1 <= len(quest.waves) <= 3 or tuple(w.number for w in quest.waves) != tuple(
        range(1, len(quest.waves) + 1)
    ):
        raise UnsupportedMechanic("The supported quest model needs one to three consecutive waves.")
    if any(
        enemy.hp_adjustment != 0 or enemy.server_refund is None
        for wave in quest.waves
        for enemy in wave.enemies
    ):
        raise UnsupportedMechanic(
            "Enemy HP adjustments or missing refund factors require a broader model."
        )

    owned_servants = {servant.id: servant for servant in account.servants}
    owned_essences = {essence.id: essence for essence in account.craft_essences}
    evidence = [*rules.evidence, quest.evidence]
    builds = []
    for entry in request.builds:
        owned = owned_servants.get(entry.servant_id)
        if owned is None:
            raise NotFound(
                f"Owned Servant {entry.servant_id} does not belong to the selected account."
            )
        if owned.reference.snapshot_id != request.snapshot_id:
            raise ApplicationError("Every selected owned copy must use the same pinned catalog.")
        facts = servants.get(owned.reference.catalog_id)
        if facts is None or facts.id != owned.reference.catalog_id:
            raise ApplicationError("The selected Servant has no pinned mechanics evidence.")
        if facts.playable is not True:
            raise UnsupportedMechanic(
                "The pinned catalog does not identify this Servant as playable."
            )
        evidence.append(facts.evidence)
        level = _confirmed(owned.level, "Servant level")
        np_level = _confirmed(owned.np_level, "NP level")
        atk = _confirmed(owned.atk, "Servant ATK before equipment")
        cost = facts.cost
        if entry.essence_id is not None:
            essence = owned_essences.get(entry.essence_id)
            if essence is None or essence.reference.snapshot_id != request.snapshot_id:
                raise ApplicationError(
                    "The Craft Essence copy must belong to this account and snapshot."
                )
            item = essences.get(essence.reference.catalog_id)
            if item is None or item.id != essence.reference.catalog_id:
                raise ApplicationError("The Craft Essence has no pinned mechanics evidence.")
            ce_level = _confirmed(essence.level, "Craft Essence level")
            limit_break = _confirmed(essence.limit_break, "Craft Essence limit break")
            if item.has_skills or not item.standard_equipment:
                raise UnsupportedMechanic(
                    "Craft Essence effects or restrictions are outside the current replay model."
                )
            cap = item.level_caps.get(limit_break)
            if cap is None:
                raise MissingEvidence(
                    "No archived Craft Essence level cap for the confirmed limit break."
                )
            if not 1 <= ce_level <= min(cap, len(item.attack_by_level)):
                raise ApplicationError("Craft Essence ATK is unavailable at this owned level.")
            ce_attack = item.attack_by_level[ce_level - 1]
            if essence.atk.status == EvidenceStatus.CONFIRMED and essence.atk.value != ce_attack:
                raise ApplicationError(
                    "Confirmed Craft Essence ATK disagrees with its archived growth table."
                )
            atk += ce_attack
            cost += item.cost
            evidence.append(item.evidence)

        variant, multiplier, offensive = _variant(owned, facts, entry.np_variant_id, np_level)
        card = rules.np_cards.get(variant.card) if variant.card is not None else None
        attack_rate = rules.class_attack.get(facts.class_name)
        if card is None or attack_rate is None:
            raise UnsupportedMechanic("NP card modifier or class attack factor is unavailable.")
        if variant.damage_target not in {"enemyAll", "enemy", "enemyOne"} or (
            variant.damage_target != "enemyAll" and any(len(w.enemies) != 1 for w in quest.waves)
        ):
            raise UnsupportedMechanic("NP targeting does not cover the supplied enemy waves.")
        actor = NPActor(
            atk, multiplier, card.damage, card.refund, attack_rate, offensive, variant.hit_weights
        )
        if len(entry.modifiers) != len(quest.waves) or any(
            len(values) != len(wave.enemies)
            for values, wave in zip(entry.modifiers, quest.waves, strict=True)
        ):
            raise ApplicationError("Provide reviewed effective modifiers for each wave and enemy.")
        outcomes = []
        for wave, modifiers in zip(quest.waves, entry.modifiers, strict=True):
            values = []
            for enemy, modifier in zip(wave.enemies, modifiers, strict=True):
                assert enemy.server_refund is not None
                affinity, attribute = rules.target_factors(
                    facts.class_name, enemy.class_name, facts.attribute, enemy.attribute
                )
                values.append(
                    np_range(
                        request.region,
                        actor,
                        NPTarget(enemy.hp, affinity, attribute, enemy.server_refund),
                        modifier,
                        rules.constants,
                    )
                )
            lower = sum(value.minimum_refund_bp for value in values)
            outcomes.append(
                NPOutcome(
                    wave.number,
                    tuple(value.minimum_damage for value in values),
                    lower // 100,
                    lower,
                    sum(value.maximum_refund_bp for value in values),
                    tuple(value.maximum_damage for value in values),
                )
            )
        charge = 0
        cooldown = None
        if entry.charge_skill_id is not None:
            skill = next((item for item in facts.active if item.id == entry.charge_skill_id), None)
            if skill is None:
                raise NotFound("Self-charge skill is absent from the pinned Servant definition.")
            charge, cooldown = _charge(owned, skill)
        builds.append(
            Build(
                facts.id,
                level,
                np_level,
                cost,
                entry.starting_charge,
                charge,
                tuple(outcomes),
                owned.id,
                entry.essence_id,
                cooldown,
                entry.charge_skill_id,
                entry.np_variant_id,
                tuple(
                    f"{effect} follows damage and is outside HP/card-free wave replay."
                    for effect in variant.effects_outside_model
                ),
            )
        )
    if len({item.revision for item in evidence}) != 1:
        raise ApplicationError("The mechanics sources span more than one Atlas revision.")
    scenario = Scenario(
        str(quest.id),
        tuple(Wave(tuple(enemy.hp for enemy in wave.enemies)) for wave in quest.waves),
        request.team_size,
        tuple(builds),
    )
    data = PlanningData(
        1,
        request.region,
        request.snapshot_id,
        request.source,
        InputScope.USER_SUPPLIED,
        scenarios=(scenario,),
    )
    return CompiledScenario(
        data, tuple(dict.fromkeys(evidence)), conditions, quest.phase, quest.enemy_hash
    )
