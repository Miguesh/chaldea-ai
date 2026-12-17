import json
from hashlib import sha256
from pathlib import Path

import httpx
import pytest
from pydantic import TypeAdapter

from chaldea_ai.application.contracts import Conflict
from chaldea_ai.domain.quest_replay import Opponent
from chaldea_ai.domain.quest_tactics import QuestEntry, ReviewedQuestPhase, TacticalEnemy
from chaldea_ai.infrastructure.atlas_quest_data import AtlasQuestData, ReplayProfile, fetch_manifest


def test_fetch_keeps_source_digest_and_rejects_mismatched_combat_profile(tmp_path: Path) -> None:
    revision = "abc012"
    quest = QuestEntry(7, "Fixture archive", (1,), 0, "Demo", True, True)
    fixture = {
        "id": quest.id,
        "phase": 1,
        "warId": 1006,
        "enemyHash": "fixture",
        "stages": [{"wave": 1, "enemies": []}],
    }
    raw = json.dumps(fixture).encode()

    def provider(request: httpx.Request) -> httpx.Response:
        match request.url.path:
            case "/info":
                return httpx.Response(200, json={"NA": {"hash": revision, "timestamp": 200}})
            case "/nice/NA/quest/7/1":
                return httpx.Response(200, content=raw)
            case "/export/NA/NiceClassRelation.json":
                return httpx.Response(200, json={"caster": {"rider": 500}})
        raise AssertionError(request.url)

    local = AtlasQuestData(tmp_path / "quest-data")
    assert local.status().structural_phases == 0
    manifest = fetch_manifest(revision, (quest,), transport=httpx.MockTransport(provider))
    assert local.install(manifest).playable_phases == 0
    record = local.record(7, 1)
    assert record is not None and record.digest == sha256(raw).hexdigest()

    fixture_profile = ReplayProfile(
        ReviewedQuestPhase(
            (TacticalEnemy(1, "Fixture", "caster", 100, None),),
            {("caster", "rider"): 500},
            {},
            {},
            (),
            "Original fixture",
        ),
        (Opponent(1, "Fixture", 100, frozenset(), None),),
    )
    row = {
        "quest": 7,
        "phase": 1,
        "phase_digest": "0" * 64,
        "profile": json.loads(TypeAdapter(ReplayProfile).dump_json(fixture_profile)),
    }

    def profiles() -> bytes:
        return json.dumps({"version": 1, "region": "NA", "profiles": [row]}).encode()

    with pytest.raises(Conflict, match="same phase digests"):
        local.install(profiles=profiles())
    assert not local.profiles_path.exists()
    row["phase_digest"] = record.digest
    assert local.install(profiles=profiles()).playable_phases == 1
    assert local.profile((7, 1)) == fixture_profile

    changed = json.loads(manifest)
    changed["phases"][0]["digest"] = "1" * 64
    assert local.install(json.dumps(changed).encode()).unmatched_profiles == 1
    assert local.profile((7, 1)) is None
    assert local.profiles_path.is_file()
