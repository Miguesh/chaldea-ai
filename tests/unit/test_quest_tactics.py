from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from chaldea_ai.application.account_vision import VisionEntry
from chaldea_ai.application.quest_planning import AttributeReading, assess_quest
from chaldea_ai.domain.account import Account, ActiveSkill, MasterProfile, OwnedServant
from chaldea_ai.domain.catalog import CatalogEntry, CatalogKind, CatalogReference, Region
from chaldea_ai.domain.evidence import Evidence, EvidenceStatus
from chaldea_ai.domain.quest_tactics import QuestBuff, QuestEntry, ReviewedQuestPhase, TacticalEnemy
from chaldea_ai.infrastructure.atlas_quest_replay import projected_stats

TACTICS = ReviewedQuestPhase(
    (
        TacticalEnemy(1, "Antenna", "saber", 1000, QuestBuff("attack", 300, 2)),
        TacticalEnemy(2, "Gate", "lancer", 2000, QuestBuff("defense", 300, 2)),
        TacticalEnemy(3, "Signal Lamp", "archer", 3000, QuestBuff("critical-rate", 300, 2)),
    ),
    {("archer", "saber"): 1500, ("saber", "archer"): 800, ("archer", "archer"): 1000},
    {("archer", "saber"): 1750},
    {("saber", "archer"): 650},
    (),
    "Synthetic tactics fixture",
)


def test_affinity_and_overrides_are_directional() -> None:
    saber, lancer, archer = TACTICS.matchups("archer")
    assert (saber.outgoing_permille, saber.incoming_permille) == (1750, 650)
    assert (lancer.outgoing_permille, lancer.incoming_permille) == (None, None)
    assert (archer.outgoing_permille, archer.incoming_permille) == (1000, 1000)
    assert TACTICS.affinity("saber", "archer") == (800, 1500)
    assert all(row.outgoing_permille is None for row in TACTICS.matchups("unknown"))


def test_each_defeat_only_buffs_enemies_remaining_in_that_order() -> None:
    orders = TACTICS.defeat_orders()
    assert len(orders) == 6
    assert len({tuple(step.defeated for step in order) for order in orders}) == 6
    for order in orders:
        assert order[0].recipients == (order[1].defeated, order[2].defeated)
        assert order[1].recipients == (order[2].defeated,)
        assert order[2].recipients == ()
        assert all(step.buff.permille == 300 and step.buff.turns == 2 for step in order)
    antenna_last = next(order for order in orders if order[2].defeated == 1)
    assert all(step.buff.effect != "attack" for step in antenna_last if step.recipients)


def test_shielder_is_neutral_when_an_enemy_affinity_has_no_shielder_column() -> None:
    phase = replace(TACTICS, base_affinities={("shielder", "caster"): 1000})
    assert phase.affinity("shielder", "caster") == (1000, 1000)
    assert phase.affinity("shielder", "") == (None, None)


def test_quest_assessment_includes_duplicate_copies_and_unknowns_without_preference() -> None:
    now = datetime.now(UTC)
    profile = MasterProfile(uuid4(), "Fixture", Region.NA, preferences=("priority favorite",))
    ref = CatalogReference(Region.NA, "fixture", CatalogKind.SERVANT, "1")
    entry = VisionEntry(
        CatalogEntry(ref, "Fixture", "fixture:1", class_name="archer"),
        active=("first", "second", "third"),
        active_variants=(("first", "alt"),),
    )
    early = OwnedServant(
        uuid4(),
        ref,
        now,
        now,
        level=Evidence.confirmed(80, now),
        active_skills=(
            ActiveSkill("first", Evidence.confirmed(5, now)),
            ActiveSkill("alt", Evidence.confirmed(9, now)),
        ),
    )
    later = OwnedServant(uuid4(), ref, now, now, np_level=Evidence.confirmed(3, now))
    account = Account(profile, (early, later))
    quest = QuestEntry(9, "Training fixture", (1,), 5, "55+", True, True)
    result = assess_quest(quest, 1, account, {(ref.kind, "1"): entry}, TACTICS)
    rows = {row.copy_id: row for row in result.candidates}
    assert rows.keys() == {early.id, later.id}
    assert rows[early.id].skills[0].status == "conflicting"
    assert rows[early.id].np.value is None and rows[later.id].np.value == 3
    assert rows[later.id].level.value is None
    assert rows[early.id].matchups == rows[later.id].matchups
    assert result.team_cost_limit.value is None


def test_roster_projection_uses_skill_floor_and_only_evidenced_fous() -> None:
    now = datetime.now(UTC)
    profile = MasterProfile(uuid4(), "Fixture", Region.NA)
    reference = CatalogReference(Region.NA, "fixture", CatalogKind.SERVANT, "1")
    servant = OwnedServant(
        uuid4(),
        reference,
        now,
        now,
        level=Evidence.confirmed(1, now),
        level_cap=Evidence.confirmed(100, now),
        atk=Evidence.confirmed(2100, now),
        hp=Evidence.confirmed(3811, now),
    )
    assessment = assess_quest(
        QuestEntry(9, "Training fixture", (1,), 5, "55+", True, True),
        1,
        Account(profile, (servant,)),
        {},
        TACTICS,
    )
    candidate = replace(
        assessment.candidates[0],
        skills=(
            AttributeReading(4, EvidenceStatus.CONFIRMED),
            AttributeReading(9, EvidenceStatus.CONFIRMED),
            AttributeReading(None, "conflicting"),
        ),
    )
    raw = {
        "lvMax": 90,
        "atkGrowth": [100 * n for n in range(1, 121)],
        "hpGrowth": [150 * n for n in range(1, 121)],
    }
    result = projected_stats(servant, candidate, raw)
    assert (result.level, result.atk, result.hp) == (100, 12_000, 15_000)
    assert (result.fou_atk, result.fou_atk_source) == (2000, "derived")
    assert (result.fou_hp, result.fou_hp_source) == (0, "assumed-zero")
    assert (result.np, result.skills) == (1, (6, 9, 6))
    assert set(result.assumed) == {"level", "np", "skill-1", "skill-3", "fou-hp"}
    recorded = replace(
        servant,
        fou_atk=Evidence.confirmed(1000, now),
        np_level=Evidence.confirmed(3, now),
        level_cap=Evidence(),
    )
    changed = projected_stats(recorded, candidate, raw)
    assert (changed.level, changed.atk, changed.fou_atk_source, changed.np) == (
        90,
        10_000,
        "recorded",
        3,
    )
    assert servant.level.value == 1 and servant.fou_atk.value is None
