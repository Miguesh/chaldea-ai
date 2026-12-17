import json
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest

from chaldea_ai.application.contracts import ApplicationError, CatalogRelease, Conflict, NotFound
from chaldea_ai.application.intelligence import explain
from chaldea_ai.bootstrap import Runtime, create_runtime
from chaldea_ai.domain.account import (
    AppendProgress,
    AppendState,
    EssenceStat,
    ServantStat,
    SpoilerPreference,
)
from chaldea_ai.domain.battle import Action, ActionKind, Battle, UnsupportedMechanic, np_readiness
from chaldea_ai.domain.catalog import CatalogKind, Region
from chaldea_ai.domain.evidence import EvidenceStatus, SourceType
from chaldea_ai.domain.scanner import LevelObservation, ReviewState, evaluate_levels
from chaldea_ai.infrastructure.atlas import AtlasCatalogProvider
from chaldea_ai.infrastructure.planning_data import demo_data, read_data
from chaldea_ai.infrastructure.synthetic import DEMO_ESSENCE_ID, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID
from chaldea_ai.infrastructure.video import parse_tesseract
from chaldea_ai.interfaces.dashboard import render_dashboard


@pytest.fixture
def runtime(tmp_path: Path) -> Runtime:
    result = create_runtime(tmp_path / "phases.sqlite3")
    result.database.initialize()
    result.accounts.load_catalog(result.demo_catalog, Region.NA)
    return result


def test_atlas_pins_region_version_and_normalizes_costs(runtime: Runtime) -> None:
    def fetch(path: str) -> bytes:
        cost = {"qp": 25, "items": [{"amount": 4, "item": {"id": 100, "name": "Synthetic shard"}}]}
        if path == "/info":
            data: object = {"NA": {"hash": "na-manifest", "timestamp": 1}}
        elif path == "/nice/NA/servant/42":
            data = {
                "id": 42,
                "ascensionMaterials": {"0": cost},
                "skillMaterials": {"1": cost},
                "appendSkillMaterials": {"1": cost},
                "skills": [{"num": 1}, {"num": 1}],
                "appendPassive": [{"num": 100, "unlockMaterials": cost["items"]}],
            }
        else:
            assert path in {"/export/NA/basic_servant.json", "/export/NA/basic_equip.json"}
            data = [{"id": 42, "name": "Synthetic Fixture", "collectionNo": 2, "rarity": 3}]
        return json.dumps(data).encode()

    provider = AtlasCatalogProvider(fetch)
    release = runtime.accounts.load_catalog(provider, Region.NA)
    assert runtime.accounts.load_catalog(provider, Region.NA) == release
    assert release.snapshot.upstream_version == "na-manifest"
    assert len(release.entries) == 2
    entries = runtime.accounts.catalog_entries(
        Region.NA, release.snapshot.snapshot_id, kind=CatalogKind.SERVANT, name="fixture"
    )
    assert entries[0].reference.catalog_id == "42"
    data = provider.upgrade_data(entries[0].reference, release.snapshot)
    levels = {(step.track, step.from_level): step.costs for step in data.upgrades}
    assert [(m.id, m.quantity) for m in levels["skill:1", 1]] == [("atlas-item:100", 4), ("qp", 25)]
    assert ("append:100", 0) in levels
    with pytest.raises(ApplicationError, match="pinned Atlas revision"):
        provider.upgrade_data(
            entries[0].reference, replace(release.snapshot, upstream_version="old")
        )


def _add_servant(runtime: Runtime, *, level: int | None = None) -> tuple[UUID, UUID]:
    account = runtime.accounts.create("Synthetic & <Test>", Region.NA)
    owned = runtime.accounts.add_servant(account.id, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID, level=level)
    return account.id, owned.id


def test_individual_edits_and_dashboard_preserve_copy_identity(runtime: Runtime) -> None:
    account, servant = _add_servant(runtime)
    copy = runtime.accounts.add_servant(account, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID)
    runtime.accounts.edit_profile(account, cost_limit=10, preferences=("Farming",))
    runtime.accounts.edit_servant(
        account,
        servant,
        {ServantStat.LEVEL: 30, ServantStat.LEVEL_CAP: 40, ServantStat.NP_LEVEL: 1},
    )
    runtime.accounts.edit_skill(account, servant, "100", AppendProgress(AppendState.LOCKED))
    essence = runtime.accounts.add_craft_essence(account, DEMO_ESSENCE_ID, DEMO_SNAPSHOT_ID)
    runtime.accounts.edit_essence(account, essence.id, {EssenceStat.LEVEL: 4})
    backup = runtime.accounts.export(account)
    assert backup.account.servants[0].append_progress("100").value == AppendProgress(
        AppendState.LOCKED
    )
    assert backup.account.servants[1] == copy
    assert backup.account.craft_essences[0].level.value == 4
    page = render_dashboard(backup).decode()
    assert "Synthetic &amp; &lt;Test&gt;" in page
    assert page.count('data-kind="servant"') == 2
    assert 'data-kind="craft_essence"' in page


def test_scan_review_is_isolated_correctable_and_idempotent(runtime: Runtime) -> None:
    account, servant = _add_servant(runtime, level=20)
    other, _ = _add_servant(runtime)
    observations = (LevelObservation(0, 30, 0.92), LevelObservation(500, 31, 0.91))
    scan = runtime.scanner.capture(account, servant, lambda: observations)
    assert scan.proposal() is None
    with pytest.raises(NotFound):
        runtime.scanner.get(other, scan.id)
    with pytest.raises(ApplicationError, match="no consistent proposal"):
        runtime.scanner.apply(account, scan.id)
    with pytest.raises(Conflict, match="confirmed level"):
        runtime.scanner.apply(account, scan.id, corrected_level=30)
    applied = runtime.scanner.apply(account, scan.id, corrected_level=30, replace_confirmed=True)
    assert applied.level.value == 30
    assert applied.level.provenance is not None
    assert applied.level.provenance.source == SourceType.MANUAL
    assert applied.level.provenance.import_session_id == scan.id
    assert runtime.scanner.apply(account, scan.id, corrected_level=30) == applied
    assert runtime.scanner.get(account, scan.id).state == ReviewState.APPLIED


def test_scan_cannot_replace_level_changed_after_capture(runtime: Runtime) -> None:
    account, servant = _add_servant(runtime)
    scan = runtime.scanner.capture(account, servant, lambda: (LevelObservation(0, 30, 0.91),))
    runtime.accounts.set_servant_level(account, servant, 40)
    with pytest.raises(Conflict, match="changed after capture"):
        runtime.scanner.apply(account, scan.id, replace_confirmed=True)
    assert runtime.scanner.dismiss(account, scan.id).state == ReviewState.DISMISSED
    assert runtime.accounts.get(account).servants[0].level.value == 40


def test_level_evaluation_counts_abstentions_separately() -> None:
    tsv = "text\tconf\n30\t98.12\n"
    recognized = parse_tesseract(tsv)
    assert recognized is not None
    assert recognized[0] == 30
    assert recognized[1] == pytest.approx(0.9812)
    assert parse_tesseract(tsv + "40\t98.5\n") is None
    report = evaluate_levels(
        (
            (30, (LevelObservation(0, 30, 0.9),)),
            (10, (LevelObservation(0, 12, 0.9),)),
            (15, (LevelObservation(0),)),
        )
    )
    assert (report.exact_matches, report.proposed, report.clips) == (1, 2, 3)
    assert report.accuracy_on_proposals == 0.5
    assert report.coverage == 2 / 3


def test_planning_pairs_replay_with_roster_materials_and_farming(
    runtime: Runtime, tmp_path: Path
) -> None:
    account, servant = _add_servant(runtime, level=30)
    other = runtime.accounts.add_servant(account, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID, level=30)
    runtime.accounts.edit_profile(account, cost_limit=10)
    runtime.accounts.edit_servant(account, servant, {ServantStat.NP_LEVEL: 1})
    path = tmp_path / "planning.json"
    path.write_bytes(demo_data())
    data, digest = read_data(path)
    assert len(digest) == 64
    report = runtime.planning.rank(account, data, "demo-field")
    assert report.search_complete
    assert [member.owned_id for member in report.ranks[0].team] == [servant]
    assert other.np_level.status == EvidenceStatus.UNKNOWN
    sequence = report.ranks[0].replay.steps
    assert [step.turn for step in sequence] == [1, 2, 3, 3]
    assert report.ranks[0].replay.completed
    assert (
        runtime.planning.rank(account, data, "demo-field", state_budget=1).search_complete is False
    )
    assert runtime.planning.rank(account, data, "demo-field") == report
    battle = Battle(data.scenarios[0], report.ranks[0].team, Region.NA)
    with pytest.raises(UnsupportedMechanic):
        battle.replay((Action(ActionKind.CHARGE, servant),))
    goal = runtime.planning.nurture(account, data, "level", 32, servant_id=servant)[0]
    assert goal.progress.materials is not None
    assert {item.id: item.quantity for item in goal.progress.materials} == {
        "demo-stone": 3,
        "demo-seed": 1,
    }
    farm = goal.farming["demo-stone"][0]
    assert farm.estimated_ap_per_item == 20
    assert farm.accessible is None
    assert farm.has_replay_scenario
    assert runtime.planning.farm(account, data, "demo-stone", accessible=frozenset()) == ()
    assert runtime.planning.nurture(account, data, "level", 33)[0].progress.missing_from_levels == (
        32,
    )

    class Reorder:
        def order(self, facts: dict[str, str]) -> tuple[str, ...]:
            return tuple(reversed(facts))

    class Invalid:
        def order(self, facts: dict[str, str]) -> tuple[str, ...]:
            return ("groundless",)

    assert explain(report, Reorder()) == tuple(reversed(explain(report)))
    with pytest.raises(ApplicationError, match="invalid set"):
        explain(report, Invalid())


@pytest.mark.parametrize(("np_level", "expected"), [(1, 100), (2, 200), (4, 200), (5, 300)])
def test_verified_na_np_boundaries(np_level: int, expected: int) -> None:
    assert not np_readiness(np_level, 99, Region.NA).ready
    assert np_readiness(np_level, 100, Region.NA).ready
    assert np_readiness(np_level, expected, Region.NA).capacity == expected
    with pytest.raises(UnsupportedMechanic):
        np_readiness(np_level, 100, Region.JP)


def test_jp_differences_obey_spoilers_and_do_not_infer_release_date(runtime: Runtime) -> None:
    account, _ = _add_servant(runtime)
    jp = runtime.demo_catalog.load(Region.JP)
    entry = jp.entries[0]

    class FutureFixture:
        def load(self, region: Region) -> CatalogRelease:
            new_entry = replace(entry, reference=replace(entry.reference, catalog_id="jp-only"))
            return replace(jp, entries=(*jp.entries, new_entry))

    assert runtime.intelligence.compare(account, DEMO_SNAPSHOT_ID, "unread").spoilers_hidden
    runtime.accounts.load_catalog(FutureFixture(), Region.JP)
    runtime.accounts.edit_profile(account, spoilers=SpoilerPreference.SHOW)
    comparison = runtime.intelligence.compare(account, DEMO_SNAPSHOT_ID, DEMO_SNAPSHOT_ID)
    assert [row.entry.reference.catalog_id for row in comparison.entries] == ["jp-only"]
    assert comparison.entries[0].projected_na_date is None
