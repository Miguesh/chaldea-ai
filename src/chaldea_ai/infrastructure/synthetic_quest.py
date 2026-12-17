"""An original, offline training encounter for the synthetic roster."""

from dataclasses import replace

from chaldea_ai.application.account_vision import VisionEntry
from chaldea_ai.application.quest_planning import QuestAssessment
from chaldea_ai.application.quest_replay import Encounter
from chaldea_ai.domain.account import Account, OwnedServant
from chaldea_ai.domain.catalog import CatalogKind, Region
from chaldea_ai.domain.mechanics import NPActor, NPConstants
from chaldea_ai.domain.quest_cards import Combatant, EnemyAttack, Face
from chaldea_ai.domain.quest_replay import BattleRules, Effect, Fighter, Opponent, Phantasm, Skill
from chaldea_ai.domain.quest_tactics import QuestEntry, ReviewedQuestPhase, TacticalEnemy
from chaldea_ai.infrastructure.atlas_quest_replay import CopyProjection
from chaldea_ai.infrastructure.synthetic import (
    DEMO_SERVANT_ID,
    DEMO_SNAPSHOT_ID,
    SyntheticCatalogProvider,
)

DEMO_QUEST = QuestEntry(1, "Harbor Relay", (1,), 0, "Demo", True, True)
DEMO_PHASE = ReviewedQuestPhase(
    (TacticalEnemy(1, "Relay Sentinel", "caster", 12_000, None),),
    {("rider", "caster"): 1000, ("caster", "rider"): 1000},
    {},
    {},
    (),
    "Original synthetic encounter. The sentinel opens with evasion and exposes a second HP bar.",
)

_RELAY_ATTACK = EnemyAttack(
    2500, 1000, "arts", (100,), 2, "Overload Pulse", "arts", 3000, (100,), max_actions=1
)
_OPPONENT = Opponent(
    1, "Relay Sentinel", 12_000, frozenset(), None, combat=_RELAY_ATTACK, class_name="caster"
)
_OPPONENTS = (
    replace(
        _OPPONENT,
        passive=(Effect("evade", turns=3),),
        break_to=replace(_OPPONENT, name="Relay Sentinel · Overloaded", hp=5000),
    ),
)


def _demo_copy(item: OwnedServant) -> bool:
    return (
        item.reference.snapshot_id == DEMO_SNAPSHOT_ID
        and item.reference.catalog_id == DEMO_SERVANT_ID
    )


def demo_account(account: Account) -> bool:
    return bool(account.servants) and all(_demo_copy(item) for item in account.servants)


def demo_servants(region: Region) -> dict[tuple[CatalogKind, str], VisionEntry]:
    return {
        (CatalogKind.SERVANT, entry.reference.catalog_id): VisionEntry(
            replace(entry, class_name="rider")
        )
        for entry in SyntheticCatalogProvider().load(region).entries
        if entry.reference.kind == CatalogKind.SERVANT
    }


def demo_encounter(assessment: QuestAssessment) -> tuple[Encounter, tuple[CopyProjection, ...]]:
    rows = tuple(
        CopyProjection(
            candidate,
            Fighter(
                candidate.copy_id,
                candidate.catalog_id,
                candidate.name,
                8,
                10_000,
                (
                    Skill(
                        1,
                        "Signal Lock",
                        5,
                        (Effect("sure-hit", turns=2), Effect("attack", 200, turns=2)),
                    ),
                    Skill(2, "Capacitor", 6, (Effect("charge", 10_000),)),
                ),
                Phantasm(
                    "Lighthouse Beam",
                    NPActor(8500, 7000, 1500, 0, 1000, 65, (100,)),
                    "buster",
                    False,
                    False,
                    ((),) * 5,
                    ((),) * 5,
                ),
                (),
                ((1000, 1000),),
                Combatant(
                    11_000,
                    8500,
                    1000,
                    ("arts", "arts", "buster", "buster", "quick"),
                    (
                        Face("arts", 60, (100,)),
                        Face("buster", 60, (100,)),
                        Face("quick", 60, (100,)),
                        Face("extra", 60, (100,)),
                    ),
                    200,
                    ((1000, 1000),),
                ),
            ),
            ("Uses fixed synthetic combat attributes. The saved roster remains unchanged.",),
        )
        for candidate in assessment.candidates
        if candidate.catalog_id == DEMO_SERVANT_ID
    )
    return Encounter(
        tuple(row.fighter for row in rows if row.fighter is not None),
        (),
        _OPPONENTS,
        NPConstants(900, 1100, 1500),
        assessment.team_cost_limit.value,
        BattleRules(enemy_actions=1),
    ), rows
