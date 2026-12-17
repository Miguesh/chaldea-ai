"""Read-only Advanced Quest planning through the existing local console API."""

from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field, ValidationError

from chaldea_ai.application.accounts import AccountService
from chaldea_ai.application.contracts import ApplicationError, NotFound
from chaldea_ai.application.quest_analysis import (
    ModelStatus,
    QuestAnalysis,
    QuestModel,
    quest_analysis,
)
from chaldea_ai.application.quest_benchmark import TargetBenchmark
from chaldea_ai.application.quest_planning import QuestAssessment, assess_quest
from chaldea_ai.application.quest_replay import (
    MAX_REPLAY_TURNS,
    Choice,
    CombatTrial,
    Encounter,
    RosterProfile,
    Search,
    _cost,
    combat_trials,
    search,
)
from chaldea_ai.application.quest_solver import refine_combat
from chaldea_ai.domain.account import Account
from chaldea_ai.domain.evidence import DomainError
from chaldea_ai.domain.game_data import SourceEvidence
from chaldea_ai.domain.quest_cards import Color, CombatScenario, Command, EnemyTargeting
from chaldea_ai.domain.quest_replay import (
    EnemyPolicy,
    Equipment,
    ReplayResult,
    Roll,
    SkillUse,
    Turn,
)
from chaldea_ai.infrastructure.advanced_quest_manifest import (
    PhaseRecord,
    source,
)
from chaldea_ai.infrastructure.atlas_advanced_quests import AtlasAdvancedQuests, QuestIndex
from chaldea_ai.infrastructure.atlas_quest_replay import SOURCES, CopyProjection
from chaldea_ai.infrastructure.synthetic import DEMO_SNAPSHOT_ID

_Position = Annotated[int, Field(ge=0, le=5)]
_Slot = Annotated[int, Field(ge=1, le=3)]
_EnemySlot = Annotated[int, Field(ge=1, le=6)]


class SkillAction(BaseModel):
    actor: _Position
    slot: _Slot
    recipient: _Position | None = None


class TurnAction(BaseModel):
    target: _EnemySlot
    skills: list[SkillAction] = Field(default_factory=list, max_length=9)
    spells: list[_Position] = Field(default_factory=list, max_length=3)
    healing_spells: list[_Position] = Field(default_factory=list, max_length=3)
    nps: list[_Position] = Field(default_factory=list, max_length=3)
    commands: list["CommandAction"] = Field(default_factory=list, max_length=3)


class CommandAction(BaseModel):
    actor: _Position
    card: Color | Literal["np"]
    critical: bool = False


class TeamMember(BaseModel):
    servant: UUID
    essence: UUID | None = None


class ReplayRequest(BaseModel):
    team: list[TeamMember] = Field(min_length=1, max_length=6)
    turns: list[TurnAction] = Field(min_length=1, max_length=MAX_REPLAY_TURNS)
    policy: EnemyPolicy = "early"
    roll: Roll = "low"
    spells: int = Field(default=0, ge=0, le=3)
    combat: "CombatRequest | None" = None


class CombatRequest(BaseModel):
    seed: int = Field(ge=0, le=1_000_000)
    targeting: EnemyTargeting = "spread"


class QuestAnalysisInput(BaseModel):
    model: str | None = Field(default=None, min_length=1, max_length=160)
    allow_external: bool = False
    language: Literal["English", "Spanish"] = "Spanish"


class RecordedTurn(BaseModel):
    actions: TurnAction


class RecordedBattle(BaseModel):
    turns: list[RecordedTurn] = Field(min_length=1, max_length=MAX_REPLAY_TURNS)
    combat: CombatRequest


class RecordedStrategy(BaseModel):
    team: list[TeamMember] = Field(min_length=1, max_length=6)
    spells: int = Field(default=0, ge=0, le=3)
    result: RecordedBattle
    target_order: list[_EnemySlot] = Field(default_factory=list, max_length=6)
    sampled: int = Field(default=1, ge=1)
    roll: Roll = "low"


class RecordedClear(BaseModel):
    roster_profile: RosterProfile
    trial: RecordedStrategy


def _replay_actions(rows: list[TurnAction]) -> tuple[Turn, ...]:
    return tuple(
        Turn(
            row.target,
            tuple(SkillUse(item.actor, item.slot, item.recipient) for item in row.skills),
            tuple(row.spells),
            tuple(row.nps),
            tuple(Command(item.actor, item.card, item.critical) for item in row.commands),
            tuple(row.healing_spells),
        )
        for row in rows
    )


def _recorded_clear(
    archive: str | None, encounter: Encounter, profile: RosterProfile
) -> CombatTrial | None:
    if archive is None:
        return None
    try:
        saved = RecordedClear.model_validate_json(archive)
        if saved.roster_profile != profile:
            return None
        trial = saved.trial
        choices = tuple(Choice(row.servant, row.essence) for row in trial.team)
        team = encounter.team(choices)
        scenario = CombatScenario(trial.result.combat.seed, trial.result.combat.targeting)
        turns = _replay_actions([row.actions for row in trial.result.turns])
        result = encounter.replay(choices, turns, "early", trial.roll, trial.spells, scenario)
        if result.cleared:
            return CombatTrial(
                choices,
                trial.spells,
                tuple(trial.target_order),
                result,
                _cost(team),
                trial.sampled,
                trial.roll,
            )
    except (ValidationError, DomainError):
        return None
    return None


@dataclass(frozen=True, slots=True)
class PhaseCoverage:
    quest: int
    phase: int
    status: Literal["combat", "structure", "awaiting-data"]
    waves: int


@dataclass(frozen=True, slots=True)
class CatalogView(QuestIndex):
    coverage: tuple[PhaseCoverage, ...]
    reference_revision: str | None


@dataclass(frozen=True, slots=True)
class PhaseEvidence:
    record: PhaseRecord
    source: SourceEvidence
    provider_timestamp: int


@dataclass(frozen=True, slots=True)
class PhaseBenchmark:
    profile: RosterProfile
    copies_screened: int
    damaging_copies: int
    targets: tuple[TargetBenchmark, ...]
    sources: tuple[SourceEvidence, ...]


@dataclass(frozen=True, slots=True)
class ReplayOptions:
    revision: str
    sources: tuple[SourceEvidence, ...]
    roster: tuple[CopyProjection, ...]
    equipment: tuple[Equipment, ...]
    search: Search
    combat_trials: tuple[CombatTrial, ...]
    profile: RosterProfile = "saved"
    required_chains: tuple[Color, ...] = ()
    recorded_clear: CombatTrial | None = None


def advanced_quest_routes(
    api: APIRouter, accounts: AccountService, catalog: AtlasAdvancedQuests, model: QuestModel
) -> None:
    path = "/accounts/{account_id}/operations/advanced-quests"

    @api.get("/quest-model")
    def model_status() -> ModelStatus:
        return model.status()

    @api.post("/quest-model/probe")
    def model_probe(request: QuestAnalysisInput) -> ModelStatus:
        selected = model.require_access(request.model, allow_external=True)
        reply = model.explain(
            selected,
            '{"quest":"Connection probe","options":[],"language":"English"}',
        )
        if reply.option:
            raise ApplicationError("The model did not follow the connection probe schema.")
        status = model.status()
        return ModelStatus(status.provider, selected, status.external, status.ready)

    @api.get(path)
    def quest_list(account_id: UUID) -> CatalogView:
        index = catalog.index_for(accounts.get(account_id))
        synthetic = index.dataset == "synthetic"
        structure = None if synthetic else catalog.data.manifest()
        records = {(row.quest, row.phase): row for row in structure.phases} if structure else {}
        coverage = []
        for quest in index.quests:
            for phase in quest.phases:
                record = records.get((quest.id, phase))
                status: Literal["combat", "structure", "awaiting-data"] = (
                    "combat"
                    if catalog.reviewed(quest, phase, synthetic=synthetic) is not None
                    else "structure"
                    if record
                    else "awaiting-data"
                )
                coverage.append(
                    PhaseCoverage(
                        quest.id, phase, status, len(record.wave_data) if record else int(synthetic)
                    )
                )
        return CatalogView(
            index.revision,
            index.quests,
            index.dataset,
            tuple(coverage),
            structure.provider.hash if structure else None,
        )

    def phase_context(
        account_id: UUID,
        quest_id: int,
        phase: int,
    ) -> tuple[Account, str, QuestAssessment]:
        account = accounts.get(account_id)
        index = catalog.index_for(account)
        quest = next(
            (row for row in index.quests if row.id == quest_id and phase in row.phases), None
        )
        if quest is None:
            raise NotFound("This Advanced Quest phase is unavailable in the installed NA release.")
        assessment = assess_quest(
            quest,
            phase,
            account,
            catalog.servants(index.revision, account.profile.region),
            catalog.reviewed(quest, phase, synthetic=index.dataset == "synthetic"),
        )
        return account, index.revision, assessment

    @api.get(path + "/{quest_id}/{phase}")
    def quest_detail(account_id: UUID, quest_id: int, phase: int) -> QuestAssessment:
        return phase_context(account_id, quest_id, phase)[2]

    @api.get(path + "/{quest_id}/{phase}/evidence")
    def phase_evidence(account_id: UUID, quest_id: int, phase: int) -> PhaseEvidence:
        _, revision, _ = phase_context(account_id, quest_id, phase)
        if revision == DEMO_SNAPSHOT_ID:
            raise NotFound("This synthetic encounter has no Atlas archive.")
        structure = catalog.data.manifest()
        if structure is None or (record := structure.record(quest_id, phase)) is None:
            raise NotFound("This phase has no archived structure yet.")
        return PhaseEvidence(
            record, source(record, structure.provider), structure.provider.timestamp
        )

    @api.get(path + "/{quest_id}/{phase}/benchmark")
    def phase_benchmark(
        account_id: UUID, quest_id: int, phase: int, profile: RosterProfile = "projected"
    ) -> PhaseBenchmark:
        account, revision, assessment = phase_context(account_id, quest_id, phase)
        if revision == DEMO_SNAPSHOT_ID:
            raise NotFound("This synthetic encounter has no Atlas benchmark.")
        structure = catalog.data.manifest()
        if structure is None or (record := structure.record(quest_id, phase)) is None:
            raise NotFound("This phase has no archived structure yet.")
        count, targets = catalog.benchmark(
            revision, account, assessment, record, structure.class_table, profile
        )
        return PhaseBenchmark(
            profile,
            len(assessment.candidates),
            count,
            targets,
            (source(record, structure.provider), structure.class_table.source()),
        )

    def encounter_data(
        account_id: UUID,
        quest_id: int,
        phase: int,
        profile: RosterProfile,
    ) -> tuple[str, Encounter, tuple[CopyProjection, ...], tuple[SourceEvidence, ...]]:
        account, revision, assessment = phase_context(account_id, quest_id, phase)
        if not assessment.enemies:
            raise NotFound("A turn replay is unavailable for this quest phase.")
        encounter, roster = catalog.replay_data(revision, account, assessment, profile)
        sources = () if revision == DEMO_SNAPSHOT_ID else (*assessment.evidence, *SOURCES)
        return revision, encounter, roster, sources

    @api.get(path + "/{quest_id}/{phase}/simulation")
    def simulation_options(
        account_id: UUID,
        quest_id: int,
        phase: int,
        profile: RosterProfile = "saved",
        prefer_recorded: bool = False,
    ) -> ReplayOptions:
        revision, encounter, roster, sources = encounter_data(account_id, quest_id, phase, profile)
        if prefer_recorded and (
            recorded := _recorded_clear(
                catalog.recorded_replay(quest_id, phase), encounter, profile
            )
        ):
            damaging = sum(copy.phantasm is not None for copy in encounter.roster)
            return ReplayOptions(
                revision,
                sources,
                roster,
                encounter.equipment,
                Search(len(roster), damaging, len(encounter.roster) - damaging, 0, None, None),
                (),
                profile,
                tuple(sorted(encounter.rules.chains)),
                recorded,
            )
        return ReplayOptions(
            revision,
            sources,
            roster,
            encounter.equipment,
            search(encounter, len(roster)),
            combat_trials(encounter, len(roster)),
            profile,
            tuple(sorted(encounter.rules.chains)),
        )

    @api.post(path + "/{quest_id}/{phase}/simulation")
    def replay(
        account_id: UUID,
        quest_id: int,
        phase: int,
        request: ReplayRequest,
        profile: RosterProfile = "saved",
    ) -> ReplayResult:
        _, encounter, _, _ = encounter_data(account_id, quest_id, phase, profile)
        choices = tuple(Choice(row.servant, row.essence) for row in request.team)
        turns = _replay_actions(request.turns)
        scenario = (
            CombatScenario(request.combat.seed, request.combat.targeting)
            if request.combat
            else None
        )
        return encounter.replay(
            choices, turns, request.policy, request.roll, request.spells, scenario
        )

    @api.get(path + "/{quest_id}/{phase}/refinement")
    def refinement(
        account_id: UUID, quest_id: int, phase: int, profile: RosterProfile = "saved"
    ) -> CombatTrial | None:
        _, encounter, roster, _ = encounter_data(account_id, quest_id, phase, profile)
        return (
            _recorded_clear(catalog.recorded_replay(quest_id, phase), encounter, profile)
            or refine_combat(encounter, len(roster))
            or refine_combat(encounter, len(roster), formation_limit=32)
        )

    @api.post(path + "/{quest_id}/{phase}/analysis")
    def analyze(
        account_id: UUID,
        quest_id: int,
        phase: int,
        request: QuestAnalysisInput,
        profile: RosterProfile = "saved",
    ) -> QuestAnalysis:
        selected = model.require_access(request.model, request.allow_external)
        account, revision, assessment = phase_context(account_id, quest_id, phase)
        if not assessment.enemies:
            raise NotFound("Analysis requires a quest phase with supported combat.")
        encounter, roster = catalog.replay_data(revision, account, assessment, profile)
        archived = _recorded_clear(catalog.recorded_replay(quest_id, phase), encounter, profile)
        trials = (archived,) if archived else combat_trials(encounter, len(roster))
        return quest_analysis(model, selected, assessment, encounter, trials, request.language)
