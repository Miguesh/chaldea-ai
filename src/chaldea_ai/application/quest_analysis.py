"""Model explanations of bounded, deterministic Advanced Quest trials."""

import json
from dataclasses import dataclass
from typing import Protocol

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.application.quest_planning import QuestAssessment
from chaldea_ai.application.quest_replay import CombatTrial, Encounter


@dataclass(frozen=True, slots=True)
class AnalysisReply:
    summary: str
    priorities: tuple[str, ...]
    option: int


@dataclass(frozen=True, slots=True)
class ModelStatus:
    provider: str
    model: str
    external: bool
    ready: bool


class QuestModel(Protocol):
    def status(self) -> ModelStatus: ...

    def require_access(self, model: str | None, allow_external: bool) -> str: ...

    def explain(self, model: str, facts: str) -> AnalysisReply: ...


@dataclass(frozen=True, slots=True)
class QuestAnalysis:
    provider: str
    model: str
    summary: str
    priorities: tuple[str, ...]
    trial: CombatTrial | None


def quest_analysis(
    gateway: QuestModel,
    model: str,
    assessment: QuestAssessment,
    encounter: Encounter,
    trials: tuple[CombatTrial, ...],
    locale: str,
) -> QuestAnalysis:
    candidates = tuple(
        row
        for row in sorted(trials, key=lambda x: (not x.result.cleared, x.spells, x.cost))
        if row.result.turns
    )[:8]
    facts = {
        "language": locale,
        "quest": assessment.quest.name,
        "phase": assessment.phase,
        "enemies": [
            {
                "name": enemy.name,
                "class": enemy.class_name,
                "hp": enemy.hp,
                "next_form": enemy.break_to.name if enemy.break_to else None,
                "opening_effects": [effect.kind for effect in enemy.passive],
                "defeat_effects": [effect.kind for effect in enemy.defeat_effects],
            }
            for enemy in encounter.enemies
            if enemy.hp
        ],
        "following_waves": len(encounter.rules.waves),
        "turn_limit": encounter.rules.turn_limit,
        "options": [
            {
                "id": index,
                "team": [
                    {
                        "servant": member.fighter.name,
                        "essence": member.equipment.name if member.equipment else None,
                        "np": (
                            member.fighter.phantasm.name
                            if member.fighter.phantasm
                            else member.fighter.support_np.name
                            if member.fighter.support_np
                            else None
                        ),
                    }
                    for member in encounter.team(trial.team)
                ],
                "cleared": trial.result.cleared,
                "turns": len(trial.result.turns),
                "cost": trial.cost,
                "command_spells_used": sum(
                    len(frame.actions.spells) + len(frame.actions.healing_spells)
                    for frame in trial.result.turns
                ),
                "first_targets": [frame.target_name for frame in trial.result.turns[:4]],
            }
            for index, trial in enumerate(candidates, 1)
        ],
    }
    reply = gateway.explain(model, json.dumps(facts, ensure_ascii=False))
    if reply.option > len(candidates):
        raise ApplicationError("The model selected an option outside the simulated results.")
    if any(not point.strip() or len(point) > 360 for point in reply.priorities):
        raise ApplicationError("The model returned invalid tactical priorities.")
    selected = candidates[reply.option - 1] if reply.option else None
    if selected is not None:
        replay = encounter.replay(
            selected.team,
            tuple(frame.actions for frame in selected.result.turns),
            "early",
            selected.roll,
            selected.spells,
            selected.result.combat,
        )
        if replay != selected.result:
            raise ApplicationError("The selected sequence diverged on replay.")
    return QuestAnalysis(
        gateway.status().provider, model, reply.summary, tuple(reply.priorities), selected
    )
