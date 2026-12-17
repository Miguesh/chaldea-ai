import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.application.guidance import Goal, GuidanceRequest
from chaldea_ai.application.verified_planning import (
    StrategyConditions,
    VerifiedBuild,
    VerifiedScenario,
)
from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.account import EssenceStat, ServantStat
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.mechanics import Modifiers
from chaldea_ai.infrastructure.atlas import AtlasCatalogProvider
from chaldea_ai.infrastructure.planning_data import read_guidance_request
from chaldea_ai.interfaces import cli


def _fetch(path: str) -> bytes:
    skill = {
        "id": 5,
        "num": 1,
        "strengthStatus": 0,
        "condQuestId": 0,
        "condQuestPhase": 0,
        "coolDown": [1],
        "functions": [
            {
                "funcType": "gainNp",
                "funcTargetType": "self",
                "svals": [{"Value": 2000, "Rate": 1000}],
            }
        ],
    }
    servant = {
        "id": 100,
        "className": "saber",
        "attribute": "human",
        "cost": 8,
        "type": "normal",
        "collectionNo": 1,
        "skills": [skill],
        "classPassive": [],
        "appendPassive": [],
        "noblePhantasms": [
            {
                "id": 4,
                "card": "1",
                "strengthStatus": 0,
                "condQuestId": 0,
                "condQuestPhase": 0,
                "npDistribution": [33, 33, 34],
                "npGain": {"np": [800]},
                "releaseConditions": [],
                "functions": [
                    {
                        "funcType": "damageNp",
                        "funcTargetType": "enemyAll",
                        "svals": [{"Value": 6000, "Rate": 1000}],
                    }
                ],
            },
        ],
    }
    enemy = {
        "enemyScript": {},
        "originalEnemyScript": {},
        "deckId": 1,
        "hp": 1500,
        "adjustHp": 0,
        "svt": {"className": "saber", "attribute": "human"},
        "serverMod": {"tdRate": 1000},
    }
    quest = {
        "id": 700,
        "phase": 1,
        "consumeType": "ap",
        "consume": 20,
        "restrictions": [],
        "phaseScripts": [],
        "stages": [
            {"wave": i, "enemies": [enemy], "fieldAis": [], "call": [], "originalScript": {}}
            for i in (1, 2, 3)
        ],
    }
    index = [{"id": 100, "name": "Synthetic Servant", "collectionNo": 1, "rarity": 1}]
    sources = {
        "/info": {"NA": {"hash": "synthetic-revision", "timestamp": 1}},
        "/export/NA/basic_servant.json": index,
        "/export/NA/basic_equip.json": index,
        "/export/NA/NiceClassAttackRate.json": {"saber": 1000},
        "/export/NA/NiceClassRelation.json": {"saber": {"saber": 1000}},
        "/export/NA/NiceAttributeRelation.json": {"human": {"human": 1000}},
        "/export/NA/NiceConstant.json": {
            "ATTACK_RATE_RANDOM_MIN": 900,
            "ATTACK_RATE_RANDOM_MAX": 1100,
            "OVER_KILL_NP_RATE": 1500,
        },
        "/export/NA/NiceCard.json": {
            str(i): {"1": {"adjustAtk": 1000, "adjustTdGauge": 3000}} for i in (1, 2, 3)
        },
        "/nice/NA/servant/100": servant,
        "/nice/NA/quest/700/1": quest,
        "/nice/NA/equip/100": {
            "id": 100,
            "cost": 1,
            "atkGrowth": [100] * 20,
            "skills": [],
            "type": "servantEquip",
            "flag": "normal",
            "flags": [],
            "ascensionAdd": {"lvMax": {"ascension": {"0": 10, "1": 20}}},
        },
    }
    return json.dumps(sources[path]).encode()


def test_formula_backed_three_turn_rotation_via_offline_cli(tmp_path: Path, capsys) -> None:
    runtime = create_runtime(tmp_path / "accounts.sqlite3")
    runtime.database.initialize()
    provider = AtlasCatalogProvider(_fetch, archive=runtime.atlas_archive)
    release = runtime.accounts.load_catalog(provider, Region.NA)
    snapshot = release.snapshot
    account = runtime.accounts.create("Synthetic Master", Region.NA)
    runtime.accounts.edit_profile(account.id, cost_limit=8)
    owned = runtime.accounts.add_servant(account.id, "100", snapshot.snapshot_id, level=50)
    runtime.accounts.edit_servant(
        account.id, owned.id, {ServantStat.ATK: 10_001, ServantStat.NP_LEVEL: 1}
    )
    runtime.accounts.edit_skill(account.id, owned.id, "1", 1)
    modifier = Modifiers(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    request = VerifiedScenario(
        1,
        Region.NA,
        snapshot.snapshot_id,
        700,
        1,
        1,
        "synthetic regression evidence",
        StrategyConditions(True, True),
        (VerifiedBuild(owned.id, 4, 100, ((modifier,),) * 3, 5),),
    )
    path = tmp_path / "scenario.json"
    path.write_bytes(TypeAdapter(VerifiedScenario).dump_json(request))
    args = [
        "--db",
        str(runtime.database.path),
        "strategy",
        "verified-plan",
        str(account.id),
        str(path),
    ]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "missing-data"

    provider.rules(snapshot)
    provider.quest_facts(snapshot, 700, 1)
    provider.servant_facts(snapshot, "100")
    assert cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["outcome"] == "feasible"
    assert result["report"]["optimal_within_modeled_space"]
    assert {ref["revision"] for ref in result["atlas_evidence"]} == {"synthetic-revision"}
    plan = result["report"]["ranks"][0]
    assert plan["team"][0]["owned_id"] == str(owned.id)
    steps = plan["replay"]["steps"]
    assert [step["turn"] for step in steps] == [1, 2, 2, 3, 3]
    assert steps[0]["gauge_after_bp"] == 9600
    assert steps[1]["gauge_after_bp"] == 10_000
    assert steps[0]["outcome"]["minimum_damage"] == [12_421]
    assert runtime.atlas_archive.verify().manifests == 4

    unsupported = asdict(request)
    unsupported["conditions"]["mystic_code"] = "Hypothetical Mystic Code"
    path.write_bytes(
        TypeAdapter(VerifiedScenario).dump_json(
            TypeAdapter(VerifiedScenario).validate_python(unsupported, strict=False)
        )
    )
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "unsupported-mechanics"

    essence = runtime.accounts.add_craft_essence(account.id, "100", snapshot.snapshot_id, level=20)
    runtime.accounts.edit_essence(account.id, essence.id, {EssenceStat.LIMIT_BREAK: 0})
    provider.essence_facts(snapshot, "100")
    with_equipment = replace(request, builds=(replace(request.builds[0], essence_id=essence.id),))
    with pytest.raises(ApplicationError, match="owned level"):
        runtime.verified_planning.analyze(account.id, with_equipment)
    runtime.accounts.edit_profile(account.id, cost_limit=9)
    runtime.accounts.edit_essence(account.id, essence.id, {EssenceStat.LIMIT_BREAK: 1})
    assessed = runtime.verified_planning.analyze(account.id, with_equipment)
    assert assessed.outcome == "feasible"
    assert assessed.evaluated_builds[0].essence_id == essence.id
    assert assessed.evaluated_builds[0].cost == 9
    assert assessed.evaluated_builds[0].outcomes[0].minimum_damage[0] > 12_421


def test_guidance_routes_typed_goals_and_reports_missing_evidence(tmp_path: Path) -> None:
    runtime = create_runtime(tmp_path / "accounts.sqlite3")
    runtime.database.initialize()
    account = runtime.accounts.create("Synthetic Master", Region.NA)
    result = runtime.guidance.analyze(account.id, GuidanceRequest(1, Goal.ACCOUNT), None)
    assert result.tool == "account-readiness"
    assert result.claims[0].value == 0
    assert result.claims[0].evidence_ref == "result.owned_servants"
    assert result.missing
    assert runtime.guidance.analyze(account.id, GuidanceRequest(1, Goal.FARM), None).missing


def test_new_request_formats_reject_unknown_and_duplicate_fields(tmp_path: Path) -> None:
    request = tmp_path / "request.json"
    request.write_text('{"version":1,"goal":"account","accidental_option":true}', encoding="utf-8")
    with pytest.raises(ApplicationError, match="unrecognized"):
        read_guidance_request(request)
    request.write_text('{"version":1,"goal":"account","goal":"farm"}', encoding="utf-8")
    with pytest.raises(ApplicationError, match="duplicate"):
        read_guidance_request(request)
